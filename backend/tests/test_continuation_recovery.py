"""File-backed restart checks for a single isolated synthetic continuation."""

import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from functools import partial
from threading import Barrier, Event

import pytest
from paper_sql_probe import _interrupt_write
from saved_risk_probe import read_ledger
from sqlalchemy import event, inspect, select

from app.backtest.design import ETH
from app.db import make_engine
from app.midnight.continuation import Case
from app.midnight.late_orders import confirmation
from app.midnight.orders import Plan, record
from app.risk import journal, late_orders, midnight_orders
from app.risk.continuation import run


@contextmanager
def _exercise(root):
    root.mkdir(exist_ok=True)
    engines = tuple(make_engine(f"sqlite:///{root}/{name}.db")
                    for name in ("continuation", "source", "late"))
    try:
        yield engines
    finally:
        for engine in engines:
            engine.dispose()


@pytest.fixture
def exercise(tmp_path):
    with _exercise(tmp_path) as engines:
        yield engines


def _prepare(engines, outcome="cancelled"):
    db, source, late = engines
    plan = Plan("unknown", ETH, True)
    inputs = record(plan)
    parent = midnight_orders.run(source, plan, inputs, mode="new")["receipt"]
    reply = confirmation(plan, parent, outcome)
    linked = late_orders.run(late, source, plan, inputs, reply, mode="new",
                             expected_receipt=parent)["receipt"]
    return Case(plan, parent, linked, outcome)


def _empty(db):
    db.dispose()
    with db.connect() as conn:
        tip = conn.execute(select(journal.checkpoint)).one()
        assert tip.sequence == 0 and tip.state == tip.initial and not tip.stopped
        assert conn.execute(select(journal.entries)).first() is None
    return tip


def test_restart_before_and_after_late_reply_and_valuation_commits(exercise, tmp_path):
    with _exercise(tmp_path / "control") as control:
        case = _prepare(control, "filled")
        expected = run(*control, case, mode="new")
        reference = read_ledger(control[0])
    assert expected["status"] == "complete" and expected["sequence"] == 5

    db, source, late = exercise
    start = partial(run, *exercise, case)
    inputs = record(case.plan)
    original = midnight_orders.run(source, case.plan, inputs, mode="new")
    assert original["receipt"] == case.parent
    first = read_ledger(source)
    reply = confirmation(case.plan, case.parent, case.outcome)
    post = partial(late_orders.run, late, source, case.plan, inputs, reply,
                   expected_receipt=case.parent)

    # The expected receipt alone cannot establish a posting in this exercise.
    _interrupt_write(late, partial(post, mode="new"), 1, after_commit=False)
    _empty(late)
    with pytest.raises(ValueError):
        start(mode="new")
    assert inspect(db).get_table_names() == []
    _interrupt_write(late, partial(post, mode="resume", expected_sequence=0), 1,
                     after_commit=True)
    assert post(mode="verify")["receipt"] == case.linked
    linked = read_ledger(late)

    # Recover from a rolled-back first mark and a committed third mark with a lost reply.
    _interrupt_write(db, partial(start, mode="new"), 1, after_commit=False)
    _empty(db)
    retry = partial(start, mode="resume", expected_sequence=0)
    _interrupt_write(db, retry, 3, after_commit=True)
    tip, prefix = read_ledger(db)
    assert tip.sequence == 3 and prefix == reference[1][:3]
    with pytest.raises(ValueError):
        retry()
    with pytest.raises(ValueError):
        start(mode="verify")
    assert read_ledger(db) == (tip, prefix)
    assert start(mode="resume", expected_sequence=3) == expected
    assert start(mode="verify") == expected
    assert read_ledger(db) == reference
    assert read_ledger(source) == first and read_ledger(late) == linked


