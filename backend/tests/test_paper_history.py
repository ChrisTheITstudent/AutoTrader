"""M2 capture through SQL restart tests. No broker and no network."""

import json
import sys
from dataclasses import asdict, replace
from decimal import Decimal

import pytest
from sqlalchemy import delete, event, select, update
from sqlalchemy.exc import OperationalError

from app.db import Base, make_engine
from app.market_data.archive import capture
from app.market_data.aud_quote import AudQuote, save_quote
from app.market_data.depth_storage import save_depth
from app.paper.history import Decision, History, simulate
from app.paper.ledger import checkpoint, entries, run
from app.paper.replay import Costs
from scripts import paper_history

B = "BTCUSDT"
E = "ETHUSDT"
T = 1_800_000_000_000


def decision(i=1, symbol=B, side="buy", qty="0.06"):
    return Decision(str(i), symbol, side, qty, T + i * 1000)


def segment(
    symbol=B, *, delay=0, fx=0, price=100, capacity="1000", source="kraken_spot", begin=0, end=7000
):
    db = make_engine("sqlite://")
    try:
        Base.metadata.create_all(db)
        save_quote(db, AudQuote(T + fx, T + fx, "1.499", "1.5", capacity, capacity), source)
        for i in range(7):
            stamp = T + i * 1000 + 300
            ask = price if i == 1 else 100
            book = dict(
                symbol=symbol,
                update_id=i + 1,
                event_ms=stamp,
                received_ms=stamp + 10,
                bids=[[str(99 - j), "1"] for j in range(20)],
                asks=[[str(ask + j), "1"] for j in range(20)],
                known_bid_levels=20,
                known_ask_levels=20,
                snapshot_limit_per_side=1000,
                display_levels_per_side=20,
            )
            save_depth(db, book, stamp + 20 + (delay if i == 1 else 0))
        return capture(db, symbol, T + begin, T + end)
    finally:
        db.dispose()


@pytest.fixture
def archives():
    return [segment(), segment(E)]


@pytest.fixture
def db(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'ledger.db'}")
    yield engine
    engine.dispose()


def records(db):
    with db.connect() as conn:
        return [
            json.loads(s)
            for s in conn.scalars(select(entries.c.record).order_by(entries.c.sequence))
        ]


def test_cross_symbol_round_trip(db, archives):
    plan = (decision(), decision(2, E), decision(3, B, "sell"), decision(4, E, "sell"))
    result = run(db, archives, plan, mode="new")
    assert result["filled"] == 4
    first, second, third, last = records(db)
    assert second["before"] == first["after"]
    assert Decimal(second["after"]["cash_aud"]) == Decimal("31.963982")
    assert third["after"]["positions"][E] == second["after"]["positions"][E]
    assert Decimal(last["after"]["cash_aud"]) == 50 + Decimal(last["after"]["realized_aud"])
    assert all(Decimal(p["quantity"]) == 0 for p in last["after"]["positions"].values())
    assert run(db, archives, plan, mode="verify") == result


def test_exposure_is_shared(db, archives):
    run(db, archives, (decision(qty="0.1"), decision(2, E, qty="0.1")), mode="new")
    first, second = records(db)
    assert first["status"] == "filled"
    assert second["reason"] == "exposure_limit"
    assert second["after"] == first["after"]


@pytest.mark.parametrize("qty,expected", [("0.165", "filled"), ("0.166", "rejected")])
def test_cash_after_loss_can_bind_before_absolute_cap(db, archives, qty, expected):
    # A BTC round trip leaves AUD 49.78041964. Both ETH requests cost less
    # than 25, but only the smaller one leaves enough cash to cover exposure.
    plan = (
        decision(qty="0.1"),
        decision(2, B, "sell", "0.1"),
        decision(3, E, qty=qty),
    )
    result = run(db, archives, plan, mode="new")
    bought, sold, candidate = records(db)
    assert bought["status"] == sold["status"] == "filled"
    assert Decimal(sold["after"]["cash_aud"]) == Decimal("49.78041964")
    assert candidate["before"] == sold["after"] and candidate["status"] == expected
    exposure = Decimal(candidate["candidate_exposure_aud"])
    assert exposure < 25
    if expected == "rejected":
        assert candidate["reason"] == "exposure_limit"
        assert exposure > Decimal("49.78041964") - exposure
        assert candidate["after"] == candidate["before"]
    else:
        assert exposure <= Decimal(candidate["after"]["cash_aud"])
    db.dispose()
    assert run(db, archives, plan, mode="resume") == result
    assert records(db) == [bought, sold, candidate]


