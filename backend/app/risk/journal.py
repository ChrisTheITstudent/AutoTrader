"""Isolated offline risk ledger. Replay verifies consistency, not authenticity."""

import json
from collections.abc import Iterator
from threading import Event
from typing import Any, Literal

from sqlalchemy import (
    CheckConstraint,
    Column,
    Connection,
    Engine,
    Integer,
    MetaData,
    Row,
    Table,
    Text,
    insert,
    inspect,
    select,
    update,
)

Record = tuple[str, str, bool]
Mode = Literal["new", "resume", "verify"]
_MANUAL = '{"kind":"manual_stop","reason":"operator_emergency_stop"}'
schema = MetaData()
checkpoint = Table(
    "risk_checkpoint",
    schema,
    Column("id", Integer, primary_key=True, autoincrement=False),
    Column("manifest", Text, nullable=False),
    Column("initial", Text, nullable=False),
    Column("sequence", Integer, nullable=False),
    Column("state", Text, nullable=False),
    Column("stopped", Integer, nullable=False),
    CheckConstraint("id = 1 AND sequence >= 0 AND stopped IN (0, 1)"),
)
entries = Table(
    "risk_entries",
    schema,
    Column("sequence", Integer, primary_key=True, autoincrement=False),
    Column("record", Text, nullable=False),
    Column("state", Text, nullable=False),
    Column("stopped", Integer, nullable=False),
    CheckConstraint("sequence > 0 AND stopped IN (0, 1)"),
)


class JournalStopped(ValueError):
    """A sealed ledger permits verification only."""


def _object(raw: str) -> dict[str, Any]:
    if type(raw) is not str:
        raise ValueError("expected canonical risk object")
    try:
        obj = json.loads(raw)
        if isinstance(obj, dict) and raw == json.dumps(
            obj, allow_nan=False, sort_keys=True, separators=(",", ":")
        ):
            return obj
    except (ValueError, RecursionError):
        pass
    raise ValueError("expected canonical risk object")


def _next(records: Iterator[Record]) -> Record | None:
    try:
        item = next(records)
    except StopIteration:
        return None
    if type(item) is not tuple or len(item) != 3 or type(item[2]) is not bool:
        raise ValueError("invalid risk record")
    if item[0] == _MANUAL:
        raise ValueError("reserved risk record")
    _object(item[0])
    _object(item[1])
    return item


def _tables(db: Connection) -> set[str]:
    mapping = db.get_execution_options().get("schema_translate_map") or {}
    return set(inspect(db).get_table_names(schema=mapping.get(None)))


def _saved(db: Connection) -> Row[Any]:
    saved = db.execute(select(checkpoint)).one_or_none()
    if saved is None or saved.id != 1:
        raise ValueError("missing risk checkpoint")
    return saved


def _prefix(
    db: Connection, saved: Row[Any], records: Iterator[Record] | None
) -> tuple[int, str, bool]:
    count, state, stopped = 0, saved.initial, False
    for row in db.execute(select(entries).order_by(entries.c.sequence)):
        if stopped or row.sequence != count + 1 or count >= saved.sequence:
            raise ValueError("risk journal sequence mismatch")
        if row.record == _MANUAL:
            # The operator's stop is outside the deterministic simulation stream.
            if row.state != state or row.stopped != 1:
                raise ValueError("invalid manual stop")
        elif records is not None:
            expected = _next(records)
            if expected is None or (row.record, row.state, row.stopped) != (
                expected[0], expected[1], int(expected[2])
            ):
                raise ValueError("risk journal replay mismatch")
        else:
            # A manual stop can check structure without running the simulation.
            _object(row.record)
            _object(row.state)
        count, state, stopped = count + 1, row.state, bool(row.stopped)
    if (count, state, int(stopped)) != (saved.sequence, saved.state, saved.stopped):
        raise ValueError("risk checkpoint mismatch")
    return count, state, stopped


