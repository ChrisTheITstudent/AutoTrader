"""Transaction faults in temporary M13 order ledgers. No provider or account access."""

import json
from collections.abc import Iterator
from decimal import Decimal
from functools import partial
from pathlib import Path

import pytest
from paper_sql_probe import _interrupt_write
from saved_risk_probe import read_ledger
from sqlalchemy import Engine, update

from app.backtest.design import BTC, ETH
from app.backtest.midnight_orders import measure_orders
from app.db import make_engine
from app.midnight.orders import END, FIRST, START, STEP, Plan, record
from app.midnight.tape import wire
from app.risk import journal
from app.risk.midnight_orders import run, verified

# The close and the first new-day price have the same time but different commitments.
RESERVED, CLOSE, PRICE, FINAL = 8, 9, 10, 14


@pytest.fixture
def db(tmp_path: Path) -> Iterator[Engine]:
    engine = make_engine(f"sqlite:///{tmp_path / 'orders.db'}")
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.mark.parametrize("plan", [
    Plan(path="purchase"), Plan(path="sale", asset=ETH),
    Plan(path="partial", asset=ETH, stress=True), Plan(path="cancel", stress=True),
])
def test_reservation_close_and_settlement_recover_exactly_once(
    db: Engine, tmp_path: Path, plan: Plan,
) -> None:
    tape = record(plan)
    clean = make_engine(f"sqlite:///{tmp_path / 'reference.db'}")
    try:
        expected = run(clean, plan, tape, mode="new")
        head, rows = read_ledger(clean)
        report = measure_orders(clean, plan, tape, expected_receipt=expected["receipt"])
    finally:
        clean.dispose()
    assert expected["status"] == "complete" and expected["sequence"] == FINAL
    assert report["complete"] and not report["qualified"] and report["credited_trades"] == 0
    events = [json.loads(row.record) for row in rows]
    assert [e["at_ms"] for e in events] == sorted([*range(START, END+1, STEP), FIRST])
    pending = json.loads(rows[RESERVED-1].state)
    close = json.loads(rows[CLOSE-1].state)
    assert close["pending"] == pending["pending"] and close["account"] == pending["account"]
    order = close["pending"]["order"]
    assert order["side"] == ("sell" if plan.path == "sale" else "buy")
    assert order["decision_ms"] == FIRST - STEP

    replay = partial(run, db, plan, tape)
    _interrupt_write(db, partial(replay, mode="new"), RESERVED, after_commit=True)
    count = RESERVED
    # A 750 ms delay can leave the request pending at the first new-day tick.
    for cut in (CLOSE, PRICE, PRICE + 1) if plan.stress else (CLOSE, PRICE):
        for committed in (False, True):
            resume = partial(replay, mode="resume", expected_sequence=count)
            _interrupt_write(db, resume, cut, after_commit=committed)
            count = cut if committed else cut - 1
            tip, prefix = read_ledger(db)
            assert tip.manifest == head.manifest and tip.initial == head.initial
            assert prefix == rows[:count]
    with pytest.raises(ValueError):
        verified(db, plan, tape)
    assert replay(mode="resume", expected_sequence=count) == expected
    assert replay(mode="resume", expected_sequence=FINAL) == expected
    assert read_ledger(db) == (head, rows)
    assert measure_orders(db, plan, tape, expected_receipt=expected["receipt"]) == report

    outcomes = [e["outcome"] for e in events if e.get("outcome", {}).get("status")
                in ("filled", "partial", "cancelled")]
    assert len({o["order_id"] for o in outcomes}) == len(outcomes)
    assert outcomes[-1]["order_id"] == order["order_id"]
    assert outcomes[-1]["status"] == {
        "partial": "partial", "cancel": "cancelled",
    }.get(plan.path, "filled")
    posted = [o for o in outcomes if o["status"] != "cancelled"]
    account = expected["state"]["account"]
    assert Decimal(account["cash_aud"]) == 50 + sum(
        Decimal(o["candidate_cash_delta_aud"]) for o in posted
    )
    assert Decimal(account["fees_aud"]) == sum(
        Decimal(o["exchange_fee_usdt"]) * Decimal(o["fx_aud"]) + Decimal(o["fx_fee_aud"])
        for o in posted
    )


def test_resume_refuses_stale_cut_changed_suffix_and_other_plan(db: Engine) -> None:
    plan = Plan(path="sale")
    tape = record(plan)
    _interrupt_write(db, partial(run, db, plan, tape, mode="new"), CLOSE, after_commit=True)
    original = read_ledger(db)
    other = Plan(path="sale", stress=True)
    for selected, stream, count in (
        (plan, tape, RESERVED), (plan, tape, PRICE), (plan, tape, None),
        (plan, tape[:-1] + (b"{}",), CLOSE), (other, record(other), CLOSE),
    ):
        with pytest.raises(ValueError):
            run(db, selected, stream, mode="resume", expected_sequence=count)
        assert read_ledger(db) == original
    result = run(db, plan, tape, mode="resume", expected_sequence=CLOSE)
    assert result["sequence"] == FINAL and result["state"]["pending"] is None
    assert measure_orders(db, plan, tape, expected_receipt=result["receipt"])["complete"]


