"""Two cooperating processes and injected publication faults. Disposable inputs only."""

import ctypes
import ctypes.wintypes
import json
import sqlite3
import sys
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from test_forward_accounts import T, tape

from app.forward import store
from app.horizons import reader
from app.horizons.lab import Lab
from scripts import forward_paper as paper
from scripts import paper_diagnostics as diag
from scripts import windows_forward as host

PIN = "e"*40


@pytest.fixture(params=[host.TRIAL_D, host.TRIAL_E])
def journal(tmp_path, monkeypatch, request):
    root = tmp_path/request.param
    root.mkdir()
    monkeypatch.setattr(host, "stopped", lambda root: (root/"STOP").exists())
    with (root/"RUN.lock").open("x+b") as lease:
        if sys.platform == "win32":
            host._lock(lease)
        lease.write(host._pin(PIN))
        lease.flush()
        monkeypatch.setattr(host, "_lease", (root, root.stat(), lease, PIN))
        with closing(paper._FreshJournal(root, PIN, T)) as j:
            j.begin()
            yield j


def tick(j):
    j.accept(tape([100])[0], lambda _: [], lambda: None)


def test_reader_skips_replacement_then_sees_one_tick(journal, monkeypatch):
    sink = Mock()
    watch = reader.Follower(journal.root, sink, PIN)
    replace, connect = store.os.replace, reader._connect

    def pause(source, target):
        with pytest.raises(reader.Publishing):
            watch.poll(T+5000)
        assert not watch.failed and watch.seq == 0 and not sink.called
        replace(source, target)

    def check_connect(path):
        with host.publication(journal.root, PIN):
            return connect(path)

    def check_sink(*args):
        with host.publication(journal.root, PIN):
            assert journal.head == journal.anchor.read_text()

    sink.side_effect = check_sink
    monkeypatch.setattr(store.os, "replace", pause)
    monkeypatch.setattr(reader, "_connect", check_connect)
    tick(journal)
    assert watch.poll(T+5000) and watch.poll(T+5000)
    assert watch.head == journal.head and watch.seq == journal.seq
    sink.assert_called_once()


@pytest.mark.parametrize("late_acquisition", [False, True])
def test_missed_deadline_never_begins_sql(journal, monkeypatch, late_acquisition):
    statements = []
    journal.db.set_trace_callback(statements.append)
    region = host._region
    clock = [0.0]

    def late(fd, *, acquire):
        if acquire:
            clock[0] += paper.WAIT
            if not late_acquisition:
                return False
        return region(fd, acquire=acquire)

    with monkeypatch.context() as m:
        m.setattr(host, "monotonic", lambda: clock[0])
        m.setattr(host, "_region", late)
        with pytest.raises(TimeoutError) as error:
            tick(journal)
    assert diag.io_fields(error.value)["anchor_operation"] == "timeout"
    assert paper._stop_detail(error.value) == "anchor_lock/io"
    assert journal.failed and not statements and not journal.next.exists()
    with host.publication(journal.root, PIN):
        assert journal.anchor.read_text() == journal.head


@pytest.mark.parametrize("change", ["stop", "lease", "pin", "none"])
def test_recheck_after_wait(journal, monkeypatch, change):
    region = host._region
    waiting = [True]
    statements = []
    journal.db.set_trace_callback(statements.append)

    def busy_once(fd, *, acquire):
        if acquire and waiting[0]:
            waiting[0] = False
            if change == "stop":
                (journal.root/"STOP").touch()
            if change == "lease":
                monkeypatch.setattr(host, "_lease", None)
            if change == "pin":
                (journal.root/"RUN.lock").write_bytes(host._pin("a"*40))
            return False
        return region(fd, acquire=acquire)

    monkeypatch.setattr(host, "_region", busy_once)
    monkeypatch.setattr(host, "monotonic", lambda: 0.0)
    if change == "none":
        tick(journal)
        assert statements.count("BEGIN IMMEDIATE") == 1
        assert journal.seq == 3 and not journal.failed
    else:
        with pytest.raises(ValueError):
            tick(journal)
        assert journal.failed and not statements and not journal.next.exists()


def test_emergency_still_seals_and_stops(journal):
    (journal.root/"STOP").touch()
    with pytest.raises(paper.EmergencyStop):
        paper._check_stop(journal)
    assert journal.failed and not journal.active and (journal.root/"STOP").exists()
    assert journal.seq == 3 and journal.anchor.read_text() == journal.head


