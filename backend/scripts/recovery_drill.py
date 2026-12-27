"""Rehearse backup and restore only on private, disposable, synthetic SQLite files."""

import hashlib
import json
import sqlite3
import stat
import sys
from contextlib import ExitStack, closing
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event

from sqlalchemy import URL, Engine, create_engine

from app.audit import Checkpoint, checkpoint
from app.db import Base, recent_events, record_startup
from app.paper import ledger
from app.risk import engine, journal
from scripts.risk_demo import BTC, ETH, START, example, rules

_DATABASES = ("paper.db", "risk.db", "audit.db")
_ARCHIVES = ("btc.archive", "eth.archive")
_FILES = _DATABASES + _ARCHIVES
_STOP_MS = START + 1200
_TICK = Decimal("0.00001")
_MAX_BYTES = 4 * 1024 * 1024


@dataclass(frozen=True)
class _Receipt:
    # Held in memory outside the backup. This is not a signed production backup.
    files: tuple[bytes, ...]
    contents: tuple[bytes, ...]
    audit: Checkpoint


def _require(condition: bool) -> None:
    if not condition:
        raise ValueError("synthetic recovery verification failed")


def _contents(db: sqlite3.Connection) -> bytes:
    _require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)])
    # Compare schema and every committed row, including both checkpoints and seals.
    return hashlib.sha256(json.dumps(list(db.iterdump())).encode()).digest()


def _write(path: Path, data: bytes) -> None:
    with path.open("xb") as stream:
        _require(stream.write(data) == len(data))


def _read(folder: Path) -> tuple[bytes, ...]:
    _require(not folder.is_symlink() and not folder.is_junction())
    _require({p.name for p in folder.iterdir()} == set(_FILES))
    files = []
    for name in _FILES:
        path = folder / name
        info = path.lstat()
        _require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
        with path.open("rb") as stream:
            data = stream.read(_MAX_BYTES + 1)
        _require(0 < len(data) == info.st_size <= _MAX_BYTES)
        files.append(data)
    return tuple(files)


def _digests(files: tuple[bytes, ...]) -> tuple[bytes, ...]:
    return tuple(hashlib.sha256(data).digest() for data in files)


def _progress(status: int, remaining: int, total: int) -> None:
    # SQLite normally retries BUSY or LOCKED indefinitely. Contention in a
    # private drill is unexpected, so refuse that backup rather than retry.
    if status not in (sqlite3.SQLITE_OK, sqlite3.SQLITE_DONE):
        raise ValueError("synthetic backup interrupted")


def _populate(databases: list[Engine], backup: Path) -> Checkpoint:
    paper, risk, audit = databases
    segments, observations, orders = example()
    instruments = {s: rules(s) for s in (BTC, ETH)}
    for name, raw in zip(_ARCHIVES, segments, strict=True):
        _write(backup / name, raw)
    # In M3 pause after one buy, then seal before the second decision.
    pause = Event()
    ledger.run(
        paper, segments, orders[1:], mode="new", rules=instruments, shutdown=pause,
        before_post=lambda n: pause.set() if n == 2 else None,
    )
    _require(ledger.emergency_stop(paper) == 1)
    # In M4 the emergency stop aborts a reserved exit and leaves the position open.
    engine.run(
        risk, segments, observations, orders, mode="new", rules=instruments,
        fx_tick=_TICK, stop_ms=_STOP_MS,
    )
    Base.metadata.create_all(audit)
    record_startup(audit)
    record_startup(audit)
    return checkpoint(audit)


