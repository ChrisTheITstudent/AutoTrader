"""Interrupt a real writer at transaction boundaries in an isolated practice file."""

import subprocess
import sys
from pathlib import Path

import pytest

from app import tracker

_CHILD = """
import os, sys
from pathlib import Path
from app import tracker

tracker.DATABASE = Path(sys.argv[1])
boundary = sys.argv[2]
cuts = tracker.schedule()
old = tracker.read(cuts)
connect = tracker._connect

def interrupt(*, write):
    db = connect(write=write)
    db.execute("PRAGMA cache_size=1")
    def trace(sql):
        if sql.startswith(boundary):
            os._exit(81)
    db.set_trace_callback(trace)
    return db

tracker._connect = interrupt
tracker.advance(cuts, old, 4000)
os._exit(82)
"""


@pytest.mark.parametrize("point", ["UPDATE head", "COMMIT", "after commit"])
def test_recover_without_missing_or_repeating_a_publication(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, point: str,
) -> None:
    path = tmp_path / "private.db"
    monkeypatch.setattr(tracker, "DATABASE", path)
    cuts = tracker.schedule()
    tracker.initialise()
    tracker.advance(cuts, tracker.EMPTY, 2000)
    child = subprocess.run(
        [sys.executable, "-B", "-c", _CHILD, str(path), point],
        cwd=tracker.ROOT, timeout=20, check=False,
    )
    committed = point == "after commit"
    assert child.returncode == (82 if committed else 81)
    resumed = tracker.read(cuts, recover=True)
    assert resumed.times == ((2000, 4000) if committed else (2000,))
    updated = tracker.advance(cuts, resumed, 16000)
    assert updated.times == (*resumed.times, 16000)
    assert tracker.read(cuts) == updated
    assert tracker.snapshot(16000)["index"] == len(resumed.times)
