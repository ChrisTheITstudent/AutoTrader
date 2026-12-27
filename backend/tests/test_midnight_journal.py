"""Restart the synthetic two-day M4 ledger without replaying a fill or releasing a stop."""

import json
from collections.abc import Iterator
from functools import partial
from pathlib import Path
from threading import Event

import pytest
from paper_sql_probe import _interrupt_write
from saved_risk_probe import read_ledger
from sqlalchemy import Engine, update

from app.backtest.design import ETH
from app.db import make_engine
from app.midnight.tape import FIRST, LAST, Plan, record
from app.risk import journal
from app.risk.midnight import run, verified

# Seven opening events, then the first and last distinct marks in each span.
# The first close and the following mark have equal times but different sequence numbers.
CLOSE, NEXT, END = 14, 15, 21


@pytest.fixture
def db(tmp_path: Path) -> Iterator[Engine]:
    engine = make_engine(f"sqlite:///{tmp_path / 'restart.db'}")
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.mark.parametrize("plan", [Plan(), Plan(ETH, True, True, "reversal")])
def test_interrupt_both_closes_and_the_same_time_price(
    db: Engine, tmp_path: Path, plan: Plan,
) -> None:
    tape = record(plan)
    reference = make_engine(f"sqlite:///{tmp_path / 'reference.db'}")
    try:
        expected = run(reference, plan, tape, mode="new")
        head, all_rows = read_ledger(reference)
        assert expected["sequence"] == END and expected["status"] == "complete"
    finally:
        reference.dispose()

    # Lose the first reservation reply. Then roll back and lose the reply
    # to a committed retry at each critical transition.
    replay = partial(run, db, plan, tape)
    _interrupt_write(db, partial(replay, mode="new"), 4, after_commit=True)
    assert json.loads(read_ledger(db)[0].state)["pending"] is not None
    count = 4
    for cut in (CLOSE, NEXT, END):
        for committed in (False, True):
            resume = partial(replay, mode="resume", expected_sequence=count)
            _interrupt_write(db, resume, cut, after_commit=committed)
            count = cut if committed else cut - 1
            tip, prefix = read_ledger(db)
            assert tip.manifest == head.manifest and tip.initial == head.initial
            assert prefix == all_rows[:count]
            if count < END:
                with pytest.raises(ValueError):
                    verified(db, plan, tape)
    assert replay(mode="resume", expected_sequence=END) == expected
    result, history = verified(db, plan, tape)
    assert result == expected and read_ledger(db) == (head, all_rows)
    assert history == [(json.loads(r.record), json.loads(r.state)) for r in all_rows]
    assert [(history[n-1][0]["at_ms"], history[n-1][0]["kind"]) for n in (CLOSE, NEXT, END)] == [
        (FIRST, "midnight_close"), (FIRST, "midnight_mark"), (LAST, "midnight_close"),
    ]
    assert all(s["account"] == history[6][1]["account"] and s["pending"] is None
               for _, s in history[6:])


def test_pause_before_opening_requires_a_real_external_count(db: Engine) -> None:
    plan = Plan()
    tape = record(plan)
    pause = Event()
    pause.set()
    paused = run(db, plan, tape, mode="new", shutdown=pause)
    assert paused["status"] == "paused" and paused["sequence"] == 0
    db.dispose()
    with pytest.raises(ValueError):
        verified(db, plan, tape)
    for wrong in (None, False, 0.0, -1, 1):
        with pytest.raises(ValueError):
            run(db, plan, tape, mode="resume", expected_sequence=wrong)
    assert run(db, plan, tape, mode="resume", expected_sequence=0)["sequence"] == END


def test_same_timestamp_does_not_identify_a_checkpoint_or_its_future(db: Engine) -> None:
    plan = Plan()
    tape = record(plan)
    _interrupt_write(db, partial(run, db, plan, tape, mode="new"), CLOSE, after_commit=True)
    before = read_ledger(db)
    other = Plan(path="reversal")
    # The final, unread record is damaged. All persisted marks still match.
    for selected, stream, count in (
        (plan, tape, NEXT), (plan, tape, CLOSE - 1), (plan, tape, None),
        (plan, tape[:-1] + (b"{}",), CLOSE), (other, record(other), CLOSE),
    ):
        with pytest.raises(ValueError):
            run(db, selected, stream, mode="resume", expected_sequence=count)
        assert read_ledger(db) == before
    result = run(db, plan, tape, mode="resume", expected_sequence=CLOSE)
    assert result["status"] == "complete" and result["sequence"] == END