def test_other_symbol_cannot_release_exposure_by_falling_below_cost(db):
    # BTC bought at 101 is now offered at 100. The cheaper mark alone would
    # admit the ETH buy, but its fee-inclusive cost plus BTC basis exceeds 25.
    plan = (decision(qty="0.1"), decision(2, E, qty="0.066"))
    run(db, [segment(price=101), segment(E)], plan, mode="new")
    btc, eth = records(db)
    assert btc["status"] == "filled" and eth["reason"] == "exposure_limit"
    assert Decimal(eth["other_mark"]["asks"][0][0]) == 100
    assert Decimal(eth["candidate_exposure_aud"]) == Decimal("25.10012505")
    assert eth["after"] == eth["before"] == btc["after"]


def test_shared_fx_capacity(db):
    run(
        db,
        [segment(capacity="10"), segment(E, capacity="10")],
        (decision(), decision(2, E)),
        mode="new",
    )
    assert records(db)[1]["reason"] == "insufficient_fx_depth"


def test_conflicting_shared_quote(archives):
    with pytest.raises(ValueError, match="conflicting"):
        History([archives[0], segment(E, capacity="10")])


def test_first_book_never_skipped(db):
    run(db, [segment(price=105)], (decision(),), mode="new")
    row = records(db)[0]
    assert row["execution_update"] == 2 and row["reference_update"] == 1
    assert row["reason"] == "excessive_slippage"


@pytest.mark.parametrize("delay,expected", [(0, "unusable_fx"), (150, "filled")])
def test_sampling_availability_and_fx(db, delay, expected):
    run(db, [segment(delay=delay, fx=1400)], (decision(),), mode="new")
    row = records(db)[0]
    assert row["available_ms"] == T + 1320 + delay
    assert row.get("reason", row["status"]) == expected


def test_no_future_mark_or_fabricated_book(db):
    run(db, [segment()], (decision(0), decision(7)), mode="new")
    assert [r["reason"] for r in records(db)] == ["missing_mark", "no_execution_book"]


def test_segments_and_independent_quote():
    raw = [segment(end=1200, source="independent_reserve"), segment(begin=1200)]
    row = json.loads(next(simulate(History(raw), (decision(),), Costs())))
    assert row["sample"]["fx_source"] == "independent_reserve"
    assert row["status"] == "filled"
    with pytest.raises(ValueError, match="contiguous"):
        History([raw[0], segment(begin=1300)])


def test_corrupt_segment(db, archives):
    with pytest.raises(ValueError):
        run(db, [archives[0][:-4]], (decision(),), mode="new")


def test_atomic_crash_and_idempotent_restart(db, archives):
    plan = (decision(), decision(2, E), decision(3, B, "sell"), decision())

    def crash(conn, cursor, sql, params, context, many):
        if sql.startswith("INSERT INTO paper_entries") and params[0] == 2:
            raise RuntimeError("power loss")

    event.listen(db, "before_cursor_execute", crash)
    with pytest.raises(RuntimeError, match="power loss"):
        run(db, archives, plan, mode="new")
    event.remove(db, "before_cursor_execute", crash)
    db.dispose()
    assert len(records(db)) == 1
    with pytest.raises(ValueError, match="incomplete"):
        run(db, archives, plan, mode="verify")
    result = run(db, archives, plan, mode="resume")
    assert result["filled"] == 3 and records(db)[-1]["reason"] == "duplicate_order"
    db.dispose()
    assert run(db, archives, plan, mode="resume") == result
    assert len(records(db)) == 4
    assert records(db) == [json.loads(line) for line in simulate(History(archives), plan, Costs())]


@pytest.mark.parametrize("damage", ["balance", "delete", "record", "count"])
def test_reconciliation_stops_on_damage(db, archives, damage):
    plan = (decision(), decision(2, E))
    run(db, archives, plan, mode="new")
    with db.begin() as conn:
        conn.execute(
            {
                "balance": update(checkpoint).values(balance="{}"),
                "delete": delete(entries).where(entries.c.sequence == 1),
                "record": update(entries).values(record="{}"),
                "count": update(checkpoint).values(sequence=1),
            }[damage]
        )
    with pytest.raises(ValueError, match="mismatch"):
        run(db, archives, plan, mode="resume")


def test_pinned_inputs(db, archives):
    plan = (decision(),)
    with pytest.raises(OperationalError):
        run(db, archives, plan, mode="resume")
    run(db, archives, plan, mode="new")
    for data, orders, costs in [
        (archives, plan, Costs(fx_bps=25)),
        (archives, (decision(qty="0.07"),), Costs()),
        (archives[:1], plan, Costs()),
    ]:
        with pytest.raises(ValueError, match="input mismatch"):
            run(db, data, orders, mode="resume", costs=costs)
    with pytest.raises(ValueError, match="populated"):
        run(db, archives, plan, mode="new")


def test_serial_and_identity(db, archives):
    plan = (decision(), replace(decision(2), decision_ms=T + 1310), decision(3, E, "sell"))
    run(db, archives, plan, mode="new")
    assert [r.get("reason") for r in records(db)] == [None, "out_of_order", "short_sale"]


