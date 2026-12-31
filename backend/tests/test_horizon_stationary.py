"""Detached synthetic copies only. Do not inspect a working installation."""

import sqlite3
from contextlib import closing, contextmanager
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import test_interrupted_review as fixture
from test_interrupted_review import LATER, contents, exact
from test_interrupted_review import providers as providers  # noqa: F401
from test_interrupted_review import ticks as ticks  # noqa: F401

from app.horizons import stationary
from scripts.windows_forward import TRIAL_C, TRIAL_FILES, _pin


@pytest.fixture
def copy(tmp_path, providers, ticks, monkeypatch):
    monkeypatch.setattr(fixture, "PIN", stationary.REVISION)
    return fixture.write(tmp_path/stationary.FOLDER, providers, ticks[:1], "pause")


def test_read_only_original_state_and_held_windows_copy(tmp_path, providers, ticks, monkeypatch):
    monkeypatch.setattr(fixture, "PIN", stationary.REVISION)
    copy = fixture.write(tmp_path/stationary.FOLDER, providers, ticks[:2]+ticks[3:], "pause")
    before = contents(copy.root)
    seen, held = [], set()
    connect = sqlite3.connect

    @contextmanager
    def protect(path):
        assert path.parent == copy.root
        held.add(path.name)
        try:
            yield
        finally:
            held.remove(path.name)

    def readonly(url, **kwargs):
        assert held == TRIAL_FILES
        assert url.startswith(copy.root.as_uri()+"/") and url.endswith("?mode=ro")
        assert kwargs["uri"] and kwargs["timeout"] == 0
        return connect(url, **kwargs)

    monkeypatch.setattr(stationary, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(stationary, "_profile", lambda: copy.root.parent)
    monkeypatch.setattr(stationary, "hold_file", protect)
    monkeypatch.setattr(sqlite3, "connect", readonly)

    def receive(run, ev, result):
        assert held == TRIAL_FILES and run.count == len(seen)+1
        seen.append(ev.tick.slot)

    watch = stationary.replay(copy.root, LATER, receive)
    assert not held and not watch.active and len(seen) == copy.run.count
    assert seen == [0, 1, *range(3, 34)]
    assert (watch.identity, watch.head) == (copy.identity, copy.head)
    assert exact(watch.run) == exact(copy.run) and contents(copy.root) == before


@pytest.mark.parametrize("marker", ["STOP", "ANCHOR.next", "depth.db-wal", "ledger.db-journal"])
def test_no_sqlite_on_extra_files(copy, marker, monkeypatch):
    (copy.root/marker).touch()
    before = contents(copy.root)
    monkeypatch.setattr(sqlite3, "connect", lambda *_a, **_k: pytest.fail("opened SQLite"))
    with pytest.raises(ValueError):
        stationary.replay(copy.root, LATER, Mock())
    assert contents(copy.root) == before


def test_never_discover_live_folders_or_accept_aliases(tmp_path, monkeypatch):
    monkeypatch.setattr(stationary, "_inspect", Mock(side_effect=AssertionError))
    for root in (tmp_path/TRIAL_C, tmp_path/TRIAL_C/stationary.FOLDER,
                 tmp_path/".."/stationary.FOLDER):
        with pytest.raises(ValueError):
            stationary.replay(root, LATER, Mock())
    monkeypatch.setattr(stationary, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(stationary, "_profile", lambda: tmp_path)
    with pytest.raises(ValueError):
        stationary.replay(tmp_path/"other"/stationary.FOLDER, LATER, Mock())


@pytest.mark.parametrize("fault", ["market.db", "depth.db", "pin", "start", "anchor", "result",
                                   "hidden", "chain", "future", "active", "empty", "emergency"])
def test_refuse_unverified_or_unpaused_input(tmp_path, providers, ticks, fault, monkeypatch):
    root = tmp_path/stationary.FOLDER
    pin = stationary.REVISION
    if fault != "start":
        monkeypatch.setattr(fixture, "PIN", pin)
    if fault == "result":
        # Internally consistent hashes cannot replace re-execution of the recorded result.
        append = fixture.Journal._append

        def altered(journal, item):
            if item["kind"] == "tick":
                item["result"]["broken"] = not item["result"]["broken"]
            append(journal, item)

        monkeypatch.setattr(fixture.Journal, "_append", altered)
    ending = {"active": None, "emergency": "emergency"}.get(fault, "pause")
    fixture.write(root, providers, [] if fault == "empty" else ticks[:1], ending)
    if fault.endswith(".db"):
        with (root/fault).open("ab") as db:
            db.write(b"changed")
    elif fault in ("pin", "start"):
        (root/"RUN.lock").write_bytes(_pin(pin if fault == "start" else "e"*40))
    elif fault == "anchor":
        (root/"ANCHOR").write_bytes(b"f"*64)
    elif fault in ("hidden", "chain"):
        with closing(sqlite3.connect(root/"ledger.db", isolation_level=None)) as db:
            if fault == "hidden":
                db.execute("INSERT INTO events SELECT 0,NULL,data,digest FROM events WHERE seq=1")
            else:
                db.execute("UPDATE events SET digest=? WHERE seq=3", ("e"*64,))
    before = contents(root)
    sink = Mock()
    with pytest.raises(ValueError):
        stationary.replay(root, 1 if fault == "future" else LATER, sink)
    sink.assert_not_called()
    assert contents(root) == before


def test_reject_late_change_even_after_valid_replay(copy):
    def disturb(run, ev, result):
        if run.count == copy.run.count:
            (copy.root/"market.db").write_bytes(b"replaced")

    with pytest.raises(ValueError):
        stationary.replay(copy.root, LATER, disturb)
