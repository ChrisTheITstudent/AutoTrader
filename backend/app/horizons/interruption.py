"""Review two isolated, stationary copies of a first interrupted paper session.

The caller must exclude writers for the whole review and supply the independently
verified revision. No live folder discovery, write lease, repair or launch path.
"""

import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from app.forward.store import _file_digest, require
from app.horizons.reader import Follower, _connect
from scripts.windows_forward import _pin, _plain

_DATABASES = ("market.db", "depth.db", "ledger.db")
_FILES = (*_DATABASES, "ANCHOR", "RUN.lock")
_Stamp = tuple[int, int, int, int]


@dataclass(frozen=True)
class Review:
    samples: int
    eligible: int
    missed: int
    baseline_min_updates: int
    stress_min_updates: int
    restart_authorised: Literal[False] = field(default=False, init=False)


def _stamp(path: Path, directory: bool = False) -> _Stamp:
    s = _plain(path, directory=directory)
    require(directory or s.st_size > 0)
    return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns


@dataclass(frozen=True)
class _Copy:
    root: _Stamp
    files: dict[str, _Stamp]
    digests: dict[str, str]


def _inspect(root: Path, revision: str) -> _Copy:
    require(root.is_absolute() and len(root.drive) <= 2 and ".." not in root.parts)
    for directory in reversed(root.parents):
        _plain(directory, directory=True)
    initial = _stamp(root, True)
    require({p.name for p in root.iterdir()} == set(_FILES))
    files = {name: _stamp(root/name) for name in _FILES}
    pin = _pin(revision)
    require(files["RUN.lock"][2] == len(pin) and (root/"RUN.lock").read_bytes() == pin)
    require(files["ANCHOR"][2] == 64)
    # Reject WAL before opening SQLite, even if both copies have the same header.
    for name in _DATABASES:
        with (root/name).open("rb") as f:
            header = f.read(20)
        require(header[:16] == b"SQLite format 3\0" and header[18:20] == b"\x01\x01")
    digests = {name: _file_digest(root/name) for name in _FILES}
    require(all(_stamp(root/name) == files[name] for name in _FILES))
    require(_stamp(root, True) == initial)
    return _Copy(initial, files, digests)


def _provider(path: Path, *, depth: bool) -> None:
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True, timeout=0)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA temp_store=MEMORY")
        require(db.execute("PRAGMA journal_mode").fetchone() == ("delete",))
        require(db.execute("PRAGMA integrity_check(1)").fetchall() == [("ok",)])
        # Both stores have the same schema. Check which tables actually hold data.
        tables = db.execute(
            "SELECT name FROM sqlite_schema WHERE type='table' AND sql LIKE 'CREATE TABLE %'"
        )
        names = {name for name, in tables}
        require({"market_aggregate_trades", "market_depth_samples"} <= names)
        roles = db.execute(
            "SELECT EXISTS(SELECT 1 FROM market_aggregate_trades), "
            "EXISTS(SELECT 1 FROM market_depth_samples)"
        ).fetchone()
        require(roles == (int(not depth), int(depth)))


def _replay(root: Path, revision: str, now: int) -> tuple[Review, Follower]:
    _provider(root/"market.db", depth=False)
    _provider(root/"depth.db", depth=True)
    with closing(_connect(root/"ledger.db")) as db:
        require(db.execute("PRAGMA integrity_check(1)").fetchall() == [("ok",)])
        # A polling reader selects seq > 0. Reject any hidden prefix as well.
        total, low, high, slots = db.execute(
            "SELECT count(*), min(seq), max(seq), count(slot) FROM events"
        ).fetchone()
        require(total >= 3 and low == 1 and high == total and slots == total-2)

    watch = Follower(root, lambda *_: None, revision)
    while not watch.poll(now):
        require(watch.seq < watch.tail == total)
    run = watch.run
    # Exactly one start, one open, then only ticks. Never accept a clean pause here.
    require(watch.active and watch.seq == watch.tail == total == run.count+2)
    require([p.name for p in run.profiles] == ["Baseline", "Stress"])
    baseline, stress = (min(m["updates"] for m in p.signals.study.summary())
                        for p in run.profiles)
    return Review(run.count, run.eligible, run.last+1-run.count, baseline, stress), watch


def review(source: Path, checkpoint: Path, revision: str, now: int) -> Review:
    """Return counts only. Matching copies do not establish independent provenance."""
    return verified_pair(source, checkpoint, revision, now)[0]


def verified_pair(
    source: Path, checkpoint: Path, revision: str, now: int,
) -> tuple[Review, Follower, dict[str, str]]:
    """Only for separately protected, stationary inputs. Never grant restart permission."""
    require(re.fullmatch("[0-9a-f]{40}", revision) is not None)
    require(type(now) is int and now > 0)
    original = _inspect(source, revision)
    saved = _inspect(checkpoint, revision)
    require(original.root[:2] != saved.root[:2] and original.digests == saved.digests)
    result, watch = _replay(checkpoint, revision, now)
    require(_inspect(source, revision) == original and _inspect(checkpoint, revision) == saved)
    return result, watch, original.digests
