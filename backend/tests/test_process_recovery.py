"""Exercise saved synthetic v2 inputs in temporary SQLite ledgers only."""

import pytest
from paper_sql_probe import _interrupt_write
from process_recovery_probe import _save, compare_process_recovery
from publication_probe import OPTIONS, record
from saved_risk_probe import ORDERS, read_ledger
from sqlalchemy import event

from app.db import make_engine


def test_spawned_writers_reopen_original_inputs(tmp_path):
    compare_process_recovery(tmp_path)


@pytest.mark.parametrize("damage", ["missing", "cut", "events", "order", "duplicate"])
def test_damaged_file_cannot_change_a_reservation(tmp_path, damage):
    raw, _, segments = record()
    saved = _save(tmp_path / "inputs", raw, segments, ORDERS, OPTIONS)
    db = make_engine(f"sqlite:///{tmp_path / 'test.db'}")
    try:
        _interrupt_write(db, lambda: saved.replay(db, "new"), 2, after_commit=False)
        before = read_ledger(db)
        assert before[0].sequence == 1
        filename = {"events": "events.json", "order": "plan.json", "duplicate": "plan.json"}
        path = saved.folder / filename.get(damage, "archive-1")
        original = path.read_bytes()
        changed = {
            "cut": original[:-1],
            "events": original.replace(b'"snapshot":false', b'"snapshot":true', 1),
            "order": original.replace(b"request-0", b"request-9"),
            "duplicate": b'{"count":2,' + original[1:],
        }
        if damage == "missing":
            path.unlink()
        else:
            assert changed[damage] != original
            path.write_bytes(changed[damage])

        def no_sql(*args):
            raise AssertionError("opened ledger with incomplete or altered files")

        event.listen(db, "before_cursor_execute", no_sql)
        for mode in ("resume", "verify"):
            with pytest.raises(FileNotFoundError if damage == "missing" else ValueError):
                saved.replay(db, mode)
        event.remove(db, "before_cursor_execute", no_sql)
        assert read_ledger(db) == before
        path.write_bytes(original)
        result = saved.replay(db, "resume")
        assert result["sequence"] == 12 and result == saved.replay(db, "verify")
    finally:
        db.dispose()
