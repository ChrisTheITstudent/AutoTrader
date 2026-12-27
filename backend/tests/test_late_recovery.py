"""Late synthetic replies must survive recovery without rewriting the original refusal."""

import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from functools import partial
from threading import Barrier, Event

import pytest
from paper_sql_probe import _interrupt_write
from saved_risk_probe import read_ledger
from sqlalchemy import event, select

from app.backtest.design import BTC, ETH
from app.db import make_engine
from app.midnight.late_orders import confirmation
from app.midnight.orders import Plan, record
from app.risk import journal, midnight_orders
from app.risk.late_orders import run


@contextmanager
def _ledger(path):
    db = make_engine(f"sqlite:///{path}")
    try:
        yield db
    finally:
        db.dispose()


@pytest.fixture
def ledgers(tmp_path):
    with _ledger(tmp_path / "original.db") as source, _ledger(tmp_path / "reply.db") as db:
        yield source, db


def _request(source, *, outcome="filled", asset=BTC, stress=False):
    plan = Plan("unknown", asset, stress)
    tape = record(plan)
    result = midnight_orders.run(source, plan, tape, mode="new")
    assert result["sequence"] == 10 and result["status"] == "unresolved"
    assert result["state"]["pending"]["invalidated"]
    reply = confirmation(plan, result["receipt"], outcome)
    return partial(run, source=source, plan=plan, records=tape, reply=reply,
                   expected_receipt=result["receipt"])


def _empty_checkpoint(db):
    # Reopen the actual database even when the first posting failed before commit.
    db.dispose()
    with db.connect() as conn:
        tip = conn.execute(select(journal.checkpoint)).one()
        assert tip.sequence == 0 and tip.state == tip.initial and not tip.stopped
        assert conn.execute(select(journal.entries)).first() is None
    return tip


@pytest.mark.parametrize("asset,stress", [(BTC, False), (ETH, True)])
@pytest.mark.parametrize("outcome", ["filled", "cancelled"])
def test_atomic_post_and_lost_commit_reply(ledgers, tmp_path, asset, stress, outcome):
    source, db = ledgers
    request = _request(source, asset=asset, stress=stress, outcome=outcome)
    original = read_ledger(source)
    with _ledger(tmp_path / "uninterrupted.db") as clean:
        expected = request(clean, mode="new")
        reference = read_ledger(clean)
    assert expected["sequence"] == 1 and expected["status"] == "complete"

    _interrupt_write(db, partial(request, db, mode="new"), 1, after_commit=False)
    before = _empty_checkpoint(db)
    assert before.manifest == reference[0].manifest and before.initial == reference[0].initial
    with pytest.raises(ValueError):
        request(db, mode="verify")
    for bad in (None, False, 1):
        with pytest.raises(ValueError):
            request(db, mode="resume", expected_sequence=bad)
    assert _empty_checkpoint(db) == before

    retry = partial(request, db, mode="resume", expected_sequence=0)
    _interrupt_write(db, retry, 1, after_commit=True)
    assert read_ledger(db) == reference
    with pytest.raises(ValueError):
        retry()
    assert request(db, mode="verify") == expected
    assert request(db, mode="resume", expected_sequence=1) == expected
    assert read_ledger(db) == reference
    assert read_ledger(source) == original


def test_only_one_worker_can_consume_the_unposted_checkpoint(ledgers):
    source, db = ledgers
    request = _request(source)
    original = read_ledger(source)
    pause = Event()
    pause.set()
    result = request(db, mode="new", shutdown=pause)
    assert result["status"] == "paused" and result["sequence"] == 0
    _empty_checkpoint(db)
    gate = Barrier(2, timeout=30)

    def retry():
        gate.wait()
        try:
            return request(db, mode="resume", expected_sequence=0)
        except ValueError:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        attempts = [pool.submit(retry) for _ in range(2)]
        results = [job.result() for job in attempts]
    assert results.count(None) == 1
    posted = request(db, mode="verify")
    assert posted in results and posted["status"] == "complete"
    assert len(read_ledger(db)[1]) == posted["sequence"] == 1
    assert read_ledger(source) == original


@pytest.mark.parametrize("seal_source", [True, False])
@pytest.mark.parametrize("committed", [True, False])
def test_emergency_blocks_recovery_on_either_side_of_commit(ledgers, seal_source, committed):
    source, db = ledgers
    request = _request(source, outcome="cancelled")
    _interrupt_write(db, partial(request, db, mode="new"), 1, after_commit=committed)
    if not committed:
        _empty_checkpoint(db)
    target = source if seal_source else db
    count = 10 if seal_source else int(committed)
    seal = partial(journal.emergency_stop, target)
    _interrupt_write(target, seal, count + 1, after_commit=False)
    _interrupt_write(target, seal, count + 1, after_commit=True)
    assert seal() == count + 1
    stopped, rows = read_ledger(target)
    assert stopped.stopped and json.loads(rows[-1].record)["kind"] == "manual_stop"
    source_before = read_ledger(source)
    empty = seal_source and not committed
    before = _empty_checkpoint(db) if empty else read_ledger(db)
    with pytest.raises(ValueError):
        request(db, mode="resume", expected_sequence=0 if empty else before[0].sequence)
    with pytest.raises(ValueError):
        request(db, mode="verify")
    assert (_empty_checkpoint(db) if empty else read_ledger(db)) == before
    assert read_ledger(source) == source_before


def test_original_stop_during_late_post_prevents_a_successful_result(ledgers):
    source, db = ledgers
    request = _request(source)
    original = read_ledger(source)

    def stop_after_insert(conn, cursor, statement, parameters, context, many):
        if statement.startswith("INSERT INTO risk_entries"):
            assert journal.emergency_stop(source) == 11

    event.listen(db, "after_cursor_execute", stop_after_insert)
    try:
        with pytest.raises(ValueError):
            request(db, mode="new")
    finally:
        event.remove(db, "after_cursor_execute", stop_after_insert)
    sealed, rows = read_ledger(source)
    assert sealed.stopped and sealed.state == original[0].state
    assert rows[:-1] == original[1] and json.loads(rows[-1].record)["kind"] == "manual_stop"
    with pytest.raises(ValueError):
        request(db, mode="verify")
    assert read_ledger(source) == (sealed, rows)


def test_linked_stop_during_final_source_check_invalidates_the_receipt(ledgers):
    source, db = ledgers
    request = _request(source, outcome="cancelled")
    original = read_ledger(source)
    inserted = False
    stopped = False

    def mark_insert(conn, cursor, statement, parameters, context, many):
        nonlocal inserted
        if statement.startswith("INSERT INTO risk_entries"):
            inserted = True

    def seal_on_source_recheck(conn, cursor, statement, parameters, context, many):
        nonlocal stopped
        if inserted and not stopped:
            stopped = True
            assert journal.emergency_stop(db) == 2

    event.listen(db, "after_cursor_execute", mark_insert)
    event.listen(source, "before_cursor_execute", seal_on_source_recheck)
    try:
        with pytest.raises(ValueError):
            request(db, mode="new")
    finally:
        event.remove(source, "before_cursor_execute", seal_on_source_recheck)
        event.remove(db, "after_cursor_execute", mark_insert)
    assert stopped and read_ledger(source) == original
    tip, rows = read_ledger(db)
    assert tip.stopped and len(rows) == 2 and json.loads(rows[-1].record)["kind"] == "manual_stop"
    with pytest.raises(ValueError):
        request(db, mode="verify")
