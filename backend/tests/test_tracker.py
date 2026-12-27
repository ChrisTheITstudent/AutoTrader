"""M13 synthetic checkpoints, publisher and authenticated local projection."""

import json
import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier

import pytest
from fastapi.testclient import TestClient

from app import tracker
from app.access import ReadAccess
from app.config import Settings
from app.db import Base, make_engine
from app.main import create_app
from scripts import practice_tracker as publisher

URL = "/api/practice-tracker"
LOCAL = "http://127.0.0.1:5173"
BASE = 1_800_000_000_000


@pytest.fixture(autouse=True)
def private(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for key in list(os.environ):
        if key.upper().startswith("AUTOTRADER_"):
            monkeypatch.delenv(key)
    monkeypatch.setattr(tracker, "DATABASE", tmp_path / "practice.db")
    monkeypatch.setenv("AUTOTRADER_DATABASE_URL", f"sqlite:///{tmp_path / 'diagnostics.db'}")


@pytest.fixture(scope="module")
def cuts() -> tuple[tracker.Cut, ...]:
    return tracker.schedule()


def test_private_projection_requires_opt_in_and_reads_without_advancing(
    cuts: tuple[tracker.Cut, ...], monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = Settings()
    engine = make_engine(settings.database_url)
    try:
        Base.metadata.create_all(engine)
    finally:
        engine.dispose()
    guard = ReadAccess()
    with TestClient(create_app(settings, access=guard), base_url=LOCAL) as client:
        assert client.get(URL).status_code == 401
        headers = {"authorization": "Bearer " + guard.issue(), "origin": LOCAL}
        for extra in ({"origin": "https://other.invalid"}, {"host": "other.invalid"},
                      {"sec-fetch-site": "cross-site"}):
            assert client.get(URL, headers=headers | extra).status_code == 403
        assert client.post(URL, headers=headers).status_code == 405
        assert client.get(URL, headers=headers).status_code == 503
        assert not tracker.DATABASE.exists()
        tracker.initialise()
        assert client.get(URL, headers=headers).status_code == 503
        tip = tracker.advance(cuts, tracker.EMPTY, 1)
        tip = tracker.advance(cuts, tip, 1 + 2 * tracker.GAP_MS)
        before = tracker.DATABASE.read_bytes()
        for _ in range(2):
            answer = client.get(URL, headers=headers)
            assert answer.status_code == 200 and answer.headers["cache-control"] == "no-store"
            data = answer.json()
            assert data.pop("checked") >= tip.times[-1] and 0 < data.pop("expires") <= 3600
            assert data == {
                "source": "synthetic", "initial": "50.00", "qualification_credit": False,
                "ledger": tracker.PIN, "run": 1, "seq": 1, "window": cuts[1].window,
                "index": 1, "at": cuts[1].at, "versions": list(tracker.VERSIONS),
                "journals": list(cuts[1].journals), "times": list(tip.times), "complete": False,
            }
        assert tracker.DATABASE.read_bytes() == before
        snapshot = tracker.snapshot

        def revoke_during_read(now: int | None = None) -> tracker.Row:
            guard.revoke()
            return snapshot(now)

        with monkeypatch.context() as patch:
            patch.setattr(tracker, "snapshot", revoke_during_read)
            assert client.get(URL, headers=headers).status_code == 401
        headers["authorization"] = "Bearer " + guard.issue()
        with closing(sqlite3.connect(tracker.DATABASE)) as db:
            db.execute("UPDATE frames SET accounts='damaged' WHERE seq=0")
            db.commit()
        refused = client.get(URL, headers=headers)
        assert refused.status_code == 503
        assert refused.json() == {"detail": "Practice tracker unavailable"}


@pytest.mark.parametrize("setting,value", [
    ("MARKET_DATA_ENABLED", "true"), ("STARTING_CAPITAL_AUD", "51"),
    ("MARKET_DATA_SYMBOLS", '["ETHUSDT"]'),
])
def test_offline_profile_checked_before_publication(
    monkeypatch: pytest.MonkeyPatch, setting: str, value: str,
) -> None:
    monkeypatch.setenv("AUTOTRADER_" + setting, value)
    with pytest.raises(ValueError):
        publisher.publish()
    assert not tracker.DATABASE.exists()


class Clock:
    now = BASE
    pause = False

    def time_ns(self) -> int:
        return self.now * 1_000_000

    def sleep(self, seconds: float) -> None:
        assert seconds == 2.0
        if self.pause:
            raise KeyboardInterrupt
        self.now += 2000


def test_cli_pause_resume_complete_then_explicit_independent_restart(
    cuts: tuple[tracker.Cut, ...], monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    clock = Clock()
    monkeypatch.setattr(publisher, "time", clock)
    clock.pause = True
    with pytest.raises(KeyboardInterrupt):
        publisher.publish()
    first = tracker.read(cuts)
    assert first.run == 1 and first.times == (BASE,)
    with pytest.raises(ValueError):
        publisher.publish(new=True)
    clock.now -= 1
    with pytest.raises(ValueError):
        publisher.publish()
    assert tracker.read(cuts) == first
    clock.now += 20_001
    clock.pause = False
    publisher.publish()
    final = tracker.read(cuts)
    assert final.complete and final.run == 1
    assert final.times == (BASE, *range(BASE + 20_000, BASE + 282_000, 2000))
    output = capsys.readouterr().out.splitlines()
    assert output[:-1] == [f"Synthetic run 1 | {i}/132 | zero credit" for i in range(1, 133)]
    assert tracker.snapshot(clock.now)["complete"] is True
    publisher.publish()
    assert tracker.read(cuts) == final
    assert tracker.advance(cuts, final, clock.now) == final
    clock.now += 2000
    clock.pause = True
    with pytest.raises(KeyboardInterrupt):
        publisher.publish(new=True)
    resumed = tracker.read(cuts)
    assert resumed.run == 2 and resumed.times == (clock.now,)
    with closing(sqlite3.connect(tracker.DATABASE)) as db:
        rows = db.execute("SELECT run,seq,accounts FROM frames ORDER BY run,seq").fetchall()
    assert len(rows) == 133
    assert [c.window for c in cuts[::44]] == ["continuation", "reversal", "mixed"]
    for i, (run, seq, accounts) in enumerate(rows):
        cut = cuts[i % 132]
        assert (run, seq, cut.index) == (1 + i // 132, i % 132, i % 44)
        assert len(cut.accounts) == len(cut.journals) == 6
        assert json.loads(accounts) == list(cut.accounts)


def test_two_writers_cannot_publish_same_prefix_twice(cuts: tuple[tracker.Cut, ...]) -> None:
    tracker.initialise()
    barrier = Barrier(2, timeout=5)

    def publish_once() -> tracker.Tip | None:
        old = tracker.read(cuts)
        barrier.wait()
        try:
            return tracker.advance(cuts, old, BASE)
        except ValueError:
            return None

    with ThreadPoolExecutor(2) as pool:
        attempts = [pool.submit(publish_once) for _ in range(2)]
        results = [attempt.result() for attempt in attempts]
    tip = tracker.read(cuts)
    assert tip.times == (BASE,) and results.count(tip) == results.count(None) == 1
    for invalid in (BASE - 1, BASE, BASE + 1999, 2**53, True):
        with pytest.raises(ValueError):
            tracker.advance(cuts, tip, invalid)
    with pytest.raises(ValueError):
        tracker.snapshot(BASE - 1)
    assert tracker.read(cuts) == tip


@pytest.mark.parametrize("damage", [
    "DELETE FROM head",
    "UPDATE head SET run=2",
    "UPDATE head SET size=1",
    "UPDATE head SET proof='stale'",
    "DELETE FROM frames WHERE seq=0",
    "DELETE FROM frames WHERE seq=1",
    "UPDATE frames SET seq=3 WHERE seq=1",
    "UPDATE frames SET written=written-1 WHERE seq=0",
    "UPDATE frames SET accounts='[]' WHERE seq=1",
    "UPDATE frames SET proof='broken' WHERE seq=0",
])
def test_damage_blocks_read_and_resume(cuts: tuple[tracker.Cut, ...], damage: str) -> None:
    tracker.initialise()
    first = tracker.advance(cuts, tracker.EMPTY, BASE)
    second = tracker.advance(cuts, first, BASE + 2000)
    with closing(sqlite3.connect(tracker.DATABASE)) as db:
        db.execute(damage)
        db.commit()
    before = tracker.DATABASE.read_bytes()
    tracker.initialise()
    with pytest.raises(ValueError):
        tracker.read(cuts)
    with pytest.raises(ValueError):
        tracker.advance(cuts, second, BASE + 4000)
    assert tracker.DATABASE.read_bytes() == before


def test_reviewed_ledger_is_pinned_before_initialisation(
    cuts: tuple[tracker.Cut, ...], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    raw = tracker.LEDGER.read_bytes().replace(b"\r\n", b"\n")
    copy = tmp_path / "ledger.json"
    monkeypatch.setattr(tracker, "LEDGER", copy)
    copy.write_bytes(raw.replace(b"\n", b"\r\n"))
    assert tracker.schedule() == cuts
    copy.write_bytes(raw + b" ")
    with pytest.raises(ValueError):
        publisher.publish()
    assert not tracker.DATABASE.exists()


@pytest.mark.parametrize("suffix", ["", "-journal", "-wal", "-shm"])
def test_symlinks_refused_before_open(
    tmp_path: Path, cuts: tuple[tracker.Cut, ...], suffix: str,
) -> None:
    target = tmp_path / "separate"
    target.write_bytes(b"preserve")
    link = tmp_path / (tracker.DATABASE.name + suffix)
    try:
        link.symlink_to(target)
    except (NotImplementedError, OSError):
        pytest.skip("host does not allow symbolic links")
    with pytest.raises(ValueError):
        tracker.initialise()
    with pytest.raises(ValueError):
        tracker.read(cuts)
    with pytest.raises(ValueError):
        tracker.advance(cuts, tracker.EMPTY, BASE)
    assert target.read_bytes() == b"preserve" and link.is_symlink()


def test_publication_during_read_is_not_a_future_record(
    cuts: tuple[tracker.Cut, ...], monkeypatch: pytest.MonkeyPatch,
) -> None:
    tracker.initialise()
    now = BASE
    real_read = tracker.read

    def concurrent(rows: tuple[tracker.Cut, ...]) -> tracker.Tip:
        nonlocal now
        now += 1
        tracker.advance(rows, tracker.EMPTY, now)
        return real_read(rows)

    with monkeypatch.context() as patch:
        patch.setattr(tracker.time, "time_ns", lambda: now * 1_000_000)
        patch.setattr(tracker, "read", concurrent)
        assert tracker.snapshot()["times"] == (BASE + 1,)
    with pytest.raises(ValueError):
        tracker.snapshot(BASE)