@pytest.mark.parametrize("code", [5, 32, 33])
def test_failed_replace_stays_unpublished_no_repair(journal, monkeypatch, capsys, code):
    old = journal.head
    exc = PermissionError(13, "PRIVATE", "PRIVATE")
    exc.winerror = code
    replace = Mock(side_effect=exc)
    monkeypatch.setattr(store.os, "replace", replace)
    monkeypatch.setattr(diag, "save", Mock())
    with pytest.raises(PermissionError) as caught:
        tick(journal)
    mode = "trial_e" if journal.root.name == host.TRIAL_E else "trial_d"
    with diag.session(mode):
        paper.report_stop(caught.value)
    output = capsys.readouterr().out
    assert "PRIVATE" not in output
    data = json.loads(next(line for line in output.splitlines() if line.startswith("{")))
    assert data["mode"] == mode
    assert data["release"] == ("M13-72" if mode == "trial_e" else "M13-71")
    assert data["stage"] == "anchor_publish" and data["reason"] == "access_denied"
    assert data["anchor_operation"] == "replace" and data["winerror"] == code
    assert data["saved_state"] == "unverified" and data["restart_authorised"] is False
    assert journal.failed and journal.anchor.read_text() == old
    assert journal.next.read_text() == journal.head != old
    with host.publication(journal.root, PIN):
        assert journal.db.execute("SELECT digest FROM events WHERE seq=3").fetchone() == (
            journal.head,)
    sink = Mock()
    with pytest.raises(reader.Publishing):
        reader.Follower(journal.root, sink, PIN).poll(T+5000)
    sink.assert_not_called()
    with pytest.raises(ValueError):
        journal.begin()
    replace.assert_called_once()


@pytest.mark.parametrize("operation", ["read", "stage", "verify", "unlock"])
def test_other_failures_also_retire_writer(journal, monkeypatch, operation):
    old = journal.head
    read = store._read
    region = host._region

    def check(path):
        if operation == "read" or operation == "verify" and journal.head != old:
            raise PermissionError(13, "private")
        return read(path)

    def lock(fd, *, acquire):
        if operation == "unlock" and not acquire:
            raise PermissionError(13, "private")
        return region(fd, acquire=acquire)

    with monkeypatch.context() as m:
        m.setattr(store, "_read", check)
        m.setattr(host, "_region", lock)
        if operation == "stage":
            m.setattr(store, "_write", Mock(side_effect=PermissionError(13, "private")))
        with pytest.raises(PermissionError) as caught:
            tick(journal)
    assert diag.io_fields(caught.value)["anchor_operation"] == operation
    assert journal.failed and not journal.db.in_transaction
    with host.publication(journal.root, PIN):
        assert (journal.anchor.read_text() == old) == (operation in ("read", "stage"))


def test_windows_region_is_distinct_and_only_lock_violation_defers(monkeypatch):
    api = SimpleNamespace(LockFile=Mock(return_value=1), UnlockFile=Mock(return_value=1))
    code = [33]
    monkeypatch.setattr(host, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setitem(sys.modules, "msvcrt", SimpleNamespace(get_osfhandle=lambda _: 999))
    monkeypatch.setattr(ctypes, "WinDLL", Mock(return_value=api), raising=False)
    monkeypatch.setattr(ctypes, "get_last_error", lambda: code[0], raising=False)
    monkeypatch.setattr(ctypes, "WinError", lambda n: OSError(n, "private"), raising=False)
    assert host._region(10, acquire=True)
    assert host._region(10, acquire=False)
    api.LockFile.assert_called_once_with(999, 257, 0, 1, 0)
    api.UnlockFile.assert_called_once_with(999, 257, 0, 1, 0)
    api.LockFile.return_value = api.UnlockFile.return_value = 0
    assert not host._region(10, acquire=True)
    with pytest.raises(OSError):
        host._region(10, acquire=False)
    for code[0] in (5, 6, 32):
        with pytest.raises(OSError):
            host._region(10, acquire=True)


def test_dashboard_waits_for_poll_when_marker_changes(journal):
    tick(journal)
    lab = Lab(journal.root, T, PIN, fixed=True)
    assert lab.advance(T+5000)
    assert lab.snapshot("Baseline", "cash", T+5000)["samples"] == 1
    journal.anchor.write_text("a"*64)
    with pytest.raises(reader.Publishing):
        lab.snapshot("Baseline", "cash", T+5000)
    with pytest.raises(ValueError):
        lab.advance(T+5000)
    assert lab.reader.failed


def test_sqlite_commit_failure_leaves_staged_evidence(journal):
    old = journal.head

    def deny_commit(action, name, *_):
        if action == sqlite3.SQLITE_TRANSACTION and name == "COMMIT":
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    journal.db.set_authorizer(deny_commit)
    with pytest.raises(sqlite3.DatabaseError) as caught:
        tick(journal)
    assert diag.io_fields(caught.value) == {"anchor_operation": "commit"}
    assert journal.failed and not journal.db.in_transaction
    assert journal.head == journal.anchor.read_text() == old
    assert journal.next.is_file() and journal.next.read_text() != old
    assert journal.db.execute("SELECT count(*) FROM events").fetchone() == (2,)
