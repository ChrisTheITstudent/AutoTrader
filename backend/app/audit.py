"""Bounded local audit chain. Keep a trusted checkpoint outside a restore source.

A running engine also remembers its verified prefix. An unkeyed hash cannot
authenticate a database replaced together with all independent checkpoints.
"""

import hashlib
import json
import re
from collections import deque
from dataclasses import dataclass, field
from datetime import UTC, datetime
from threading import Lock
from typing import Any
from weakref import WeakKeyDictionary

from sqlalchemy import LargeBinary, Text, cast, func, select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db import AuditEvent, AuditHead, AuditSeal

MAX_EVENTS = 4096
MAX_DETAILS = 4096
_EMPTY = "0" * 64


class AuditIntegrityError(SQLAlchemyError):
    def __init__(self) -> None:
        super().__init__("audit_events unavailable or inconsistent")


@dataclass(frozen=True)
class Checkpoint:
    identity: str
    count: int
    digest: str


@dataclass
class _Witness:
    lock: Lock = field(default_factory=Lock)
    prefix: Checkpoint | None = None


_witnesses: WeakKeyDictionary[Engine, _Witness] = WeakKeyDictionary()
_registry = Lock()


def _canonical(value: Any) -> str:
    return json.dumps(value, allow_nan=False, separators=(",", ":"), sort_keys=True)


def _object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        if key in result or re.search(
            "password|passwd|secret|token|authorization|cookie|apikey|credential",
            re.sub("[^a-z]", "", key.lower()),
        ):
            raise AuditIntegrityError()
        result[key] = value
    return result


def _details(raw: str) -> dict[str, Any]:
    if not isinstance(raw, str) or len(raw) > 2 * MAX_DETAILS:
        raise AuditIntegrityError()
    data = json.loads(raw, object_pairs_hook=_object)
    if not isinstance(data, dict) or len(_canonical(data)) > MAX_DETAILS:
        raise AuditIntegrityError()
    return data


def _advance(point: Checkpoint, row: dict[str, Any]) -> Checkpoint:
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", row["event_type"]):
        raise AuditIntegrityError()
    frame = ["audit.v1", point.identity, point.count + 1, point.digest, row]
    digest = hashlib.sha256(_canonical(frame).encode("ascii")).hexdigest()
    return Checkpoint(point.identity, point.count + 1, digest)


def _event(
    number: int, timestamp: datetime, kind: str, details: dict[str, Any]
) -> dict[str, Any]:
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=UTC)  # SQLite stores naive UTC
    return {
        "id": number, "occurred_at": timestamp.astimezone(UTC).isoformat(),
        "event_type": kind, "details": details,
    }


def _verify(
    session: Session, head: AuditHead, prefix: Checkpoint | None, limit: int,
) -> tuple[Checkpoint, int, deque[dict[str, Any]]]:
    if (
        head.id != 1 or not re.fullmatch("[a-f0-9]{32}", head.identity)
        or type(head.count) is not int or not 0 <= head.count <= MAX_EVENTS
        or (prefix and (prefix.identity != head.identity or prefix.count > head.count))
    ):
        raise AuditIntegrityError()
    point = Checkpoint(head.identity, 0, _EMPTY)
    recent_rows: deque[dict[str, Any]] = deque(maxlen=limit)
    last = 0
    # Read at most one excess row on either side. Reject orphan seals and unsealed
    # events, including pre-M11 journals. Check the entire prefix before disclosing a tail.
    # SQLite's text substr stops at NUL. Bound bytes first so an invalid suffix
    # cannot disappear before decoding. PostgreSQL JSON is validated on storage.
    payload = (
        cast(AuditEvent.details, LargeBinary)
        if session.get_bind().dialect.name == "sqlite" else cast(AuditEvent.details, Text)
    )
    events = select(
        AuditEvent.id, AuditEvent.occurred_at, AuditEvent.event_type,
        func.substr(payload, 1, 2 * MAX_DETAILS + 1),
    ).order_by(AuditEvent.id).limit(head.count + 1).execution_options(yield_per=64)
    seals = select(AuditSeal.event_id, AuditSeal.digest).order_by(
        AuditSeal.event_id
    ).limit(head.count + 1)
    for event, seal in zip(session.execute(events), session.execute(seals), strict=True):
        number, timestamp, kind, raw = event
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8")
        if (
            type(number) is not int or number <= last or number != seal.event_id
            or not isinstance(timestamp, datetime) or not isinstance(kind, str)
            or not isinstance(raw, str)
        ):
            raise AuditIntegrityError()
        row = _event(number, timestamp, kind, _details(raw))
        point = _advance(point, row)
        if point.digest != seal.digest or (
            prefix and point.count == prefix.count and point != prefix
        ):
            raise AuditIntegrityError()
        recent_rows.appendleft(row)
        last = number
    if point != Checkpoint(head.identity, head.count, head.digest):
        raise AuditIntegrityError()
    return point, last, recent_rows


def _transaction(
    engine: Engine, *, expected: Checkpoint | None = None, limit: int = 0,
    new: tuple[str, dict[str, Any]] | None = None,
) -> tuple[Checkpoint, list[dict[str, Any]]]:
    with _registry:
        witness = _witnesses.setdefault(engine, _Witness())
    # SQLite StaticPool shares a connection. Publish the witness only after commit.
    with witness.lock:
        try:
            with Session(engine) as session, session.begin():
                if engine.dialect.name == "sqlite":
                    session.connection().exec_driver_sql("BEGIN IMMEDIATE" if new else "BEGIN")
                query = select(AuditHead).limit(2).with_for_update(read=new is None)
                head = session.scalars(query).one()
                point, last, rows = _verify(session, head, witness.prefix, limit)
                if expected is not None and (
                    type(expected) is not Checkpoint or type(expected.count) is not int
                    or point != expected
                ):
                    raise AuditIntegrityError()
                if new:
                    if point.count >= MAX_EVENTS:
                        raise AuditIntegrityError()
                    kind, details = new
                    event = AuditEvent(
                        event_type=kind, occurred_at=datetime.now(UTC), details=details,
                    )
                    session.add(event)
                    session.flush()
                    if event.id <= last:
                        raise AuditIntegrityError()
                    point = _advance(point, _event(event.id, event.occurred_at, kind, details))
                    session.add(AuditSeal(event_id=event.id, digest=point.digest))
                    head.count, head.digest = point.count, point.digest
        except (SQLAlchemyError, TypeError, ValueError, OverflowError, RecursionError):
            raise AuditIntegrityError() from None
        witness.prefix = point
        return point, list(rows)


def checkpoint(engine: Engine, expected: Checkpoint | None = None) -> Checkpoint:
    """Verify the entire journal and, if provided, require an exact restore point."""
    return _transaction(engine, expected=expected)[0]


def append(engine: Engine, event_type: str, details: dict[str, Any]) -> None:
    try:
        payload = _details(_canonical(details))
    except (TypeError, ValueError, OverflowError, RecursionError):
        raise AuditIntegrityError() from None
    _transaction(engine, new=(event_type, payload))


def recent(engine: Engine, limit: int) -> list[dict[str, Any]]:
    if type(limit) is not int or not 0 <= limit <= MAX_EVENTS:
        raise AuditIntegrityError()
    return _transaction(engine, limit=limit)[1]