def _append(
    db: Connection, manifest: str, initial: str, count: int, state: str, item: Record
) -> None:
    record, after, terminal = item
    changed = db.execute(
        update(checkpoint)
        .where(
            checkpoint.c.id == 1,
            checkpoint.c.manifest == manifest,
            checkpoint.c.initial == initial,
            checkpoint.c.sequence == count,
            checkpoint.c.state == state,
            checkpoint.c.stopped == 0,
        )
        .values(sequence=count + 1, state=after, stopped=int(terminal))
    )
    if changed.rowcount != 1:
        raise ValueError("concurrent risk ledger change")
    db.execute(insert(entries).values(
        sequence=count + 1, record=record, state=after, stopped=int(terminal)
    ))


def emergency_stop(engine: Engine) -> int:
    """Serialize against the writer. Return the sealed sequence only after commit."""
    with engine.begin() as db:
        if _tables(db) != set(schema.tables):
            raise ValueError("expected isolated risk ledger")
        db.execute(
            update(checkpoint).where(checkpoint.c.id == 1).values(sequence=checkpoint.c.sequence)
        )
        saved = _saved(db)
        _object(saved.manifest)
        _object(saved.initial)
        count, state, stopped = _prefix(db, saved, None)
        if not stopped:
            _append(db, saved.manifest, saved.initial, count, state, (_MANUAL, state, True))
            count += 1
    return count


def run(
    engine: Engine,
    manifest: str,
    initial: str,
    records: Iterator[Record],
    *,
    mode: Mode,
    shutdown: Event | None = None,
    expected_sequence: int | None = None,
) -> dict[str, Any]:
    """Consume canonical decisions in order. Each commit includes the complete next state."""
    if mode not in ("new", "resume", "verify") or not isinstance(records, Iterator):
        raise ValueError("invalid risk replay mode or source")
    if expected_sequence is not None and (
        mode != "resume" or type(expected_sequence) is not int or expected_sequence < 0
    ):
        raise ValueError("invalid external checkpoint")
    _object(manifest)
    _object(initial)
    with engine.begin() as db:
        tables = _tables(db)
        if mode == "new":
            if tables:
                raise ValueError("new risk ledger requires an empty database or schema")
            # SQLite's legacy driver does not begin a transaction for DDL.
            # Create both tables and the initial checkpoint as one commit.
            if db.dialect.name == "sqlite" and not getattr(
                db.connection.driver_connection, "in_transaction", False
            ):
                db.exec_driver_sql("BEGIN")
            schema.create_all(db, checkfirst=False)
            db.execute(insert(checkpoint).values(
                id=1, manifest=manifest, initial=initial, sequence=0, state=initial, stopped=0
            ))
            count, state, stopped = 0, initial, False
        else:
            if tables != set(schema.tables):
                raise ValueError("expected isolated risk ledger")
            saved = _saved(db)
            if saved.manifest != manifest or saved.initial != initial:
                raise ValueError("risk ledger input mismatch")
            count, state, stopped = _prefix(db, saved, records)
            if expected_sequence is not None and count != expected_sequence:
                raise ValueError("external checkpoint mismatch")
    if stopped and mode != "verify":
        raise JournalStopped("risk ledger sealed")

    status = "complete"
    while not stopped:
        if mode != "verify" and shutdown is not None and shutdown.is_set():
            status = "paused"
            break
        item = _next(records)
        if item is None:
            if not count:
                raise ValueError("empty risk replay")
            break
        if mode == "verify":
            raise ValueError("incomplete risk ledger")
        with engine.begin() as db:
            _append(db, manifest, initial, count, state, item)
        count, state, stopped = count + 1, item[1], item[2]
    with engine.connect() as db:
        tip = _saved(db)
        if (tip.manifest, tip.initial, tip.sequence, tip.state, tip.stopped) != (
            manifest, initial, count, state, int(stopped)
        ):
            raise ValueError("concurrent risk ledger change")
    return dict(status="stopped" if stopped else status, sequence=count, state=_object(state))