def test_matching_tip_cannot_hide_a_replaced_close(db: Engine) -> None:
    plan = Plan()
    tape = record(plan)
    run(db, plan, tape, mode="new")
    _, rows = read_ledger(db)
    with db.begin() as conn:
        conn.execute(update(journal.entries).where(journal.entries.c.sequence == CLOSE)
                     .values(record=rows[NEXT-1].record))
    before = read_ledger(db)
    with pytest.raises(ValueError):
        verified(db, plan, tape)
    with pytest.raises(ValueError):
        run(db, plan, tape, mode="resume", expected_sequence=END)
    assert read_ledger(db) == before


@pytest.mark.parametrize("cut", [CLOSE - 1, CLOSE, NEXT, END])
def test_manual_stop_is_irreversible_even_after_last_close(db: Engine, cut: int) -> None:
    plan = Plan()
    tape = record(plan)
    replay = partial(run, db, plan, tape)
    _interrupt_write(db, partial(replay, mode="new"), cut, after_commit=True)
    before = read_ledger(db)
    seal = partial(journal.emergency_stop, db)
    _interrupt_write(db, seal, cut + 1, after_commit=False)
    assert read_ledger(db) == before
    _interrupt_write(db, seal, cut + 1, after_commit=True)
    assert seal() == cut + 1
    tip, rows = read_ledger(db)
    assert tip.stopped and tip.state == before[0].state and rows[:-1] == before[1]
    assert json.loads(rows[-1].record)["kind"] == "manual_stop"
    stopped, history = verified(db, plan, tape)
    assert stopped == replay(mode="verify") and stopped["status"] == "stopped"
    assert history == [(json.loads(r.record), json.loads(r.state)) for r in rows]
    with pytest.raises(journal.JournalStopped):
        replay(mode="resume", expected_sequence=cut + 1)
    assert read_ledger(db) == (tip, rows)


@pytest.mark.parametrize("reason", ["drawdown", "emergency"])
def test_lost_terminal_reply_keeps_the_seal_even_with_bad_suffix(db: Engine, reason: str) -> None:
    plan = Plan(path=reason)
    tape = record(plan)[:-1] + (b"{}",)
    replay = partial(run, db, plan, tape)
    _interrupt_write(db, partial(replay, mode="new"), NEXT, after_commit=True)
    before = read_ledger(db)
    result, rows = verified(db, plan, tape)
    assert result["status"] == "stopped" and len(rows) == NEXT
    assert rows[-1][1]["limits"]["stop_reason"] == reason
    assert journal.emergency_stop(db) == NEXT
    with pytest.raises(journal.JournalStopped):
        replay(mode="resume", expected_sequence=NEXT)
    assert read_ledger(db) == before


@pytest.mark.parametrize("missing", [5, 10])
def test_missing_close_cannot_be_repaired_on_restart(db: Engine, missing: int) -> None:
    plan = Plan()
    full = record(plan)
    tape = full[:missing] + full[missing+1:]
    result = run(db, plan, tape, mode="new")
    assert result["status"] == "complete"
    replayed, rows = verified(db, plan, tape)
    assert result == replayed and rows[-1][0]["kind"] == "midnight_refusal"
    limits = result["state"]["limits"]
    assert limits["boundary_missing"] and limits["equity"] is None
    with pytest.raises(ValueError):
        run(db, plan, full, mode="resume", expected_sequence=len(rows))
    assert verified(db, plan, tape) == (result, rows)


def test_redelivered_first_close_is_consumed_once(db: Engine) -> None:
    plan = Plan()
    full = record(plan)
    tape = full[:6] + full[5:]
    run(db, plan, tape, mode="new")
    result, rows = verified(db, plan, tape)
    assert result["sequence"] == END
    assert [e["at_ms"] for e, _ in rows if e.get("kind") == "midnight_close"] == [FIRST, LAST]


def test_daily_suspension_survives_a_missing_later_close(db: Engine) -> None:
    plan = Plan(path="suspension")
    tape = record(plan)[:-1]
    original = run(db, plan, tape, mode="new")
    db.dispose()
    result, rows = verified(db, plan, tape)
    assert result == original
    assert result["state"]["limits"]["suspended"]
    assert not any(e.get("kind") == "midnight_close" for e, _ in rows)
    assert run(db, plan, tape, mode="resume", expected_sequence=len(rows)) == original
