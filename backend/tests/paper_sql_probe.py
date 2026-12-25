"""Run in the disposable Compose job. Never reset or attach an existing ledger."""

import json
from dataclasses import replace
from decimal import Decimal

from sqlalchemy import event, func, select
from sqlalchemy.engine import Engine

from app.db import Base, MarketAudQuote, MarketVenueReference, make_engine
from app.market_data.archive import capture
from app.market_data.aud_quote import AudQuote, save_quote
from app.market_data.depth_storage import save_depth
from app.market_data.models import SOURCE, FeedError
from app.market_data.reference_models import TERTIARY, PriceObservation
from app.market_data.reference_storage import record_reference, reference_history
from app.paper.history import LimitDecision
from app.paper.ledger import ReplayStopped, checkpoint, emergency_stop, entries, run
from app.paper.venue import Limit, Rules
from app.risk import engine, journal
from app.risk.evidence import Observation, Reference

T = 1_800_000_000_000
B = "BTCUSDT"


def info():
    return dict(
        symbol=B,
        status="TRADING",
        isSpotTradingAllowed=True,
        baseAsset="BTC",
        quoteAsset="USDT",
        orderTypes=["LIMIT"],
        filters=[
            dict(filterType="PRICE_FILTER", minPrice="0.01", maxPrice="1000000", tickSize="0.01"),
            dict(filterType="LOT_SIZE", minQty="0.001", maxQty="2", stepSize="0.001"),
            dict(filterType="NOTIONAL", minNotional="5", maxNotional="200"),
        ],
    )


def archive_bytes(bid=99):
    db = make_engine("sqlite://")
    try:
        Base.metadata.create_all(db)
        save_quote(db, AudQuote(T, T, "1.499", "1.5", "20", "20"))
        for index, offset in enumerate((0, 300, 600, 900), 1):
            stamp = T + offset
            save_depth(
                db,
                dict(
                    symbol=B,
                    update_id=index,
                    event_ms=stamp,
                    received_ms=stamp + 2,
                    bids=[[str(bid - i), "1"] for i in range(20)],
                    asks=[[str(100 + i), "0.0655"] for i in range(20)],
                    known_bid_levels=20,
                    known_ask_levels=20,
                    snapshot_limit_per_side=1000,
                    display_levels_per_side=20,
                ),
                stamp + 5,
            )
        return capture(db, B, T, T + 1000)
    finally:
        db.dispose()


def quote_collision_probe(db: Engine) -> None:
    MarketAudQuote.__table__.create(db)
    for source in ("kraken_spot", "independent_reserve"):
        original = AudQuote(T, T, "1.499", "1.5", "20", "20")
        assert save_quote(db, original, source) == original
        db.dispose()
        replay = replace(original, received_ms=T + 10_000, bid="1.4990")
        assert save_quote(db, replay, source) == original
        try:
            save_quote(db, replace(replay, bid_qty="21"), source)
        except FeedError as exc:
            assert exc.reason == "conflicting_aud_quote"
        else:
            raise AssertionError("quote collision ignored")
        assert save_quote(db, replay, source) == original


def reference_collision_probe(db: Engine) -> None:
    MarketVenueReference.__table__.create(db)
    first = PriceObservation(
        TERTIARY, "ETHUSDT", "ETH-USDT", "ETH", "USDT", "aggregate_trade", 42, T, T, "1500",
    )
    assert record_reference(db, first, check_latest=True) == (0, None)
    db.dispose()
    replay = replace(first, price="1500.0", received_ms=T + 16_000)
    assert record_reference(db, replay, check_latest=True) == (0, first)
    for invalid, reason in (
        (replace(replay, price="1501"), "conflicting_reference_trade"),
        (replace(replay, trade_id=41), "reference_trade_regressed"),
        (replace(replay, trade_id=43, trade_ms=T - 1), "reference_trade_regressed"),
    ):
        try:
            record_reference(db, invalid, check_latest=True)
        except FeedError as exc:
            assert exc.reason == reason
        else:
            raise AssertionError("reference contradiction ignored")
    stored, = reference_history(db, "ETHUSDT", 10)
    assert stored["trade_id"] == 42 and stored["received_ms"] == T and stored["price"] == "1500"


