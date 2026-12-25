"""Restart only from the original verified evidence and committed journal prefix."""

import json

import pytest
from paper_sql_probe import _interrupt_write
from provider_rig import BTC, Rig
from publication_probe import OPTIONS, pinned, record, refused
from saved_risk_probe import ORDERS, TIMES, read_ledger
from sqlalchemy import update

from app.db import make_engine
from app.market_data.aud_reference import FX_SOURCE
from app.paper.history import encode
from app.risk import journal
from app.risk.engine import run
from app.risk.publications import PublicationRecorder
from app.risk.recording import Feeds, Recorder


@pytest.fixture
def db(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'ledger.db'}")
    try:
        yield engine
    finally:
        engine.dispose()


def reject_reopen(db, inputs, reason="risk ledger input mismatch"):
    before = read_ledger(db)
    for mode in ("resume", "verify"):
        assert refused(db, *inputs, mode) == reason
        assert read_ledger(db) == before


@pytest.mark.parametrize("damage", ["reference", "reservation"])
def test_rebuild_committed_rows_even_when_the_checkpoint_agrees(db, damage):
    raw, _, segments = record()
    inputs = segments, pinned(raw, segments, ORDERS), ORDERS
    _interrupt_write(db, lambda: run(db, *inputs, mode="new", **OPTIONS), 5, after_commit=False)
    tip, rows = read_ledger(db)
    assert tip.sequence == 4
    with db.begin() as conn:
        if damage == "reference":
            # Substitute the expired original receipt without changing a balance.
            event = json.loads(rows[1].record)
            assert event["observation"]["trade_ref"] == 2
            event["observation"]["trade_ref"] = 1
            conn.execute(update(journal.entries).where(journal.entries.c.sequence == 2)
                         .values(record=encode(event)))
        else:
            state = json.loads(tip.state)
            assert state["pending"]["debit"] == "9.01800900"
            state["pending"]["debit"] = "9.01800899"
            conn.execute(update(journal.entries).where(journal.entries.c.sequence == tip.sequence)
                         .values(state=encode(state)))
            conn.execute(update(journal.checkpoint).values(state=encode(state)))
    reject_reopen(db, inputs, "risk journal replay mismatch")


def test_entire_recording_remains_bound_after_terminal_drawdown(db):
    raw, _, segments = record()
    original = segments, pinned(raw, segments, ORDERS), ORDERS
    result = run(db, *original, mode="new", **OPTIONS)
    log = json.loads(raw)
    last = log["events"][-1]
    assert result["status"] == "stopped" and result["sequence"] == len(TIMES) - 1
    assert last["kind"] == "sample" and last["at_ms"] == TIMES[-1]

    def changed():
        return segments, pinned(encode(log).encode("ascii"), segments, ORDERS), ORDERS

    # A different but valid final sample would produce the same terminal balance.
    assert last["frame"]["orders_known"] is True
    last["frame"]["orders_known"] = False
    assert run_in_isolation(changed()) == result
    reject_reopen(db, changed())
    last["quote_ref"] = None
    reject_reopen(db, changed(), "invalid offline publication evidence")
    assert run(db, *original, mode="verify", **OPTIONS) == result


def run_in_isolation(inputs):
    engine = make_engine("sqlite://")
    try:
        return run(engine, *inputs, mode="new", **OPTIONS)
    finally:
        engine.dispose()


def parallel_recordings():
    """Record identical valid v1 and v2 decisions before and after a possible fill."""
    rig = Rig()
    try:
        feeds = Feeds(rig.candles, rig.reference, rig.aud, rig.depth)
        first, second = Recorder(feeds), PublicationRecorder(feeds)
        for t in TIMES[:2]:
            rig.tick(t)
            second.trade(t, rig.aud.rate, "rest")
            second.publish(t, second.arrival(FX_SOURCE, rig.aud.quotes.quote))
            for recorder in (first, second):
                recorder.sample(t, orders_known=True)
            segments = rig.segments()
            yield segments, first.export(), pinned(second.export(), segments, ORDERS[:1])
    finally:
        rig.close()


@pytest.mark.parametrize("legacy", [True, False])
def test_versions_cannot_resume_each_other_even_with_the_same_fill(db, legacy):
    _, (segments, v1, v2) = parallel_recordings()
    original, substitute = (v1, v2) if legacy else (v2, v1)
    inputs = segments, original, ORDERS[:1]
    other = segments, substitute, ORDERS[:1]
    _interrupt_write(db, lambda: run(db, *inputs, mode="new", **OPTIONS), 2, after_commit=False)
    reject_reopen(db, other)
    result = run(db, *inputs, mode="resume", **OPTIONS)
    assert result["state"]["account"]["positions"][BTC]["quantity"] == "0.06"
    assert result == run_in_isolation(other)


def test_reservation_at_end_stays_unresolved_even_if_a_later_fill_would_pass(db):
    (original, _, first), (extended, _, second) = parallel_recordings()
    inputs = original, first, ORDERS[:1]
    result = run(db, *inputs, mode="new", **OPTIONS)
    assert result["status"] == "unresolved" and result["sequence"] == 1
    assert result["state"]["account"]["cash_aud"] == "50.00"
    assert result["state"]["pending"]["debit"] == "9.01800900"
    before = read_ledger(db)
    longer = extended, second, ORDERS[:1]
    assert run_in_isolation(longer)["state"]["account"]["positions"][BTC]["quantity"] == "0.06"
    reject_reopen(db, longer)
    for mode in ("resume", "verify", "resume"):
        assert run(db, *inputs, mode=mode, **OPTIONS) == result
        assert read_ledger(db) == before
