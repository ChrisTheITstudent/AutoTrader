"""Commit, replay, corruption and operator-stop tests on disposable SQLite files."""

import json
from collections.abc import Iterator
from pathlib import Path
from threading import Event
from typing import Any, cast

import pytest
from sqlalchemy import Engine, delete, event, inspect, select, update

from app.db import make_engine
from app.paper import ledger
from app.risk.journal import (
    JournalStopped,
    Mode,
    Record,
    checkpoint,
    emergency_stop,
    entries,
    run,
)

MANIFEST = '{"policy":1,"replay":"sample"}'
INITIAL = '{"cash":"50","units":"0"}'
FIRST = ('{"decision":"buy"}', '{"cash":"40","units":"1"}', False)
SECOND = ('{"reason":"too_large"}', FIRST[1], False)
STOP = ('{"reason":"drawdown"}', '{"cash":"40","sealed":true,"units":"1"}', True)
PLAN = (FIRST, SECOND)


@pytest.fixture
def db(tmp_path: Path) -> Iterator[Engine]:
    engine = make_engine(f"sqlite:///{tmp_path / 'risk.db'}")
    try:
        yield engine
    finally:
        engine.dispose()


def process(
    db: Engine, mode: Mode, plan: tuple[Record, ...] = PLAN, shutdown: Event | None = None
) -> dict[str, Any]:
    return run(db, MANIFEST, INITIAL, iter(plan), mode=mode, shutdown=shutdown)


def test_failed_insert_rolls_back_checkpoint_and_resume_is_idempotent(db: Engine) -> None:
    def interrupt(*args: Any) -> None:
        if args[2].startswith("INSERT INTO risk_entries") and args[3][0] == 2:
            raise InterruptedError("after checkpoint update")

    event.listen(db, "before_cursor_execute", interrupt)
    with pytest.raises(InterruptedError):
        process(db, "new")
    event.remove(db, "before_cursor_execute", interrupt)
    db.dispose()
    with pytest.raises(ValueError, match="incomplete"):
        process(db, "verify")
    with db.connect() as conn:
        assert conn.scalar(select(checkpoint.c.sequence)) == 1
        assert list(conn.scalars(select(entries.c.sequence))) == [1]
    result = process(db, "resume")
    assert result == dict(status="complete", sequence=2, state=json.loads(SECOND[1]))
    assert process(db, "resume") == process(db, "verify") == result
    with pytest.raises(ValueError, match="empty database"):
        process(db, "new")


def test_pause_before_first_event_does_not_consume_input(db: Engine) -> None:
    halt = Event()
    halt.set()
    plan = iter(PLAN)
    result = run(db, MANIFEST, INITIAL, plan, mode="new", shutdown=halt)
    assert result == dict(status="paused", sequence=0, state=json.loads(INITIAL))
    assert next(plan) == FIRST
    with pytest.raises(ValueError, match="incomplete"):
        process(db, "verify", shutdown=halt)
    assert process(db, "resume")["sequence"] == 2


def test_terminal_state_survives_restart_and_never_fetches_another_event(db: Engine) -> None:
    def scenarios() -> Iterator[Record]:
        yield FIRST
        yield STOP
        raise AssertionError("read past stop")

    result = run(db, MANIFEST, INITIAL, scenarios(), mode="new")
    assert result == dict(status="stopped", sequence=2, state=json.loads(STOP[1]))
    db.dispose()
    assert emergency_stop(db) == 2
    assert run(db, MANIFEST, INITIAL, scenarios(), mode="verify") == result
    with pytest.raises(JournalStopped):
        run(db, MANIFEST, INITIAL, scenarios(), mode="resume")


def test_manual_stop_wins_against_uncommitted_work(db: Engine) -> None:
    def interrupted() -> Iterator[Record]:
        yield FIRST
        assert emergency_stop(db) == 2
        yield SECOND

    with pytest.raises(ValueError, match="concurrent"):
        run(db, MANIFEST, INITIAL, interrupted(), mode="new")
    db.dispose()
    assert emergency_stop(db) == 2
    plan = iter(PLAN)
    result = run(db, MANIFEST, INITIAL, plan, mode="verify")
    assert result == dict(status="stopped", sequence=2, state=json.loads(FIRST[1]))
    assert next(plan) == SECOND
    with pytest.raises(JournalStopped):
        process(db, "resume")
    with db.connect() as conn:
        marker = conn.execute(select(entries).where(entries.c.sequence == 2)).one()
        assert json.loads(marker.record)["reason"] == "operator_emergency_stop"
        assert marker.state == FIRST[1] and marker.stopped == 1


def test_stop_insert_failure_does_not_report_a_seal(db: Engine) -> None:
    process(db, "new")

    def interrupt(*args: Any) -> None:
        if args[2].startswith("INSERT INTO risk_entries"):
            raise InterruptedError("stop journal unavailable")

    event.listen(db, "before_cursor_execute", interrupt)
    with pytest.raises(InterruptedError):
        emergency_stop(db)
    event.remove(db, "before_cursor_execute", interrupt)
    assert process(db, "verify")["status"] == "complete"
    assert emergency_stop(db) == 3
    assert process(db, "verify")["status"] == "stopped"


def test_tampered_stop_flags_cannot_reopen_an_operator_seal(db: Engine) -> None:
    halt = Event()
    halt.set()
    process(db, "new", shutdown=halt)
    assert emergency_stop(db) == 1
    with db.begin() as conn:
        conn.execute(update(checkpoint).values(stopped=0))
        conn.execute(update(entries).values(stopped=0))
    with pytest.raises(ValueError, match="manual stop"):
        process(db, "resume")
    with pytest.raises(ValueError, match="manual stop"):
        emergency_stop(db)


