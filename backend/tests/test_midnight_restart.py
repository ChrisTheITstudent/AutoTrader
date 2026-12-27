"""Synthetic midnight journal recovery. No trading, input files or qualification."""

import sqlite3
from contextlib import closing

import pytest

from app.midnight.restart import _append, _create, _manifest, recover, rehearse_restart

ROWS = (b"opening", b"before", b"boundary", b"after", b"second boundary")


def test_all_cuts_recover_exactly_once() -> None:
    for cut in range(1, len(ROWS) + 1):
        assert recover(ROWS, cut) == ROWS
    assert rehearse_restart((b"one",), 1)
    assert _manifest((b"ab", b"c")) != _manifest((b"a", b"bc"))


@pytest.mark.parametrize("query", [
    "UPDATE ledger SET payload=x'00' WHERE seq=2",
    "DELETE FROM ledger WHERE seq=1",
    "UPDATE ledger SET seq=7 WHERE seq=2",
    "INSERT INTO ledger SELECT 4, payload FROM ledger WHERE seq=3",
    "UPDATE ledger SET payload=CAST(CASE seq WHEN 1 THEN 'before' "
    "ELSE 'opening' END AS BLOB) WHERE seq IN (1, 2)",
    "DELETE FROM head",
    "UPDATE head SET pin=x'00'",
    "DELETE FROM ledger WHERE seq=3; UPDATE head SET size=2",
])
def test_refuse_damaged_or_stale_prefix_before_appending(query: str) -> None:
    with closing(sqlite3.connect(":memory:")) as db:
        _create(db, ROWS)
        _append(db, ROWS, 0, 3)
        db.executescript(query)
        before = db.total_changes
        with pytest.raises(ValueError, match="mismatch"):
            _append(db, ROWS, 3, len(ROWS))
        assert db.total_changes == before


def test_another_run_cannot_supply_a_different_suffix() -> None:
    with closing(sqlite3.connect(":memory:")) as db:
        _create(db, ROWS)
        _append(db, ROWS, 0, 3)
        with pytest.raises(ValueError, match="checkpoint mismatch"):
            _append(db, (*ROWS[:3], b"other"), 3, 4)


def test_invalid_storage_inputs_rejected() -> None:
    for cut in (True, 0, -1, 6):
        with pytest.raises(ValueError):
            recover(ROWS, cut)
    for rows in ((), (b"",), (b"x", b"")):
        with pytest.raises(ValueError):
            recover(rows, 1)
