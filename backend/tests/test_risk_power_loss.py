"""Model power cuts by reopening copies of actual SQLite pages and journals.

Preserve previous durable commits. Vary which current writes reached storage,
then let SQLite recover without process memory or a shared-memory index.
These tests do not reproduce physical hardware, filesystem or controller failures.
"""

import json
from unittest.mock import patch

import pytest
from paper_sql_probe import _interrupt_write
from process_recovery_probe import _prefix, _reference, _save, _sealed
from publication_probe import OPTIONS, partial_case, record
from saved_risk_probe import ORDERS, check_reference, read_ledger
from sqlalchemy import inspect

from app.db import make_engine
from app.risk import journal

PAGE = 512
FRAME = 24 + PAGE


def _configure(db, mode):
    with db.connect() as c:
        c.exec_driver_sql(f"PRAGMA page_size={PAGE}")
        assert c.exec_driver_sql(f"PRAGMA journal_mode={mode}").scalar() == mode
        c.exec_driver_sql("PRAGMA synchronous=FULL")
        assert c.exec_driver_sql("PRAGMA synchronous").scalar() == 2
        assert c.exec_driver_sql("PRAGMA page_size").scalar() == PAGE
        # Force real dirty pages to disk before COMMIT in rollback mode.
        # In WAL mode keep each append together and prevent log recycling.
        c.exec_driver_sql("PRAGMA cache_size=1")
        c.exec_driver_sql("PRAGMA cache_spill=1" if mode == "delete" else "PRAGMA cache_spill=0")
        c.exec_driver_sql("PRAGMA wal_autocheckpoint=0")


def _wal_images(main, durable, log):
    # A nonzero database size marks the commit frame. A filesystem can
    # require padding copies of it, so cut before the first such frame.
    assert log.startswith(durable)
    assert (len(log) - 32) % FRAME == 0
    start = len(durable) or 32
    frame = next(i for i in range(start, len(log), FRAME)
                 if int.from_bytes(log[i + 4:i + 8], "big"))
    assert frame > start
    return {
        "lost": (main, durable),
        "uncommitted": (main, log[:frame]),
        "torn": (main, log[:frame + FRAME - PAGE // 2]),
        "committed": (main, log),
    }


def _rollback_images(previous, spilled, hot, current):
    # SQLite synced the original pages into the hot journal before spilling.
    assert hot[:8] == bytes.fromhex("d9d505f920a163d7")
    assert spilled != previous
    pairs = zip(previous, spilled, strict=False)
    first = next((i for i, (a, b) in enumerate(pairs) if a != b), len(previous))
    # Keep only part of the first changed page, losing the rest of the spill.
    split = first + 1
    torn = spilled[:split] + previous[split:]
    assert torn != previous and torn != spilled
    return {
        "lost": (previous, hot),
        "uncommitted": (spilled, hot),
        "torn": (torn, hot),
        "committed": (current, None),
    }


def _capture(db, path, mode, saved, manual):
    _configure(db, mode)
    sidecar = path.with_suffix(".db-wal" if mode == "wal" else ".db-journal")
    previous = path.read_bytes()
    durable = b""
    images = []
    commit = db.dialect.do_commit

    def observe(connection):
        nonlocal previous, durable
        before = path.read_bytes()
        if mode == "delete":
            hot = sidecar.read_bytes()
        commit(connection)
        current = path.read_bytes()
        if mode == "wal":
            log = sidecar.read_bytes()
            assert before == previous == current
            cuts = _wal_images(current, durable, log)
            durable = log
        else:
            assert not sidecar.exists()
            cuts = _rollback_images(previous, before, hot, current)
        images.append(cuts)
        previous = current

    with patch.object(db.dialect, "do_commit", observe):
        if manual:
            assert journal.emergency_stop(db) == 5
        else:
            saved.replay(db, "new")
    return sidecar.suffix, images


def _recover(path, suffix, image, count, saved, expected, manual):
    main, side = image
    path.write_bytes(main)
    if side:
        path.with_suffix(suffix).write_bytes(side)
    db = make_engine(f"sqlite:///{path}")
    try:
        with db.connect() as c:
            assert c.exec_driver_sql("PRAGMA integrity_check").all() == [("ok",)]
        if count < 0:
            assert inspect(db).get_table_names() == []
        else:
            _prefix(db, expected, count)
        if manual:
            # Reconcile the stop before any replay can fill the pending ETH order.
            assert journal.emergency_stop(db) == 5
        elif count < len(expected[1]):
            saved.replay(db, "new" if count < 0 else "resume")
        if expected[0].stopped:
            _sealed(db, saved, expected)
        else:
            assert saved.replay(db, "verify") == saved.replay(db, "resume")
            assert read_ledger(db) == expected
    finally:
        db.dispose()


@pytest.mark.parametrize("mode", ["delete", "wal"])
@pytest.mark.parametrize("case", ["partial", "drawdown", "manual"])
def test_synthetic_power_loss(tmp_path, mode, case):
    manual = case == "manual"
    if case == "partial":
        saved = _save(tmp_path / "inputs", *partial_case(50, "12.01200000"))
        result, expected = _reference(saved)
        assert result["state"]["account"]["cash_aud"] == "31.96398200"
        assert json.loads(expected[1][1].record)["outcome"]["status"] == "partial"
    else:
        raw, _, segments = record()
        saved = _save(tmp_path / "inputs", raw, segments, ORDERS, OPTIONS)
        result, expected = _reference(saved)
        check_reference(result, expected[1])

    path = tmp_path / "source.db"
    db = make_engine(f"sqlite:///{path}")
    try:
        if manual:
            _configure(db, mode)
            _interrupt_write(db, lambda: saved.replay(db, "new"), 5, after_commit=False)
            _prefix(db, expected, 4)
            db.dispose()
        suffix, images = _capture(db, path, mode, saved, manual)
        if manual:
            tip, rows = read_ledger(db)
            assert rows[:-1] == expected[1][:4] and tip.state == rows[3].state
            assert json.loads(rows[-1].record)["reason"] == "operator_emergency_stop"
            expected = tip, rows
        else:
            assert read_ledger(db) == expected
    finally:
        db.dispose()

    assert len(images) == (1 if manual else len(expected[1]) + 1)
    for sequence, cuts in enumerate(images, start=5 if manual else 0):
        for phase, image in cuts.items():
            count = sequence if phase == "committed" else sequence - 1
            target = tmp_path / f"{sequence}-{phase}.db"
            _recover(target, suffix, image, count, saved, expected, manual)
