"""The separate reconciliation cannot repair the original historical interval."""

import json
from decimal import Decimal
from functools import partial
from pathlib import Path
from threading import Event

import pytest
from saved_risk_probe import read_ledger
from sqlalchemy import inspect, update

from app.backtest.late_orders import measure_late
from app.db import make_engine
from app.midnight.late_orders import OUTCOMES, confirmation
from app.midnight.orders import FIRST, Plan, record
from app.midnight.tape import digest, wire
from app.risk import journal, late_orders, midnight_orders
from scripts.late_orders import snapshot

PIN = "26273d0dcae3d6a0cf550daf12fcb05f5945ba86559e1915874e947c5d1f0367"


def test_independent_statements_verification_and_no_qualification():
    raw = snapshot()
    cases = json.loads(raw)["cases"]
    assert len(cases) == len({c["receipt"] for c in cases}) == 8
    assert len({c["parent"] for c in cases}) == 4
    for c in cases:
        assert c["original"] == "unresolved" and c["blocked"]
        assert c["effective_ms"] == FIRST + 500 * c["stress"]
        assert c["received_ms"] == FIRST + 2500
        assert c["confirmed_ms"] == FIRST + 3000
        assert c["net_aud"] is c["equity_aud"] is None and not c["windows"]
        assert not c["qualified"]
        assert c["credited_learning_days"] == c["credited_paper_days"] == c["credited_trades"] == 0
        assert Decimal(c["cash_aud"]) + Decimal(c["basis_aud"]) == 50
        assert c["realised_aud"] == "0"
        if c["status"] == "filled":
            assert c["fills"] == 1 and c["quantity"] == "0.060"
            assert c["cash_aud"] == ("40.97297975" if c["stress"] else "40.98199100")
            assert Decimal(c["fees_aud"]) == Decimal(c["basis_aud"]) - 9
            assert Decimal(c["basis_aud"]) < Decimal(c["original_reserved_aud"])
        else:
            assert c["status"] == "cancelled" and c["cash_aud"] == "50.00"
            assert c["quantity"] == c["fees_aud"] == "0" and c["fills"] == 0
    dashboard = Path(__file__).resolve().parents[2] / 'frontend' / 'src' / 'late.json'
    assert digest(raw) == PIN and raw == dashboard.read_bytes().replace(b'\r\n', b'\n')


@pytest.fixture
def original(tmp_path):
    source = make_engine(f"sqlite:///{tmp_path}/source.db")
    db = make_engine(f"sqlite:///{tmp_path}/late.db")
    try:
        plan = Plan("unknown")
        tape = record(plan)
        receipt = midnight_orders.run(source, plan, tape, mode="new")["receipt"]
        submit = partial(late_orders.run, db, source, plan, tape, expected_receipt=receipt)
        yield db, source, plan, tape, receipt, submit
    finally:
        db.dispose()
        source.dispose()


@pytest.mark.parametrize("first", OUTCOMES)
def test_conflicting_submission_seals_only_linked_journal(original, first):
    db, source, plan, _, receipt, submit = original
    before = read_ledger(source)
    one = confirmation(plan, receipt, first)
    other = confirmation(plan, receipt, next(x for x in OUTCOMES if x != first))
    result = submit(one, mode="new")
    posted = read_ledger(db)
    assert submit(one, mode="resume", expected_sequence=1) == result
    with pytest.raises(ValueError):
        submit(other, mode="verify")
    assert read_ledger(db) == posted
    with pytest.raises(ValueError, match="conflicting"):
        submit(other, mode="resume", expected_sequence=1)
    with pytest.raises(ValueError):
        submit(one, mode="verify")
    with pytest.raises(ValueError):
        submit(one, mode="resume", expected_sequence=2)
    tip, rows = read_ledger(db)
    assert tip.stopped and tip.sequence == 2
    assert rows[:-1] == posted[1] and tip.state == posted[0].state
    assert json.loads(rows[-1].record) == dict(kind="late_conflict", submitted=json.loads(other))
    with pytest.raises(ValueError):
        submit(other, mode="new")
    assert read_ledger(db) == (tip, rows)
    assert read_ledger(source) == before


def test_refuse_untrusted_inputs_before_creating_a_checkpoint(original):
    db, source, plan, tape, receipt, submit = original
    before = read_ledger(source)
    reply = confirmation(plan, receipt, "filled")
    obj = json.loads(reply)
    for key in obj:
        with pytest.raises(ValueError):
            submit(wire(dict(obj, **{key: None})), mode="new")
    for altered in (
        reply + b" ", bytearray(reply), reply.replace(b"0.060", b"0.059"),
        reply.replace(b'"cancel_ms":null', b'"cancel_ms":0'),
        wire(dict(obj, status="partial", filled="0.059", cancelled="0.001")),
        wire(dict(obj, received_ms=FIRST)), wire(dict(obj, effective_ms=FIRST+500)),
        wire(dict(obj, statement=dict(obj["statement"], cash_aud="50.00"))),
        confirmation(Plan("unknown", stress=True), receipt, "filled"),
        confirmation(plan, "0"*64, "filled"),
    ):
        with pytest.raises(ValueError):
            submit(altered, mode="new")
    for evidence in (tape[:-1], (*tape, tape[-1]), (*tape[:-1], b"{}")):
        with pytest.raises(ValueError):
            late_orders.run(db, source, plan, evidence, reply, expected_receipt=receipt, mode="new")
    with pytest.raises(ValueError):
        submit(confirmation(plan, "0"*64, "filled"), mode="new", expected_receipt="0"*64)
    with pytest.raises(ValueError):
        late_orders.run(source, source, plan, tape, reply, expected_receipt=receipt, mode="new")
    assert not inspect(db).get_table_names() and read_ledger(source) == before


@pytest.mark.parametrize("path", ["purchase", "cancel", "sale", "partial", "emergency",
                                  "suspension", "drawdown"])
def test_never_replace_another_order_or_stop(path):
    with pytest.raises(ValueError):
        confirmation(Plan(path), "0"*64, "filled")


@pytest.mark.parametrize("parent", [True, False])
def test_corruption_and_swapped_receipt_prevent_reporting(original, parent):
    db, source, plan, tape, receipt, submit = original
    reply = confirmation(plan, receipt, "filled")
    result = submit(reply, mode="new")
    measure = partial(measure_late, db, source, plan, tape, reply, expected_receipt=receipt)
    with pytest.raises(ValueError, match="external late receipt"):
        measure(expected_late=receipt)
    with (source if parent else db).begin() as conn:
        conn.execute(update(journal.entries).where(journal.entries.c.sequence == 1)
                     .values(record="{}"))
    with pytest.raises(ValueError):
        measure(expected_late=result["receipt"])


def test_conflict_before_posting_does_not_spend_or_release_any_money(original):
    db, source, plan, _, receipt, submit = original
    before = read_ledger(source)
    pause = Event()
    pause.set()
    fill = confirmation(plan, receipt, "filled")
    cancelled = confirmation(plan, receipt, "cancelled")
    assert submit(fill, mode="new", shutdown=pause)["status"] == "paused"
    with pytest.raises(ValueError, match="conflicting"):
        submit(cancelled, mode="resume", expected_sequence=0)
    tip, rows = read_ledger(db)
    assert tip.stopped and tip.sequence == 1 and tip.state == tip.initial
    assert json.loads(rows[0].record)["kind"] == "late_conflict"
    with pytest.raises(ValueError):
        submit(fill, mode="resume", expected_sequence=1)
    assert read_ledger(source) == before