def _snapshot(source: Path, backup: Path) -> _Receipt:
    source.mkdir(mode=0o700)
    backup.mkdir(mode=0o700)
    with ExitStack() as stack:
        databases = []
        connections = []
        for name in _DATABASES:
            path = source / name
            _write(path, b"")
            db = stack.enter_context(closing(sqlite3.connect(path)))
            _require(db.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",))
            connections.append(db)
            store = create_engine(URL.create("sqlite", database=str(path)), hide_parameters=True)
            stack.callback(store.dispose)
            databases.append(store)
        anchor = _populate(databases, backup)
        # Writers are quiescent. Keep the source databases open so committed WAL
        # frames are part of the exercise. Copying just the main file can lose them.
        contents = tuple(_contents(db) for db in connections)
        for name, db in zip(_DATABASES, connections, strict=True):
            _require((source / (name + "-wal")).stat().st_size > 32)
            destination = backup / name
            _write(destination, b"")
            with closing(sqlite3.connect(destination, timeout=0)) as target:
                db.backup(target, progress=_progress)
    return _Receipt(_digests(_read(backup)), contents, anchor)


def _replay(
    databases: list[Engine], segments: list[bytes], anchor: Checkpoint
) -> dict[str, object]:
    paper, risk, audit = databases
    reference, observations, orders = example()
    _require(segments == reference and checkpoint(audit, anchor) == anchor)
    events = recent_events(audit, 3)
    _require([event["event_type"] for event in events] == ["system.started"] * 2)
    instruments = {s: rules(s) for s in (BTC, ETH)}
    p = ledger.run(paper, segments, orders[1:], mode="verify", rules=instruments)
    r = engine.run(
        risk, segments, observations, orders, mode="verify", rules=instruments,
        fx_tick=_TICK, stop_ms=_STOP_MS,
    )
    _require(p["status"] == "emergency_stopped" and p["decisions"] == p["aborted"] == 1)
    _require(r["status"] == "stopped" and r["sequence"] == 5)
    _require(r["state"]["limits"]["stop_reason"] == "emergency" and not r["state"]["pending"])
    balance = p["balance"]
    _require(balance == r["state"]["account"] and balance["cash_aud"] == "40.98199100")
    _require(balance["positions"][BTC]["quantity"] == "0.06")
    try:
        ledger.run(paper, segments, orders[1:], mode="resume", rules=instruments)
    except ledger.ReplayStopped:
        pass
    else:
        raise ValueError("paper stop missing")
    try:
        engine.run(
            risk, segments, observations, orders, mode="resume", rules=instruments,
            fx_tick=_TICK, stop_ms=_STOP_MS,
        )
    except journal.JournalStopped:
        pass
    else:
        raise ValueError("risk stop missing")
    return dict(
        scope="m11_synthetic_recovery", status="verified", initial_aud="50.00",
        databases=len(_DATABASES), archives=len(segments), audit_events=len(events),
        paper_decisions=p["decisions"], risk_events=r["sequence"], resume_refusals=2,
        cash_aud=balance["cash_aud"], btc_quantity=balance["positions"][BTC]["quantity"],
    )


def _verify(folder: Path, receipt: _Receipt) -> dict[str, object]:
    files = _read(folder)
    _require(_digests(files) == receipt.files)
    with ExitStack() as stack:
        databases = []
        for name, expected in zip(_DATABASES, receipt.contents, strict=True):
            uri = (folder / name).as_uri() + "?mode=ro&immutable=1"
            db = stack.enter_context(closing(sqlite3.connect(uri, uri=True)))
            _require(_contents(db) == expected)
            store = create_engine("sqlite://", creator=lambda db=db: db, hide_parameters=True)
            stack.callback(store.dispose)
            databases.append(store)
        return _replay(databases, list(files[len(_DATABASES):]), receipt.audit)


def _restore(backup: Path, target: Path, receipt: _Receipt) -> dict[str, object]:
    # Check every byte before opening any recovered database. Never reuse a
    # previous destination, including a partially restored directory.
    files = _read(backup)
    _require(_digests(files) == receipt.files)
    target.mkdir(mode=0o700)
    for name, data in zip(_FILES, files, strict=True):
        _write(target / name, data)
    return _verify(target, receipt)


def run() -> dict[str, object]:
    with TemporaryDirectory() as directory:
        root = Path(directory)
        backup, restored = root / "backup", root / "restored"
        receipt = _snapshot(root / "source", backup)
        report = _restore(backup, restored, receipt)
        _require(_verify(restored, receipt) == report)
        return report


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("This synthetic drill accepts no arguments")
    try:
        print(json.dumps(run(), sort_keys=True))
    except Exception:
        raise SystemExit("Synthetic recovery failed. No restore was accepted.") from None
