"""Private paper journal. Confirm a complete transition before exposing any of it."""

import hashlib
import json
import os
import re
import secrets
import sqlite3
import zlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

from app.forward.accounts import PERIODS, VERSION, Forward
from app.forward.inputs import Evidence, Row
from app.observer.prices import SYMBOLS
from app.paper.history import encode
from app.watch_replay.types import Frame

ZERO = "0"*64
MAX_ROW = 2_000_000
SCHEMA = ("CREATE TABLE events(seq INTEGER PRIMARY KEY,slot INTEGER UNIQUE, "
          "data BLOB NOT NULL, digest TEXT NOT NULL)")


def require(ok: bool) -> None:
    if not ok:
        raise ValueError("unverified paper history")


def _file_digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def databases(root: Path) -> dict[str, str]:
    result = {}
    for key in ("market.db", "depth.db"):
        require(not any(os.path.lexists(root/(key+suffix))
                        for suffix in ("-journal", "-wal", "-shm")))
        require((root/key).stat().st_size > 0)
        result[key] = _file_digest(root/key)
    return result


def _unpack(data: bytes) -> Row:
    require(type(data) is bytes and len(data) <= MAX_ROW)
    stream = zlib.decompressobj()
    raw = stream.decompress(data, MAX_ROW+1)
    require(len(raw) <= MAX_ROW and stream.eof and not stream.unused_data)
    row: Row = json.loads(raw)
    require(encode(row).encode("ascii") == raw)
    return row


def _write(path: Path, value: str) -> None:
    with path.open("xb") as file:
        file.write(value.encode("ascii"))
        file.flush()
        os.fsync(file.fileno())


def _read(path: Path) -> str:
    with path.open("rb") as file:
        content = file.read(1025)
        require(len(content) <= 1024)
        return content.decode("ascii")


def _link(prev: str, data: bytes) -> str:
    return hashlib.sha256(bytes.fromhex(prev)+data).hexdigest()


