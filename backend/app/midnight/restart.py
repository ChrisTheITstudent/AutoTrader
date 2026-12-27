"""SQLite interruption drill for an immutable, synthetic midnight transcript."""

import sqlite3
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

Rows = tuple[bytes, ...]


def _manifest(records: Rows) -> bytes:
    # Include even the unseen suffix. Lengths distinguish different row boundaries.
    digest = sha256(b"synthetic-midnight-restart-v1")
    for row in records:
        digest.update(len(row).to_bytes(8, "big"))
        digest.update(row)
    return digest.digest()


def _create(db: sqlite3.Connection, records: Rows) -> None:
    db.execute("CREATE TABLE head (id INTEGER PRIMARY KEY CHECK(id=1), pin BLOB, size INTEGER)")
    db.execute("CREATE TABLE ledger (seq INTEGER PRIMARY KEY, payload BLOB NOT NULL)")
    db.execute("INSERT INTO head VALUES (1, ?, 0)", (_manifest(records),))
    db.commit()


def _prefix(db: sqlite3.Connection, records: Rows, size: int) -> Rows:
    # The expected cut is external to this disposable database. A self-consistent
    # older checkpoint must also fail when the exercise expects a later commit.
    head = db.execute("SELECT id, pin, size FROM head").fetchall()
    if not 0 <= size <= len(records) or head != [(1, _manifest(records), size)]:
        raise ValueError("midnight checkpoint mismatch")
    rows = db.execute("SELECT seq, payload FROM ledger ORDER BY seq").fetchall()
    if rows != list(enumerate(records[:size], 1)):
        raise ValueError("midnight prefix mismatch")
    return tuple(payload for _, payload in rows)


def _append(
    db: sqlite3.Connection, records: Rows, start: int, end: int, *, interrupt: bool = False,
) -> None:
    if not start <= end <= len(records):
        raise ValueError("invalid midnight append")
    db.execute("BEGIN IMMEDIATE")
    _prefix(db, records, start)
    db.executemany("INSERT INTO ledger VALUES (?, ?)", enumerate(records[start:end], start + 1))
    db.execute("UPDATE head SET size=? WHERE id=1", (end,))
    if not interrupt:
        db.commit()


def recover(records: Rows, cut: int) -> Rows:
    """Return reopened bytes after rollback and lost acknowledgement at a 1-based cut.

    The caller still has to evaluate the evidence. Matching bytes can describe
    a refused boundary just as precisely as a verified one.
    """
    if (type(records) is not tuple or not records or type(cut) is not int
            or not 1 <= cut <= len(records) or any(type(r) is not bytes or not r for r in records)):
        raise ValueError("invalid midnight exercise")
    with TemporaryDirectory() as directory:
        clean, retry = (Path(directory) / name for name in ("clean.db", "retry.db"))
        with closing(sqlite3.connect(clean)) as db:
            _create(db, records)
            _append(db, records, 0, len(records))
        with closing(sqlite3.connect(clean)) as db:
            expected = _prefix(db, records, len(records))

        with closing(sqlite3.connect(retry)) as db:
            _create(db, records)
            _append(db, records, 0, cut - 1)
            _append(db, records, cut - 1, cut, interrupt=True)
            # Closing without a commit rolls back both the row and the new head.
        with closing(sqlite3.connect(retry)) as db:
            _append(db, records, cut - 1, cut)
            # Discard the connection and any reply after the actual commit.
        with closing(sqlite3.connect(retry)) as db:
            _append(db, records, cut, len(records))
        with closing(sqlite3.connect(retry)) as db:
            actual = _prefix(db, records, len(records))
        if actual != expected:
            raise ValueError("midnight restart divergence")
        return actual


def rehearse_restart(records: Rows, cut: int) -> bool:
    return recover(records, cut) == records