@pytest.mark.parametrize("path", ["unknown", "emergency", "drawdown", "suspension"])
def test_lost_reply_cannot_turn_unknown_or_aborted_order_into_fill(db: Engine, path: str) -> None:
    plan = Plan(path=path)
    tape = record(plan)
    replay = partial(run, db, plan, tape)
    _interrupt_write(db, partial(replay, mode="new"), PRICE, after_commit=True)
    tip, prefix = read_ledger(db)
    close = json.loads(prefix[CLOSE-1].state)
    current = json.loads(tip.state)
    assert current["account"] == close["account"]
    assert current["pending"] == dict(close["pending"], invalidated=True)
    assert json.loads(prefix[-1].record)["outcome"]["status"] == "unresolved"
    if path in ("unknown", "suspension"):
        assert current["limits"]["suspended"] == (path == "suspension")
        resumed = replay(mode="resume", expected_sequence=PRICE)
        assert resumed["status"] == "unresolved" and resumed["state"] == current
    else:
        if path == "drawdown":
            assert Decimal(current["limits"]["peak"]) > 58
        assert tip.stopped and current["limits"]["stop_reason"] == path
        assert journal.emergency_stop(db) == PRICE
        with pytest.raises(journal.JournalStopped):
            replay(mode="resume", expected_sequence=PRICE)
    result, rows = verified(db, plan, tape)
    assert len(rows) == PRICE and read_ledger(db) == (tip, prefix)
    report = measure_orders(db, plan, tape, expected_receipt=result["receipt"])
    assert not report["complete"] and report["reasons"] and report["net_aud"] is None


@pytest.mark.parametrize("cut", [CLOSE, FINAL - 1, FINAL])
def test_manual_seal_cannot_be_swapped_for_completed_receipt(
    db: Engine, tmp_path: Path, cut: int,
) -> None:
    plan = Plan(path="partial")
    tape = record(plan)
    clean = make_engine(f"sqlite:///{tmp_path / 'unsealed.db'}")
    try:
        complete = run(clean, plan, tape, mode="new")
        _interrupt_write(db, partial(run, db, plan, tape, mode="new"), cut, after_commit=True)
        before = read_ledger(db)
        stop = partial(journal.emergency_stop, db)
        _interrupt_write(db, stop, cut + 1, after_commit=False)
        assert read_ledger(db) == before
        _interrupt_write(db, stop, cut + 1, after_commit=True)
        assert stop() == cut + 1
        result, rows = verified(db, plan, tape)
        assert result["status"] == "stopped" and result["state"] == json.loads(before[0].state)
        assert rows[-1][0]["kind"] == "manual_stop" and len(rows) == cut + 1
        assert complete["receipt"] != result["receipt"]
        with pytest.raises(journal.JournalStopped):
            run(db, plan, tape, mode="resume", expected_sequence=cut + 1)
        report = measure_orders(db, plan, tape, expected_receipt=result["receipt"])
        assert not report["complete"] and report["net_aud"] is None
        for ledger, swapped in ((clean, result), (db, complete)):
            with pytest.raises(ValueError):
                measure_orders(ledger, plan, tape, expected_receipt=swapped["receipt"])
    finally:
        clean.dispose()


def test_receipt_binds_the_request_even_when_both_cancellations_end_in_cash(
    db: Engine, tmp_path: Path,
) -> None:
    first = Plan(asset=BTC, path="cancel")
    second = Plan(asset=ETH, path="cancel")
    a, b = record(first), record(second)
    other = make_engine(f"sqlite:///{tmp_path / 'other.db'}")
    try:
        one, two = run(db, first, a, mode="new"), run(other, second, b, mode="new")
    finally:
        other.dispose()
    assert one["state"]["account"] == two["state"]["account"]
    assert one["receipt"] != two["receipt"]
    for wrong in (two["receipt"], "", True, None, FINAL):
        with pytest.raises(ValueError):
            measure_orders(db, first, a, expected_receipt=wrong)
    # Preserve the tip but replace the original reservation with the final state.
    _, rows = read_ledger(db)
    with db.begin() as conn:
        conn.execute(update(journal.entries).where(journal.entries.c.sequence == RESERVED)
                     .values(state=rows[-1].state))
    with pytest.raises(ValueError):
        measure_orders(db, first, a, expected_receipt=one["receipt"])


@pytest.mark.parametrize("cut", [CLOSE, PRICE])
@pytest.mark.parametrize("damage", ["missing", "late"])
def test_independent_emergency_survives_a_damaged_midnight_row_and_lost_reply(
    db: Engine, cut: int, damage: str,
) -> None:
    plan = Plan(path="emergency")
    full = record(plan)
    if damage == "late":
        row = json.loads(full[cut])
        receipt = row if cut == CLOSE else row["reply"]
        receipt["received_ms"] = FIRST + STEP
        tape = full[:cut] + (wire(row),) + full[cut+1:]
    else:
        tape = full[:cut]
    replay = partial(run, db, plan, tape)
    _interrupt_write(db, partial(replay, mode="new"), cut, after_commit=True)
    tip, prefix = read_ledger(db)
    prior = json.loads(prefix[RESERVED-1].state)
    result, rows = verified(db, plan, tape)
    event, state = rows[-1]
    assert tip.stopped and result["status"] == "stopped" and len(rows) == cut
    assert event["at_ms"] == FIRST and event["evidence_errors"]
    assert state["limits"]["stop_reason"] == "emergency" and state["limits"]["stopped"]
    assert state["limits"]["boundary_missing"] == (cut == CLOSE)
    assert state["pending"] == dict(prior["pending"], invalidated=True)
    assert state["account"] == prior["account"]
    with pytest.raises(journal.JournalStopped):
        replay(mode="resume", expected_sequence=cut)
    assert read_ledger(db) == (tip, prefix)
    report = measure_orders(db, plan, tape, expected_receipt=result["receipt"])
    assert not report["complete"] and report["stop_reason"] == "emergency"
    assert report["net_aud"] is None and report["last_equity_aud"] is None