class Journal:
    """Single writer under the process lease. Replay never starts the public adapters."""

    _requires_pause = False

    def __init__(self, root: Path, revision: str, now: int):
        require(re.fullmatch("[0-9a-f]{40}", revision) is not None)
        self.root, self.revision = root, revision
        self.anchor, self.next = root/"ANCHOR", root/"ANCHOR.next"
        self.seq, self.head = 0, ZERO
        self.active = self.restart = self.failed = self._started = False
        self.run: Forward
        self.identity = ""
        db = root/"ledger.db"
        fresh = not db.exists()
        require(fresh == (not self.anchor.exists()) and not (root/"STOP").exists())
        if fresh:
            require(not any(p.name != "RUN.lock" for p in root.iterdir()))
        self.db = self._connect(db, fresh)
        try:
            self.db.execute("PRAGMA trusted_schema=OFF")
            self.db.execute("PRAGMA synchronous=FULL")
            self.db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_ROW+4096)
            if fresh:
                self.db.execute(SCHEMA)
                self._append(self._initial(now))
            else:
                self._recover(now)
        except BaseException:
            self.db.close()
            raise

    def _connect(self, db: Path, fresh: bool) -> sqlite3.Connection:
        return sqlite3.connect(db, isolation_level=None, timeout=1)

    def _initial(self, now: int) -> Row:
        self.identity = secrets.token_hex(16)
        self.run = Forward(now)
        return dict(kind="start", version=VERSION, revision=self.revision,
                    run_id=self.identity, start=now)

    def _load_header(self, item: Row) -> None:
        require(item["kind"] == "start" and item["version"] == VERSION
                and item["revision"] == self.revision
                and re.fullmatch("[a-f0-9]{32}", item["run_id"]) is not None)
        self.identity = item["run_id"]
        self.run = Forward(item["start"])
        self.last_time = self.run.start

    def close(self) -> None:
        self.db.close()

    def _publish(self) -> None:
        operation = "replace"
        try:
            os.replace(self.next, self.anchor)
            operation = "verify"
            require(_read(self.anchor) == self.head)
        except OSError as exc:
            exc.__dict__["anchor_operation"] = operation
            raise

    def _append(self, item: Row) -> None:
        require(not self.failed)
        self.failed = True
        encoded = encode(item).encode("ascii")
        require(len(encoded) <= MAX_ROW)
        data = zlib.compress(encoded, level=3)
        digest = _link(self.head, data)
        operation = ""
        self.db.execute("BEGIN IMMEDIATE")
        try:
            if self.seq:
                operation = "read"
                require(_read(self.anchor) == self.head)
                operation = ""
                require(self.db.execute(
                    "SELECT seq,digest FROM events ORDER BY seq DESC LIMIT 1"
                ).fetchone() == (self.seq, self.head))
            self.db.execute("INSERT INTO events VALUES(?,?,?,?)",
                            (self.seq+1, item.get("slot"), data, digest))
            operation = "stage"
            _write(self.next, digest)
            operation = "commit"
            self.db.commit()
        except BaseException as exc:
            if operation and isinstance(exc, (OSError, sqlite3.Error)):
                exc.__dict__["anchor_operation"] = operation
            self.db.rollback()
            raise
        self.seq += 1
        self.head = digest
        self._publish()
        self.failed = False

    def _recover(self, now: int) -> None:
        require(self.db.execute("PRAGMA integrity_check(1)").fetchall() == [("ok",)])
        require(self.db.execute("SELECT sql FROM sqlite_schema WHERE sql IS NOT NULL")
                .fetchall() == [(SCHEMA,)])
        anchor = _read(self.anchor)
        prior = ZERO
        seal = None
        self.last_time = 0
        for seq, slot, data, digest in self.db.execute("SELECT * FROM events ORDER BY seq"):
            require(seq == self.seq+1 and _link(self.head, data) == digest)
            item = _unpack(data)
            kind = item["kind"]
            require(item.get("slot") == slot)
            if not self.seq:
                self._load_header(item)
            elif kind == "open":
                require(item["previous_clean"] is (not self.active))
                require(not self._requires_pause or not self.active)
                self.active = True
                self.restart = bool(self.run.count)
                seal = None
            elif kind == "pause":
                require(self.active)
                self.active = False
                seal = item["databases"]
            elif kind == "tick":
                require(self.active and item["restart"] is self.restart)
                ev, result = self.run.step(item["input"], self.restart)
                require(ev.tick.slot == slot and encode(result) == encode(item["result"]))
                self.last_time = ev.tick.at_ms
                self.restart = False
            else:
                raise ValueError("terminal or unknown history")
            prior = self.head
            self.seq, self.head = seq, digest
        require(self.seq > 0 and now >= self.last_time)
        if self._requires_pause:
            require(not self.active and seal is not None and not os.path.lexists(self.next))
        elif self.next.exists():
            staged = _read(self.next)
            require(re.fullmatch("[a-f0-9]{64}", staged) is not None)
            if self.head == anchor:
                self.next.unlink()  # Transaction was never committed.
            else:
                require(prior == anchor and staged == self.head)
                self._publish()
        require(_read(self.anchor) == self.head)
        if seal is not None:
            require(seal == databases(self.root))
        elif self.run.count:
            for key in ("market.db", "depth.db"):
                path = self.root/key
                require(path.is_file() and path.stat().st_size > 0)
        self.restart = bool(self.run.count)

    def begin(self) -> None:
        require(not self._started)
        self._started = True
        self._append(dict(kind="open", previous_clean=not self.active))
        self.active = True
        self.restart = bool(self.run.count)

    def pause(self) -> None:
        require(self._started and self.active)
        self._append(dict(kind="pause", databases=databases(self.root)))
        self.active = False

    def emergency(self) -> None:
        self._append(dict(kind="emergency"))
        self.active = False
        self.failed = True

    def accept(self, raw: Row, screen: Callable[[Frame], list[Row]],
               guard: Callable[[], None]) -> Row:
        require(self._started and self.active and not self.failed)
        try:
            # Canonicalise before mutation. Replay sees exactly the same key order and numbers.
            original = json.loads(encode(raw))
            ev, result = self.run.step(original, self.restart)
            markets = screen(ev.tick)
            guard()
            self._append(dict(kind="tick", slot=ev.tick.slot, input=original, result=result,
                              markets=markets, restart=self.restart))
            self.restart = False
            return self._view(ev, markets, result["broken"])
        except BaseException:
            self.failed = True
            raise

    def _view(self, ev: Evidence, markets: list[Row], broken: bool) -> Row:
        f = ev.tick
        old: dict[str, dict[str, Row]] = {p.name: {} for p in self.run.profiles}
        for period, offset in PERIODS.items():
            if offset > f.slot:
                continue
            sql = "SELECT data FROM events WHERE slot=?"
            hit = self.db.execute(sql, (f.slot-offset,)).fetchone()
            if hit:
                result = _unpack(hit[0])["result"]
                for name, profile in result["profiles"].items():
                    old[name][period] = {key: a["point"] for key, a in profile["accounts"].items()}
        prices: dict[str, Any] = dict.fromkeys((*SYMBOLS, "USDTAUD"))
        for key, q in zip((*SYMBOLS, "USDTAUD"), (f.btc, f.eth, f.fx), strict=True):
            if q:
                prices[key] = dict(bid=q.bid, ask=q.ask, age_ms=f.at_ms-q.received_ms)
        reasons = ev.reasons + (["interrupted_window"] if broken else [])
        return dict(scope="m13_forward_paper", run_id=self.identity, status="running", credit=0,
                    start_ms=self.run.start, at_ms=f.at_ms, slot=f.slot, samples=self.run.count,
                    eligible=self.run.eligible, gap_reasons=reasons, prices=prices, markets=markets,
                    profiles=[p.view(old[p.name]) for p in self.run.profiles])
