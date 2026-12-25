"""Run in the disposable Compose job. Never reset or attach an existing ledger."""

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from decimal import Decimal
from threading import Barrier, Event
from unittest.mock import patch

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


def _partial_replay(db: Engine):
    """Sequence 2 reserves the buy, 3 partially fills it and 4 requests the sale."""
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

    return replay


def risk_probe(db: Engine) -> None:
    """Interrupt the first M4 fill, reconnect, recover and check each journal row."""
    replay = _partial_replay(db)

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


def _check_seal(db, replay, sequence):
    """Check the original seal before retrying. A retry must never repair a missing stop."""
    db.dispose()
    result = replay("verify")
    assert (result["status"], result["sequence"]) == ("stopped", sequence)
    with db.connect() as conn:
        rows = conn.execute(select(journal.entries).order_by(journal.entries.c.sequence)).all()
    assert len(rows) == sequence and [r.stopped for r in rows] == [0] * (sequence - 1) + [1]
    assert json.loads(rows[-1].record)["reason"] == "operator_emergency_stop"
    assert rows[-1].state == rows[-2].state
    assert journal.emergency_stop(db) == sequence
    db.dispose()
    try:
        replay("resume")
    except journal.JournalStopped:
        pass
    else:
        raise AssertionError("restarted after operator stop")
    assert replay("verify") == result
    return result["state"]


def competing_stops_probe(db: Engine) -> None:
    """Hold the writer before its fill update while two operators try to seal sequence 3."""
    replay = _partial_replay(db)
    ready = Barrier(2, timeout=10)

    def compete(conn, cursor, statement, parameters, context, many):
        if not statement.startswith("UPDATE ") or "risk_checkpoint" not in statement:
            return
        values = context.compiled_parameters[0]
        if "sequence" not in values:
            # Both stop calls have checked out separate connections. Neither holds a lock yet.
            ready.wait()
        elif values["sequence"] == 3 and values["stopped"] == 0:
            with ThreadPoolExecutor(max_workers=2) as workers:
                sealed = list(workers.map(journal.emergency_stop, (db, db)))
            assert sealed == [3, 3]

    event.listen(db, "before_cursor_execute", compete)
    try:
        replay("new")
        raise AssertionError("stale fill was accepted after operator stop")
    except ValueError as exc:
        assert str(exc) == "concurrent risk ledger change"
    finally:
        event.remove(db, "before_cursor_execute", compete)
    state = _check_seal(db, replay, 3)
    assert state["pending"]["debit"] == "9.91980990"
    account = state["account"]
    assert account["cash_aud"] == "50.00" and account["fees_aud"] == "0"
    assert account["positions"][B]["quantity"] == "0"
    print(db.dialect.name, "two competing stops preserved one reservation and prevented a fill")


def _interrupt_write(db, operation, sequence, *, after_commit):
    """Interrupt after insertion, either before commit or after the real driver commits."""
    inserted = False
    commit = db.dialect.do_commit

    def inserted_row(conn, cursor, statement, parameters, context, many):
        nonlocal inserted
        if (
            statement.startswith("INSERT INTO ") and "risk_entries" in statement
            and context.compiled_parameters[0]["sequence"] == sequence
        ):
            inserted = True
            if not after_commit:
                raise InterruptedError("before commit")

    def lose_ack(connection):
        commit(connection)
        if inserted:
            raise InterruptedError("after commit")

    event.listen(db, "after_cursor_execute", inserted_row)
    try:
        with patch.object(db.dialect, "do_commit", lose_ack):
            operation()
        raise AssertionError("write fault was not injected")
    except InterruptedError as exc:
        assert inserted and str(exc) == ("after commit" if after_commit else "before commit")
    finally:
        event.remove(db, "after_cursor_execute", inserted_row)
        db.dispose()


def ambiguous_stop_probe(db: Engine) -> None:
    """A committed partial fill survives both a rolled-back stop and a lost stop reply."""
    replay = _partial_replay(db)

    def prefix():
        with db.connect() as conn:
            tip = conn.execute(select(journal.checkpoint)).one()
            rows = conn.execute(select(journal.entries).order_by(journal.entries.c.sequence)).all()
        assert (tip.sequence, tip.stopped, len(rows)) == (3, 0, 3)
        assert rows[-1].state == tip.state and not rows[-1].stopped
        assert json.loads(rows[-1].record)["outcome"]["status"] == "partial"
        return tip, rows

    _interrupt_write(db, lambda: replay("new"), 3, after_commit=True)
    committed = prefix()
    _interrupt_write(db, lambda: journal.emergency_stop(db), 4, after_commit=False)
    assert prefix() == committed
    _interrupt_write(db, lambda: journal.emergency_stop(db), 4, after_commit=True)
    state = _check_seal(db, replay, 4)
    assert state == json.loads(committed[0].state) and state["pending"] is None
    account = state["account"]
    assert account["cash_aud"] == "40.23049025" and account["fees_aud"] == "0.019509750"
    assert account["positions"][B] == {"basis_aud": "9.76950975", "quantity": "0.065"}
    print(db.dialect.name, "lost fill and stop replies reconciled without a second posting")


