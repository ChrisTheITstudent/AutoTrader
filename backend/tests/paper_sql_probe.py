"""Run in the disposable Compose job. Never reset or attach an existing ledger."""

from dataclasses import replace
from decimal import Decimal

from sqlalchemy import event, func, select
from sqlalchemy.engine import Engine

from app.db import Base, MarketAudQuote, make_engine
from app.market_data.archive import capture
from app.market_data.aud_quote import AudQuote, save_quote
from app.market_data.depth_storage import save_depth
from app.market_data.models import FeedError
from app.paper.history import LimitDecision
from app.paper.ledger import ReplayStopped, checkpoint, emergency_stop, entries, run
from app.paper.venue import Limit, Rules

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


def archive_bytes():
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
                    bids=[[str(99 - i), "1"] for i in range(20)],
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


def probe(db: Engine) -> None:
    quote_collision_probe(db)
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