def test_cli(tmp_path, monkeypatch, capsys, archives):
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps([asdict(decision())]))
    archive = tmp_path / "one.atmarket"
    archive.write_bytes(archives[0])
    args = [str(tmp_path / "book.db"), str(plan), str(archive)]
    for mode in ["new", "resume", "verify"]:
        monkeypatch.setattr(sys, "argv", ["paper_history", mode, *args])
        paper_history.main()
        assert json.loads(capsys.readouterr().out)["filled"] == 1
    with pytest.raises(FileExistsError):
        monkeypatch.setattr(sys, "argv", ["paper_history", "new", *args])
        paper_history.main()


def test_partial_disposal_after_second_symbol(db, archives):
    plan = (
        decision(qty="0.105"),
        decision(2, E),
        decision(3, B, "sell", "0.051"),
        decision(4, E, "sell"),
        decision(5, B, "sell", "0.054"),
    )
    result = run(db, archives, plan, mode="new")
    assert result["filled"] == 5
    for row in records(db):
        state = row["after"]
        assert Decimal(state["cash_aud"]) + sum(
            Decimal(p["basis_aud"]) for p in state["positions"].values()
        ) == 50 + Decimal(state["realized_aud"])
    assert Decimal(result["balance"]["cash_aud"]) == 50 + Decimal(result["balance"]["realized_aud"])


def test_verify_is_read_only(db, archives):
    plan = (decision(),)
    run(db, archives, plan, mode="new")

    def observe(conn, cursor, sql, params, context, many):
        assert sql.startswith("SELECT")

    event.listen(db, "before_cursor_execute", observe)
    try:
        run(db, archives, plan, mode="verify")
    finally:
        event.remove(db, "before_cursor_execute", observe)


def test_invalid_decision_schema():
    with pytest.raises(ValueError):
        replace(decision(), quantity=0.1)
    with pytest.raises(ValueError):
        replace(decision(), decision_ms=True)


def test_missing_other_mark_blocks_increased_exposure(db):
    first = segment(end=2000)
    # Extend the second symbol's timeline, leaving the first position without a fresh mark.
    data = make_engine("sqlite://")
    try:
        Base.metadata.create_all(data)
        save_quote(data, AudQuote(T + 19500, T + 19500, "1.499", "1.500", "50", "50"))
        for i in (19, 20):
            t = T + i * 1000 + 300
            save_depth(
                data,
                dict(
                    symbol=E,
                    update_id=i,
                    event_ms=t,
                    received_ms=t,
                    bids=[[str(99 - j), "1"] for j in range(20)],
                    asks=[[str(100 + j), "1"] for j in range(20)],
                    known_bid_levels=20,
                    known_ask_levels=20,
                    snapshot_limit_per_side=1000,
                    display_levels_per_side=20,
                ),
                t,
            )
        second = capture(data, E, T, T + 21000)
    finally:
        data.dispose()
    run(db, [first, second], (decision(), decision(20, E)), mode="new")
    initial, blocked = records(db)
    assert initial["status"] == "filled"
    assert blocked["reason"] == "unusable_mark"
    assert blocked["before"] == blocked["after"]


def test_past_decision_does_not_use_later_ask(db):
    run(db, [segment(price=101)], (decision(),), mode="new")
    row = records(db)[0]
    assert row["reference_price"] == "100"
    assert Decimal(row["vwap_usdt"]) == 101
    assert row["status"] == "filled"


def test_fx_capacity_rebuilt_after_restart(db):
    data = [segment(capacity="10"), segment(E, capacity="10")]
    plan = (decision(), decision(2, E))

    def stop(conn, cursor, sql, params, context, many):
        if sql.startswith("INSERT INTO paper_entries") and params[0] == 2:
            raise RuntimeError("interrupted")

    event.listen(db, "before_cursor_execute", stop)
    with pytest.raises(RuntimeError):
        run(db, data, plan, mode="new")
    event.remove(db, "before_cursor_execute", stop)
    db.dispose()
    run(db, data, plan, mode="resume")
    assert records(db)[1]["reason"] == "insufficient_fx_depth"


def test_concurrent_writer_cannot_double_post(db, archives, monkeypatch):
    from app.paper import ledger

    plan = (decision(),)
    original = ledger.simulate

    def competing(*args):
        monkeypatch.setattr(ledger, "simulate", original)
        run(db, archives, plan, mode="resume")
        yield from original(*args)

    monkeypatch.setattr(ledger, "simulate", competing)
    with pytest.raises(ValueError, match="concurrent"):
        run(db, archives, plan, mode="new")
    assert len(records(db)) == 1
    assert run(db, archives, plan, mode="verify")["filled"] == 1