def test_one_writer_consumes_the_checkpoint_and_another_destination_cannot_fork(exercise, tmp_path):
    case = _prepare(exercise)
    db, source, late = exercise
    parents = read_ledger(source), read_ledger(late)
    pause = Event()
    pause.set()
    paused = run(*exercise, case, mode="new", shutdown=pause)
    assert paused["status"] == "paused" and paused["sequence"] == 0
    before = _empty(db)
    for invalid in (None, False, 1):
        with pytest.raises(ValueError):
            run(*exercise, case, mode="resume", expected_sequence=invalid)
    assert _empty(db) == before
    gate = Barrier(2, timeout=30)

    def contender():
        gate.wait()
        try:
            return run(*exercise, case, mode="resume", expected_sequence=0)
        except ValueError:
            return None

    with ThreadPoolExecutor(max_workers=2) as workers:
        jobs = [workers.submit(contender) for _ in range(2)]
        results = [job.result() for job in jobs]
    assert results.count(None) == 1
    result = run(*exercise, case, mode="verify")
    assert result in results and result["status"] == "complete"
    committed = read_ledger(db)
    assert committed[0].sequence == 5
    with _exercise(tmp_path / "other") as other:
        with pytest.raises(ValueError):
            run(other[0], source, late, case, mode="new")
        assert inspect(other[0]).get_table_names() == []
    assert read_ledger(db) == committed
    assert (read_ledger(source), read_ledger(late)) == parents


@pytest.mark.parametrize("target", ["continuation", "source", "late", "conflict"])
def test_a_later_seal_revokes_the_originally_verified_result(exercise, target):
    case = _prepare(exercise)
    db, source, late = exercise
    start = partial(run, *exercise, case)
    result = start(mode="new")
    assert result["status"] == "complete"
    if target == "conflict":
        other = confirmation(case.plan, case.parent, "filled")
        with pytest.raises(ValueError, match="conflicting"):
            late_orders.run(late, source, case.plan, record(case.plan), other,
                            expected_receipt=case.parent, mode="resume", expected_sequence=1)
        sealed = late
    else:
        sealed = {"continuation": db, "source": source, "late": late}[target]
        journal.emergency_stop(sealed)
    tip, rows = read_ledger(sealed)
    assert tip.stopped and json.loads(rows[-1].record)["kind"] == (
        "late_conflict" if target == "conflict" else "manual_stop")
    saved = [read_ledger(engine) for engine in exercise]
    with pytest.raises(ValueError):
        start(mode="verify")
    with pytest.raises(ValueError):
        start(mode="resume", expected_sequence=saved[0][0].sequence)
    assert [read_ledger(engine) for engine in exercise] == saved


@pytest.mark.parametrize("phase", ["last_insert", "final_read"])
def test_late_stop_during_the_last_mark_prevents_a_successful_receipt(exercise, phase):
    case = _prepare(exercise)
    db, source, late = exercise
    original = read_ledger(source)
    linked = read_ledger(late)

    inserted = stopped = False

    def interrupt(conn, cursor, statement, parameters, context, many):
        nonlocal inserted, stopped
        if (statement.startswith("INSERT INTO risk_entries")
                and context.compiled_parameters[0]["sequence"] == 5):
            inserted = True
        # A stop can also arrive after the last ancestor replay during final verification.
        if (inserted and not stopped
                and (phase == "last_insert" or statement.startswith("SELECT risk_entries."))):
            stopped = True
            assert journal.emergency_stop(late) == 2

    event.listen(db, "after_cursor_execute", interrupt)
    try:
        with pytest.raises(ValueError):
            run(*exercise, case, mode="new")
    finally:
        event.remove(db, "after_cursor_execute", interrupt)
    assert stopped
    tip, rows = read_ledger(late)
    assert tip.stopped and rows[:-1] == linked[1] and tip.state == linked[0].state
    with pytest.raises(ValueError):
        run(*exercise, case, mode="verify")
    assert read_ledger(source) == original


def test_manual_stop_cannot_impersonate_a_scheduled_stop_at_the_same_sequence(exercise):
    case = replace(_prepare(exercise), path="emergency")
    db = exercise[0]
    start = partial(run, *exercise, case)
    _interrupt_write(db, partial(start, mode="new"), 2, after_commit=True)
    before, prefix = read_ledger(db)
    assert journal.emergency_stop(db) == 3
    stopped, rows = read_ledger(db)
    assert rows[:-1] == prefix and stopped.state == before.state
    assert json.loads(rows[-1].record)["kind"] == "manual_stop"
    with pytest.raises(ValueError):
        start(mode="verify")
    with pytest.raises(ValueError):
        start(mode="resume", expected_sequence=3)
    assert read_ledger(db) == (stopped, rows)