def probe(db: Engine) -> None:
    quote_collision_probe(db)
    reference_collision_probe(db)
    rules = {B: Rules.parse(info())}
    data = [archive_bytes()]
    orders = (
        LimitDecision("a", B, "buy", "0.100", T + 10, Limit("100", "IOC")),
        LimitDecision("b", B, "sell", "0.065", T + 310, Limit("99", "FOK")),
    )

    def interrupt(conn, cursor, statement, parameters, context, many):
        if (
            statement.startswith("INSERT INTO ")
            and "paper_entries" in statement
            and context.compiled_parameters[0]["sequence"] == 2
        ):
            raise InterruptedError("injected failure")

    event.listen(db, "before_cursor_execute", interrupt)
    try:
        run(db, data, orders, mode="new", rules=rules)
        raise AssertionError("fault was not injected")
    except InterruptedError:
        pass
    finally:
        event.remove(db, "before_cursor_execute", interrupt)
    db.dispose()
    with db.connect() as conn:
        assert conn.scalar(select(checkpoint.c.sequence)) == 1
        assert conn.scalar(select(func.count()).select_from(entries)) == 1
    result = run(db, data, orders, mode="resume", rules=rules)
    assert result["partial"] == result["filled"] == 1
    assert Decimal(result["balance"]["positions"][B]["quantity"]) == 0
    assert Decimal(result["balance"]["cash_aud"]) == 50 + Decimal(result["balance"]["realized_aud"])
    db.dispose()
    assert run(db, data, orders, mode="verify", rules=rules) == result
    assert run(db, data, orders, mode="resume", rules=rules) == result
    assert emergency_stop(db) == 2
    db.dispose()
    try:
        run(db, data, orders, mode="resume", rules=rules)
    except ReplayStopped:
        pass
    else:
        raise AssertionError("stop did not survive reconnect")
    assert run(db, data, orders, mode="verify", rules=rules)["status"] == "emergency_stopped"
    print(db.dialect.name, "paper rollback, partial fill and restart verified")


def risk_probe(db: Engine) -> None:
    """Interrupt the first M4 fill, reconnect, recover and check each journal row."""
    data = [archive_bytes(Decimal("99.99"))]
    # Artificial minimum prevents an unmarketable 0.050 partial on a stressed exit.
    rules = {B: replace(Rules.parse(info()), min_qty=Decimal("0.051"))}
    orders = (
        LimitDecision("entry", B, "buy", "0.066", T + 5, Limit("100", "IOC")),
        LimitDecision("exit", B, "sell", "0.065", T + 605, Limit("99.99", "FOK")),
    )
    checks = tuple(
        Observation(
            T + 5 + 300 * i, {B: Reference(i + 1, SOURCE, True, False, ("okx_spot",))},
            "kraken_spot", T, True, True, False, True,
        )
        for i in range(4)
    )

    def replay(mode: journal.Mode):
        return engine.run(db, data, checks, orders, rules=rules, fx_tick=Decimal("0.00001"),
                          mode=mode)

    def interrupt(conn, cursor, statement, parameters, context, many):
        if (
            statement.startswith("INSERT INTO ")
            and "risk_entries" in statement
            and context.compiled_parameters[0]["sequence"] == 3
        ):
            assert conn.scalar(select(journal.checkpoint.c.sequence)) == 3
            raise InterruptedError("injected risk journal failure")

    event.listen(db, "before_cursor_execute", interrupt)
    try:
        replay("new")
        raise AssertionError("risk fault was not injected")
    except InterruptedError:
        pass
    finally:
        event.remove(db, "before_cursor_execute", interrupt)
    db.dispose()
    with db.connect() as conn:
        saved = conn.execute(select(journal.checkpoint)).one()
        state = json.loads(saved.state)
        assert (saved.sequence, saved.stopped) == (2, 0)
        assert state["pending"]["order"]["order_id"] == "entry"
        assert state["account"]["cash_aud"] == "50.00"
        assert conn.scalar(select(func.count()).select_from(journal.entries)) == 2

    expected = replay("resume")
    assert expected["status"] == "complete" and expected["sequence"] == 5
    account = expected["state"]["account"]
    assert Decimal(account["positions"][B]["quantity"]) == 0
    assert account["cash_aud"] == "49.95354058"
    assert Decimal(account["fees_aud"]) == Decimal("0.03898506565")
    assert Decimal(account["cash_aud"]) == 50 + Decimal(account["realized_aud"]) < 50
    with db.connect() as conn:
        rows = [json.loads(row.record) for row in conn.execute(
            select(journal.entries).order_by(journal.entries.c.sequence)
        )]
        assert rows[2]["outcome"]["status"] == "partial"
        assert rows[2]["outcome"]["filled_quantity"] == "0.065"
        assert rows[2]["outcome"]["cancelled_quantity"] == "0.001"
        assert rows[4]["outcome"]["status"] == "filled"
    db.dispose()
    assert replay("verify") == replay("resume") == expected
    assert journal.emergency_stop(db) == 6
    db.dispose()
    assert journal.emergency_stop(db) == 6
    try:
        replay("resume")
    except journal.JournalStopped:
        pass
    else:
        raise AssertionError("risk stop did not survive reconnect")
    assert replay("verify") == dict(expected, status="stopped", sequence=6)
    print(db.dialect.name, "risk partial fill, rollback, restart and permanent stop verified")


if __name__ == "__main__":
    from uuid import uuid4

    from sqlalchemy.schema import CreateSchema

    from app.config import Settings

    database = make_engine(Settings().database_url)
    assert database.dialect.name == "postgresql"
    namespace = "paper_ci_" + uuid4().hex
    with database.begin() as connection:
        connection.execute(CreateSchema(namespace))
    probe(database.execution_options(schema_translate_map={None: namespace}))
    risk_namespace = "risk_ci_" + uuid4().hex
    with database.begin() as connection:
        connection.execute(CreateSchema(risk_namespace))
    risk_probe(database.execution_options(schema_translate_map={None: risk_namespace}))
