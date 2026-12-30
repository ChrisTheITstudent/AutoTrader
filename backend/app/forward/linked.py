"""Separate paper segment under an external claim, verified parent and child lease."""

import re
import sqlite3
from contextlib import closing
from copy import deepcopy
from pathlib import Path

from app.forward.accounts import VERSION
from app.forward.inputs import Row
from app.forward.store import Journal, _unpack, require
from app.horizons.reader import Follower, _connect
from app.paper.history import encode
from scripts.windows_forward import _pin, _plain

_FILES = {"RUN.lock", "ANCHOR", "ledger.db", "market.db", "depth.db"}


class LinkedJournal(Journal):
    """The caller verifies both parent copies and holds their guards throughout use."""

    _requires_pause = True

    def __init__(self, root: Path, revision: str, now: int, *,
                 parent: Follower, claim: Row, new: bool):
        parent.guard()
        require(parent.active and parent.seq == parent.tail == parent.run.count+2
                and parent.run.count > 0 and not parent.run.failed and parent.at <= now)
        require(root.is_absolute() and not root.samefile(parent.root))
        require(revision != parent.revision)
        segment, files = claim.get("segment"), claim.get("files")
        require(isinstance(segment, str) and re.fullmatch("[0-9a-f]{32}", segment) is not None
                and segment != parent.identity)
        require(type(files) is dict and set(files) == _FILES and all(
            isinstance(d, str) and re.fullmatch("[0-9a-f]{64}", d) for d in files.values()))
        self._claim: Row = dict(kind="link", version=VERSION, revision=revision, segment=segment,
                                run_id=parent.identity, start=parent.run.start,
                                parent_revision=parent.revision, parent_seq=parent.seq,
                                parent_head=parent.head, files=deepcopy(files))
        require(encode(claim) == encode(self._claim))
        self._new = new
        self._parent = parent
        super().__init__(root, revision, now)

    def _connect(self, db: Path, fresh: bool) -> sqlite3.Connection:
        require(fresh is self._new)
        _plain(self.root, directory=True)
        expected = {"RUN.lock"} if fresh else _FILES
        require({p.name for p in self.root.iterdir()} == expected)
        for name in expected:
            require(_plain(self.root/name).st_size > 0)
        with (self.root/"RUN.lock").open("rb", buffering=0) as lock:
            require(lock.read(128) == _pin(self.revision))
        if fresh:
            # Never create or adopt a replacement after a failed setup.
            with db.open("xb"):
                pass
        else:
            # A hot journal or WAL must not be recovered by a writable connection.
            with db.open("rb") as stream:
                header = stream.read(20)
            require(header[:16] == b"SQLite format 3\0" and header[18:20] == b"\x01\x01")
            with closing(_connect(db)) as reader:
                last = reader.execute("SELECT data FROM events ORDER BY seq DESC LIMIT 1")
                row = last.fetchone()
                require(row is not None and _unpack(row[0])["kind"] == "pause")
        return sqlite3.connect(db.as_uri()+"?mode=rw", uri=True, isolation_level=None, timeout=1)

    def _initial(self, now: int) -> Row:
        self._load_header(self._claim)
        return self._claim

    def _load_header(self, item: Row) -> None:
        require(encode(item) == encode(self._claim))
        self.identity = self._parent.identity
        self.last_time = self._parent.at
        self.run = deepcopy(self._parent.run)
