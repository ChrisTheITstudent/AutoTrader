"""Deterministic checkpoints for the M13 synthetic tracker. No trading engine."""

import json
import sqlite3
import time
from contextlib import closing
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any

from app.paper.history import encode

ROOT = Path(__file__).resolve().parents[1]
DATABASE = ROOT / "tracker-m13.db"
LEDGER = ROOT.parent / "frontend" / "src" / "ledger.json"
PIN = "cb116fdd8d130db6c895111c91faf70969ea1d0aa488238aee66f50af7fe8018"
VERSIONS = ("Momentum v1", "Mean reversion v1", "Momentum v1 · higher costs",
            "Passive BTC v1", "Passive ETH v1", "Cash benchmark v1")
STEP_MS = 2000
GAP_MS = 6000
MARKS = 44
TOTAL = 3 * MARKS
Row = dict[str, Any]


def digest(value: object) -> str:
    return sha256(encode(value).encode("ascii")).hexdigest()


@dataclass(frozen=True, slots=True)
class Cut:
    window: str
    index: int
    at: int
    journals: tuple[str, ...]
    accounts: tuple[str, ...]


def _cut(window: Row, index: int) -> Cut:
    stamps = window["times"]
    journals = []
    accounts = []
    for version, arm in zip(VERSIONS, window["accounts"], strict=True):
        fills = [f for f in arm["fills"] if f["i"] <= index]
        decisions = [d for d in arm["decisions"] if d["i"] <= index]
        journals.append(arm["journal"])
        accounts.append(digest([
            version, arm["id"], arm["journal"], arm["points"][index], fills, decisions,
        ]))
    return Cut(window["id"], index, window["start"] + stamps[index],
               tuple(journals), tuple(accounts))


def schedule() -> tuple[Cut, ...]:
    raw = LEDGER.read_bytes().replace(b"\r\n", b"\n")
    if sha256(raw).hexdigest() != PIN:
        raise ValueError("unverified practice records")
    data = json.loads(raw)
    return tuple(_cut(w, i) for w in data["windows"] for i in range(MARKS))


@dataclass(frozen=True, slots=True)
class Tip:
    run: int
    times: tuple[int, ...]
    proof: str

    @property
    def complete(self) -> bool:
        return len(self.times) == TOTAL


EMPTY = Tip(0, (), PIN)


def _safe() -> None:
    for suffix in ("", "-journal", "-wal", "-shm"):
        p = DATABASE.with_name(DATABASE.name + suffix)
        if p.is_symlink() or (p.exists() and (not p.is_file() or p.stat().st_nlink != 1)):
            raise ValueError("unsafe practice location")


def _connect(*, write: bool) -> sqlite3.Connection:
    _safe()
    mode = "rw" if write else "ro"
    db = sqlite3.connect(DATABASE.as_uri() + "?mode=" + mode, uri=True, timeout=1,
                         isolation_level=None)
    try:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA synchronous=FULL" if write else "PRAGMA query_only=ON")
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        return db
    except BaseException:
        db.close()
        raise


def initialise() -> None:
    """Only the explicit CLI may create this file. Never replace an existing run."""
    _safe()
    if DATABASE.exists():
        return
    with DATABASE.open("xb"):
        pass
    with closing(_connect(write=True)) as db:
        db.execute("CREATE TABLE frames (run INTEGER, seq INTEGER, written INTEGER,"
                   " accounts TEXT, proof TEXT, PRIMARY KEY(run, seq))")
        db.execute("CREATE TABLE head (id INTEGER PRIMARY KEY CHECK(id=1),"
                   " run INTEGER, size INTEGER, proof TEXT)")
        db.execute("INSERT INTO head VALUES(1,0,0,?)", (PIN,))
        db.commit()


def _chain(previous: str, run: int, seq: int, written: int, cut: Cut) -> str:
    return digest([previous, PIN, run, seq, written, cut.window, cut.index, cut.at, cut.accounts])


def _read(db: sqlite3.Connection, cuts: tuple[Cut, ...]) -> Tip:
    row = db.execute("SELECT run, size, proof FROM head WHERE id=1").fetchone()
    if row is None:
        raise ValueError("lost tracker head")
    run, size, expected = row
    if (type(run) is not int or type(size) is not int or run < 0
            or not 0 <= size <= TOTAL or bool(run) != bool(size)):
        raise ValueError("invalid tracker head")
    newest = db.execute("SELECT max(run) FROM frames").fetchone()[0]
    if newest != (run or None):
        raise ValueError("unmatched tracker run")
    times: list[int] = []
    previous = PIN
    rows = db.execute("SELECT seq, written, accounts, proof FROM frames WHERE run=? "
                      "ORDER BY seq LIMIT ?", (run, TOTAL + 1))
    for seq, written, accounts, proof in rows:
        if (type(seq) is not int or seq != len(times) or seq >= size
                or type(written) is not int or not 0 < written < 2**53
                or times and written - times[-1] < STEP_MS):
            raise ValueError("incomplete or reordered tracker history")
        cut = cuts[seq]
        if (accounts != encode(cut.accounts)
                or proof != _chain(previous, run, seq, written, cut)):
            raise ValueError("changed tracker history")
        times.append(written)
        previous = proof
    if size != len(times) or expected != previous:
        raise ValueError("unreconciled tracker tip")
    return Tip(run, tuple(times), previous)


def read(cuts: tuple[Cut, ...], *, recover: bool = False) -> Tip:
    # After a process crash SQLite may need write access to roll back a hot
    # journal. Only the opt-in publisher may request this on startup.
    with closing(_connect(write=recover)) as db:
        return _read(db, cuts)


def advance(
    cuts: tuple[Cut, ...], expected: Tip, written: int, *, new: bool = False,
) -> Tip:
    """Compare and append one atomic six-account cut. Concurrent readers see a full prefix."""
    with closing(_connect(write=True)) as db:
        old = _read(db, cuts)
        if old != expected or new and not old.complete:
            raise ValueError("run changed or still active")
        if old.complete and not new:
            return old
        if (type(written) is not int or not 0 < written < 2**53
                or old.times and written - old.times[-1] < STEP_MS):
            raise ValueError("clock moved backwards or duplicate publication")
        run = old.run + 1 if new or not old.run else old.run
        prior = EMPTY if new else old
        seq = len(prior.times)
        cut = cuts[seq]
        proof = _chain(prior.proof, run, seq, written, cut)
        db.execute("INSERT INTO frames VALUES(?,?,?,?,?)",
                   (run, seq, written, encode(cut.accounts), proof))
        db.execute("UPDATE head SET run=?,size=?,proof=? WHERE id=1", (run, seq + 1, proof))
        db.commit()
        return Tip(run, (*prior.times, written), proof)


def snapshot(now: int | None = None) -> Row:
    cuts = schedule()
    tip = read(cuts)
    # A writer can commit between hashing the ledger and reading the DB.
    # Judge the returned prefix against the clock after the read.
    if now is None:
        now = time.time_ns() // 1_000_000
    if not tip.times or tip.times[-1] > now:
        raise ValueError("no valid publication")
    seq = len(tip.times) - 1
    cut = cuts[seq]
    return dict(
        source="synthetic", initial="50.00", qualification_credit=False, ledger=PIN,
        run=tip.run, seq=seq, window=cut.window, index=cut.index, at=cut.at,
        versions=VERSIONS, journals=cut.journals, times=tip.times, complete=tip.complete,
    )