@pytest.mark.parametrize("damage", ["sequence", "state", "stopped", "delete", "row", "record"])
def test_inconsistent_prefix_rejected_before_any_append(db: Engine, damage: str) -> None:
    process(db, "new")
    with db.begin() as conn:
        conn.execute(
            {
                "sequence": update(checkpoint).values(sequence=1),
                "state": update(checkpoint).values(state=INITIAL),
                "stopped": update(checkpoint).values(stopped=1),
                "delete": delete(entries).where(entries.c.sequence == 1),
                "row": update(entries).where(entries.c.sequence == 1).values(state=INITIAL),
                "record": update(entries).where(entries.c.sequence == 1).values(record=SECOND[0]),
            }[damage]
        )
    with pytest.raises(ValueError, match="mismatch"):
        process(db, "resume")
    with pytest.raises(ValueError, match="mismatch"):
        process(db, "verify")


def test_changed_inputs_and_truncated_replay_rejected(db: Engine) -> None:
    process(db, "new")
    for manifest, initial in (("{}", INITIAL), (MANIFEST, "{}")):
        with pytest.raises(ValueError, match="input mismatch"):
            run(db, manifest, initial, iter(PLAN), mode="resume")
    for plan in ((FIRST,), (SECOND, FIRST), (FIRST, (SECOND[0], SECOND[1], True))):
        with pytest.raises(ValueError, match="replay mismatch"):
            process(db, "verify", plan)


def test_concurrent_writer_cannot_double_post(db: Engine) -> None:
    def competing() -> Iterator[Record]:
        assert process(db, "resume")["sequence"] == 2
        yield from PLAN

    with pytest.raises(ValueError, match="concurrent"):
        run(db, MANIFEST, INITIAL, competing(), mode="new")
    assert process(db, "verify")["sequence"] == 2


@pytest.mark.parametrize("column,value", [
    ("manifest", "{}"), ("state", "{}"), ("stopped", 1), ("initial", "{}"),
])
def test_inflight_checkpoint_change_refuses_write(db: Engine, column: str, value: Any) -> None:
    def changed() -> Iterator[Record]:
        with db.begin() as conn:
            conn.execute(update(checkpoint).values(**{column: value}))
        yield FIRST

    with pytest.raises(ValueError, match="concurrent"):
        run(db, MANIFEST, INITIAL, changed(), mode="new")
    with db.connect() as conn:
        assert conn.scalar(select(entries.c.record)) is None


def test_legacy_paper_schema_is_never_reused(db: Engine) -> None:
    ledger.schema.create_all(db)
    for mode in ("new", "verify", "resume"):
        with pytest.raises(ValueError):
            process(db, mode)
    with pytest.raises(ValueError):
        emergency_stop(db)
    assert set(inspect(db).get_table_names()) == set(ledger.schema.tables)


@pytest.mark.parametrize("invalid", [
    None, [], ("{}", "{}", 1), ("[]", "{}", True), ("{}", "null", False),
    ('{"a":1,"a":2}', "{}", False), ("{}", '{"a":NaN}', False),
    ('{"b":1,"a":2}', "{}", False), ('private', "{}", False),
    ('{"kind":"manual_stop","reason":"operator_emergency_stop"}', INITIAL, True),
])
def test_strict_records_without_payload_leaks(db: Engine, invalid: Any) -> None:
    with pytest.raises(ValueError) as exc:
        process(db, "new", (cast(Record, invalid),))
    assert "private" not in str(exc.value)
    with db.connect() as conn:
        assert conn.scalar(select(checkpoint.c.sequence)) == 0


@pytest.mark.parametrize("stage", ["first_table", "initial_checkpoint"])
def test_interrupted_setup_leaves_no_partial_ledger(db: Engine, stage: str) -> None:
    def fail(conn: Any, cursor: Any, text: str, params: Any, ctx: Any, many: bool) -> None:
        if (ctx.isddl and stage == "first_table") or (
            ctx.isinsert and stage == "initial_checkpoint"
        ):
            raise InterruptedError(stage)

    event.listen(db, "after_cursor_execute", fail)
    try:
        with pytest.raises(InterruptedError, match=stage):
            process(db, "new")
    finally:
        event.remove(db, "after_cursor_execute", fail)
        db.dispose()
    assert inspect(db).get_table_names() == []
    with pytest.raises(ValueError, match="isolated"):
        process(db, "resume")
    assert process(db, "new") == process(db, "verify")


def test_setup_uses_existing_sqlite_transaction(db: Engine) -> None:
    @event.listens_for(db, "begin")
    def begin(conn: Any) -> None:
        conn.exec_driver_sql("BEGIN")

    assert process(db, "new") == process(db, "verify")


@pytest.mark.parametrize("both_tables", [False, True])
def test_preexisting_incomplete_ledger_is_never_reset(db: Engine, both_tables: bool) -> None:
    checkpoint.create(db)
    if both_tables:
        entries.create(db)
    original = inspect(db).get_table_names()
    for mode in ("new", "resume", "verify"):
        with pytest.raises(ValueError):
            process(db, cast(Mode, mode))
    assert inspect(db).get_table_names() == original
    with db.connect() as conn:
        assert conn.execute(select(checkpoint)).first() is None
