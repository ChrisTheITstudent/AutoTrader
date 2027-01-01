"""Consume committed M13 paper events without taking a lease or repairing the source."""

import ctypes
import os
import re
import sqlite3
import sys
from collections.abc import Callable
from contextlib import closing, nullcontext
from pathlib import Path

from app.forward.accounts import VERSION, Forward
from app.forward.inputs import Evidence, Row
from app.forward.store import MAX_ROW, SCHEMA, ZERO, _link, _unpack, require
from app.paper.history import encode
from scripts.windows_forward import (
    PAIRED_TRIALS,
    PublicationBusy,
    ZeroLinks,
    _pin,
    _plain,
    publication,
)

BATCH = 16
Sink = Callable[[Forward, Evidence, Row], None]


class Publishing(Exception):
    """Source in transition. Discard the read and retry without interfering."""


def _anchor(path: Path) -> str:
    # Windows must let the writer replace the anchor even during this read.
    if sys.platform == "win32":
        import msvcrt
        from ctypes import wintypes as w

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        create = kernel.CreateFileW
        create.argtypes = (w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE)
        create.restype = w.HANDLE
        handle = create(str(path), 0x80000000, 7, None, 3, 0x80, None)
        if handle in (None, w.HANDLE(-1).value):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
        except BaseException:
            kernel.CloseHandle(w.HANDLE(handle))
            raise
        with os.fdopen(fd, "rb", buffering=0) as file:
            raw = file.read(65)
    else:
        with path.open("rb") as stream:
            raw = stream.read(65)
    require(re.fullmatch(rb"[0-9a-f]{64}", raw) is not None)
    return raw.decode("ascii")


def _pinned(root: Path, revision: str) -> None:
    require(not os.path.lexists(root/"STOP"))
    for name in ("RUN.lock", "ledger.db", "ANCHOR"):
        _plain(root/name)
    # A buffered read could cross the exclusive writer byte at offset 256.
    with (root/"RUN.lock").open("rb", buffering=0) as file:
        require(file.read(128) == _pin(revision))
    for suffix in ("-wal", "-shm"):
        require(not os.path.lexists(root/("ledger.db"+suffix)))
    for name in ("ledger.db-journal", "ANCHOR.next"):
        path = root/name
        if os.path.lexists(path):
            try:
                _plain(path)
            except (FileNotFoundError, ZeroLinks):
                # Windows can unlink this transient marker during the check.
                # Discard this read unconditionally, even if it is already gone.
                pass
            raise Publishing


def _connect(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(path.as_uri()+"?mode=ro", uri=True, timeout=0, isolation_level=None)
    try:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA temp_store=MEMORY")
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_ROW+4096)
        require(db.execute("PRAGMA journal_mode").fetchone() == ("delete",))
        require(db.execute("SELECT sql FROM sqlite_schema WHERE sql IS NOT NULL")
                .fetchall() == [(SCHEMA,)])
        return db
    except BaseException:
        db.close()
        raise


class Follower:
    """Recompute the pinned transition before offering it to independent research."""

    def __init__(self, root: Path, sink: Sink, revision: str):
        require(re.fullmatch("[0-9a-f]{40}", revision) is not None)
        self.revision = revision
        self.root, self.sink = root, sink
        self.path = root/"ledger.db"
        self.directory = _plain(root, directory=True)
        self.original = _plain(self.path)
        self.seq = self.tail = self.at = 0
        self.head = ZERO
        self.identity = ""
        self.active = self.restart = self.failed = False
        self.run: Forward

    def guard(self) -> str:
        # Release before SQLite, decoding, simulation and rendering. Check the
        # boundary again after each read so intervening commits discard the batch.
        lock = (publication(self.root, self.revision) if self.root.name in PAIRED_TRIALS
                else nullcontext())
        try:
            with lock:
                require(not self.failed and os.path.samestat(
                    self.directory, _plain(self.root, directory=True)))
                require(os.path.samestat(self.original, _plain(self.path)))
                _pinned(self.root, self.revision)
                return _anchor(self.root/"ANCHOR")
        except PublicationBusy:
            raise Publishing from None

    def _batch(self) -> list[tuple[int, int | None, bytes, str]]:
        anchor = self.guard()
        with closing(_connect(self.path)) as db:
            # Do not hold a read lock while decoding, scoring or drawing charts.
            last = db.execute("SELECT seq,digest FROM events ORDER BY seq DESC LIMIT 1")
            pair = last.fetchone()
            require(pair is not None)
            tail, digest = pair
            require(type(tail) is int and tail >= max(self.tail, 1))
            if self.seq:
                prev = db.execute(
                    "SELECT data,digest FROM events WHERE seq=?", (self.seq,)
                ).fetchone()
                require(prev is not None and prev[1] == self.head and
                        _link(self.prior, prev[0]) == self.head)
            rows = db.execute(
                "SELECT * FROM events WHERE seq>? AND seq<=? ORDER BY seq LIMIT ?",
                (self.seq, tail, BATCH),
            ).fetchall()
        if self.guard() != anchor:
            raise Publishing
        require(digest == anchor and len(rows) == min(BATCH, tail-self.seq))
        self.tail = tail
        return rows

    def _event(self, slot: int | None, item: Row, now: int) -> None:
        kind = item["kind"]
        require(item.get("slot") == slot)
        if not self.seq:
            require(kind == "start" and item["revision"] == self.revision
                    and item["version"] == VERSION
                    and re.fullmatch("[0-9a-f]{32}", item["run_id"]) is not None)
            self.run = Forward(item["start"])
            self.identity = item["run_id"]
            self.at = self.run.start
            require(0 < self.at <= now)
        elif kind == "open":
            require(item["previous_clean"] is (not self.active))
            self.active = True
            self.restart = bool(self.run.count)
        elif kind == "pause":
            seals = item["databases"]
            require(self.active and set(seals) == {"market.db", "depth.db"} and all(
                re.fullmatch("[0-9a-f]{64}", d) for d in seals.values()))
            self.active = False
        elif kind == "tick":
            require(self.active and item["restart"] is self.restart)
            ev, result = self.run.step(item["input"], self.restart)
            require(slot == ev.tick.slot and self.at <= ev.tick.at_ms <= now
                    and encode(result) == encode(item["result"]))
            self.at = ev.tick.at_ms
            self.sink(self.run, ev, result)
            self.restart = False
        else:
            raise ValueError("terminal or unknown paper event")

    def poll(self, now: int | Callable[[], int]) -> bool:
        """Return True only at a verified published boundary. Fail closed on ambiguity."""
        try:
            try:
                batch = self._batch()
            except sqlite3.OperationalError as exc:
                if getattr(exc, "sqlite_errorcode", None) in (sqlite3.SQLITE_BUSY,
                                                              sqlite3.SQLITE_LOCKED):
                    raise Publishing from exc
                raise
            self.failed = True
            clock = now() if callable(now) else now
            for seq, slot, data, digest in batch:
                require(seq == self.seq+1 and _link(self.head, data) == digest)
                self._event(slot, _unpack(data), clock)
                self.prior, self.head, self.seq = self.head, digest, seq
            require(self.at <= clock)
            self.failed = False
            if self.seq != self.tail:
                return False
            anchor = self.guard()
            return self.run.count > 0 and anchor == self.head
        except Publishing:
            raise
        except BaseException:
            self.failed = True
            raise