def risk_boundary_probe(db: Engine) -> None:
    """Recover a suspended portfolio across midnight, then enforce a new peak after restart."""
    midnight = 1_798_207_200_000  # 26 December 2026, Brisbane. 14:00 UTC the previous day.
    start = midnight - 1500
    # The final rebound must never reach a ledger stopped at the preceding loss.
    prices = (100, 100, 135, 87, 100, 101, 210, 140, 220)
    checks = []
    raw = make_engine("sqlite://")
    try:
        Base.metadata.create_all(raw)
        save_quote(raw, AudQuote(start, start, "1.499", "1.5", "20", "20"))
        for i, ask in enumerate(prices):
            stamp = start + i * 300
            save_depth(raw, dict(
                symbol=B, update_id=i + 1, event_ms=stamp, received_ms=stamp,
                bids=[[str(ask - Decimal("0.01") - j), "1"] for j in range(20)],
                asks=[[str(ask + j), "1"] for j in range(20)],
                known_bid_levels=20, known_ask_levels=20,
                snapshot_limit_per_side=1000, display_levels_per_side=20,
            ), stamp)
            checks.append(Observation(
                stamp, {B: Reference(i + 1, SOURCE, True, False, ("okx_spot",))},
                "kraken_spot", start, True, True, False, True, qualified_until_ms=stamp + 300,
            ))
        data = [capture(raw, B, start, start + len(prices) * 300)]
    finally:
        raw.dispose()
    orders = (
        LimitDecision("entry", B, "buy", "0.06", start, Limit("100", "FOK")),
        LimitDecision("add", B, "buy", "0.06", midnight - 300, Limit("100", "FOK")),
    )

    def replay(mode: journal.Mode, pause_at: int | None = None):
        shutdown = Event()

        def pause(conn, cursor, statement, parameters, context, many):
            if (
                statement.startswith("INSERT INTO ")
                and "risk_entries" in statement
                and context.compiled_parameters[0]["sequence"] == pause_at
            ):
                shutdown.set()

        event.listen(db, "after_cursor_execute", pause)
        try:
            return engine.run(
                db, data, tuple(checks), orders, rules={B: Rules.parse(info())},
                fx_tick=Decimal("0.00001"), mode=mode, shutdown=shutdown,
            )
        finally:
            event.remove(db, "after_cursor_execute", pause)
            db.dispose()

    loss = replay("new", 4)
    assert (loss["status"], loss["sequence"]) == ("paused", 4)
    limits = loss["state"]["limits"]
    assert limits["equity"] == "48.79023165" and limits["suspended"]
    account = loss["state"]["account"]
    assert account["cash_aud"] == "40.98199100"
    assert account["positions"][B]["quantity"] == "0.06"

    recovered = replay("resume", 5)
    assert (recovered["status"], recovered["sequence"]) == ("paused", 5)
    prior = recovered["state"]["limits"]
    assert prior["equity"] == "49.95711438" and prior["suspended"]
    high = replay("resume", 7)
    assert (high["status"], high["sequence"]) == ("paused", 7)
    peak = high["state"]["limits"]
    assert peak["equity"] == peak["peak"] == "59.83073747"
    assert peak["opening"] == prior["equity"] and not peak["suspended"]

    stopped = replay("resume")
    assert (stopped["status"], stopped["sequence"]) == ("stopped", 8)
    final = stopped["state"]["limits"]
    assert final["stop_reason"] == "drawdown" and final["peak"] == peak["peak"]
    assert final["equity"] == "53.54752278" and not final["suspended"]
    assert stopped["state"]["account"] == account
    try:
        replay("resume")
    except journal.JournalStopped:
        pass
    else:
        raise AssertionError("drawdown stop cleared after restart")
    assert replay("verify") == stopped
    with db.connect() as conn:
        query = select(journal.entries.c.record).order_by(journal.entries.c.sequence)
        rows = [json.loads(record) for record in conn.scalars(query)]
    assert len(rows) == 8 and rows[-1]["at_ms"] == midnight + 600
    assert "daily_suspension" in rows[4]["decision"]["reasons"]
    reset = rows[5]
    assert reset["at_ms"] == midnight and reset["boundary_equity"] == prior["equity"]
    assert reset["limits"]["opening"] == prior["equity"] != reset["limits"]["equity"]
    assert reset["limits"]["peak"] == limits["peak"] == "53.09872173"
    assert not reset["limits"]["suspended"] and not reset["limits"]["boundary_missing"]
    print(db.dialect.name, "risk suspension, Brisbane reset and permanent drawdown stop verified")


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
    boundary_namespace = "risk_boundary_ci_" + uuid4().hex
    with database.begin() as connection:
        connection.execute(CreateSchema(boundary_namespace))
    risk_boundary_probe(database.execution_options(schema_translate_map={None: boundary_namespace}))
    for check in (competing_stops_probe, ambiguous_stop_probe):
        stop_namespace = "risk_stop_ci_" + uuid4().hex
        with database.begin() as connection:
            connection.execute(CreateSchema(stop_namespace))
        check(database.execution_options(schema_translate_map={None: stop_namespace}))
