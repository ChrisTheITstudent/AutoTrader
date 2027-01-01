"""Disposable synthetic paper journals. No provider, key, user profile or real lease."""

import ctypes
import ctypes.wintypes as win
import os
import sqlite3
import sys
import zlib
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from test_forward_accounts import T, tape

from app.forward import store
from app.horizons import reader
from app.paper.history import encode
from scripts.windows_forward import _pin

LATER = T+100000
PIN = "e"*40


@pytest.fixture(scope="module")
def rows():
    return tape([100]*3+[101]*4+[99]*18)


@pytest.fixture
def journal(tmp_path):
    root = tmp_path / "paper #100% records"
    root.mkdir()
    (root/"RUN.lock").write_bytes(_pin(PIN))
    with closing(store.Journal(root, PIN, T)) as j:
        j.begin()
        for name in ("depth.db", "market.db"):
            (root/name).write_bytes(b"test")
        yield j


def append(j, raw):
    j.accept(raw, lambda _: [], lambda: None)


def files(j):
    return {p.name: (p.stat().st_mtime_ns, p.read_bytes()) for p in j.root.iterdir()}


@pytest.mark.parametrize("revision", ["", "main", "A"*40, "f"*39, "b"*40+"\n"])
def test_reader_requires_an_explicit_commit(journal, revision):
    with pytest.raises(ValueError):
        reader.Follower(journal.root, Mock(), revision)


@pytest.mark.parametrize("change_lock", [False, True])
def test_verified_release_must_match_both_lock_and_start(journal, rows, change_lock):
    append(journal, rows[0])
    # With a matching lock, the internally consistent ledger still belongs to another release.
    verified = "c"*40
    if change_lock:
        (journal.root/"RUN.lock").write_bytes(_pin(verified))
    before = files(journal)
    sink = Mock()
    watch = reader.Follower(journal.root, sink, verified)
    with pytest.raises(ValueError):
        watch.poll(LATER)
    sink.assert_not_called()
    assert watch.failed and watch.seq == 0 and files(journal) == before


def test_read_only_even_if_query_only_were_disabled_and_no_missing_file_recreated(journal):
    path = journal.root/"ledger.db"
    before = files(journal)
    with closing(reader._connect(path)) as db:
        assert db.execute("PRAGMA query_only").fetchone() == (1,)
        assert db.execute("PRAGMA busy_timeout").fetchone() == (0,)
        db.execute("PRAGMA query_only=OFF")
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            db.execute("DELETE FROM events")
    with pytest.raises(sqlite3.OperationalError):
        reader._connect(journal.root/"absent.db")
    assert files(journal) == before


def test_verify_in_chunks_and_release_source_before_scoring(journal, rows, monkeypatch):
    # A real second SQLite connection must obtain an exclusive lock during analysis.
    processed = []

    def accept(run, ev, outcome):
        with closing(sqlite3.connect(journal.root/"ledger.db", timeout=0)) as independent:
            independent.execute("BEGIN EXCLUSIVE")
            independent.rollback()
        processed.append((run.count, ev.tick.slot, outcome["broken"]))

    monkeypatch.setattr(reader, "BATCH", 3)
    watch = reader.Follower(journal.root, accept, PIN)
    assert not watch.poll(LATER) and watch.active
    for raw in rows[:8]:
        append(journal, raw)
    before = files(journal)
    assert not watch.poll(LATER)
    assert not watch.poll(LATER)
    assert watch.poll(LATER) and watch.poll(LATER)
    assert watch.head == journal.head and watch.seq == journal.seq == 10
    assert processed == [(i+1, i, False) for i in range(8)]
    assert files(journal) == before
    assert [p.view({}) for p in watch.run.profiles] == [p.view({}) for p in journal.run.profiles]
    journal.pause()
    assert watch.poll(LATER) and not watch.active
    journal.close()
    with closing(store.Journal(journal.root, PIN, rows[8]["at_ms"])) as resumed:
        resumed.begin()
        append(resumed, rows[8])
        assert watch.poll(LATER) and watch.active
        assert watch.identity == journal.identity and processed[-1] == (9, 8, True)


def test_busy_or_locked_database_never_holds_a_write_open(journal, rows):
    append(journal, rows[0])
    inspect = Mock()
    watch = reader.Follower(journal.root, inspect, PIN)
    journal.db.execute("BEGIN EXCLUSIVE")
    try:
        with pytest.raises(reader.Publishing):
            watch.poll(LATER)
        assert not watch.failed and not inspect.called
    finally:
        journal.db.rollback()
    assert watch.poll(LATER)
    inspect.assert_called_once()


@pytest.mark.parametrize("marker", ["ANCHOR.next", "ledger.db-journal"])
def test_do_not_consume_recover_or_remove_staged_writes(journal, rows, marker):
    append(journal, rows[0])
    stage = journal.root/marker
    stage.write_bytes(b"partial")
    before = files(journal)
    watch = reader.Follower(journal.root, Mock(), PIN)
    with pytest.raises(reader.Publishing):
        watch.poll(LATER)
    assert not watch.failed and watch.seq == 0
    assert files(journal) == before
    stage.unlink()
    assert watch.poll(LATER) and watch.run.count == 1


def test_commit_during_a_read_causes_retry_without_double_scoring(journal, rows, monkeypatch):
    append(journal, rows[0])
    sink = Mock()
    watch = reader.Follower(journal.root, sink, PIN)
    real = reader._anchor
    anchors = []

    def raced(path):
        head = real(path)
        if not anchors:
            append(journal, rows[1])
        anchors.append(head)
        return head

    monkeypatch.setattr(reader, "_anchor", raced)
    with pytest.raises(reader.Publishing):
        watch.poll(LATER)
    assert not watch.failed and not sink.called
    assert watch.poll(LATER) and watch.poll(LATER)
    assert watch.seq == 4 and sink.call_count == 2


def test_tail_changes_during_scoring_cannot_publish_obsolete_view(journal, rows):
    append(journal, rows[0])
    observed = []

    def sink(run, ev, outcome):
        observed.append(ev.tick.slot)
        if len(observed) == 1:
            append(journal, rows[1])

    watch = reader.Follower(journal.root, sink, PIN)
    assert not watch.poll(LATER)
    assert watch.poll(LATER)
    assert observed == [0, 1]


@pytest.mark.parametrize("fault", [
    "lock", "anchor", "newline", "absent", "replaced", "stop", "emergency",
    "wal", "shm", "schema", "changed", "tail", "removed", "seq", "slot", "clock",
])
def test_untrusted_input_retires_reader_without_touching_original(journal, rows, fault):
    for raw in rows[:2]:
        append(journal, raw)
    watch = reader.Follower(journal.root, Mock(), PIN)
    now = LATER
    if fault == "lock":
        (journal.root/"RUN.lock").write_bytes(_pin("a"*40))
    if fault == "anchor":
        journal.anchor.write_bytes(b"a"*64)
    if fault == "newline":
        journal.anchor.write_bytes(journal.head.encode()+b"\n")
    if fault == "absent":
        journal.anchor.unlink()
    if fault == "replaced":
        original = journal.root/"ledger.db"
        journal.close()
        original.rename(journal.root/"old.db")
        original.write_bytes((journal.root/"old.db").read_bytes())
    if fault == "stop":
        (journal.root/"STOP").touch()
    if fault == "emergency":
        journal.emergency()
    if fault in ("wal", "shm"):
        (journal.root/("ledger.db-"+fault)).touch()
    if fault == "schema":
        journal.db.execute("CREATE TABLE injected(t int)")
    if fault == "changed":
        journal.db.execute("UPDATE events SET data=X'FF' WHERE seq=3")
    if fault == "tail":
        journal.db.execute("DELETE FROM events WHERE seq=4")
    if fault == "removed":
        journal.db.execute("DELETE FROM events WHERE seq=2")
    if fault == "seq":
        journal.db.execute("UPDATE events SET seq=5 WHERE seq=3")
    if fault == "slot":
        journal.db.execute("UPDATE events SET slot=5 WHERE seq=3")
    if fault == "clock":
        now = rows[0]["at_ms"]-1
    before = files(journal)
    with pytest.raises((ValueError, OSError)):
        watch.poll(now)
    assert watch.failed
    with pytest.raises(ValueError):
        watch.poll(LATER)
    assert files(journal) == before


@pytest.mark.parametrize("fault", ["revision", "version", "id", "restart", "result",
                                   "kind", "order", "pause", "active", "input"])
def test_structure_and_semantics_are_checked_even_with_consistent_digests(journal, rows, fault):
    for r in rows[:2]:
        append(journal, r)
    journal.pause()
    events = [store._unpack(raw) for raw, in journal.db.execute(
        "SELECT data FROM events ORDER BY seq")]
    if fault == "revision":
        events[0]["revision"] = "f"*40
    if fault == "version":
        events[0]["version"] = "different"
    if fault == "id":
        events[0]["run_id"] = "wrong"
    if fault == "restart":
        events[2]["restart"] = True
    if fault == "result":
        events[2]["result"]["profiles"]["Baseline"]["accounts"]["cash"]["point"]["equity"] = "99"
    if fault == "kind":
        events[2]["kind"] = "unknown"
    if fault == "order":
        events[2], events[3] = events[3], events[2]
    if fault == "pause":
        del events[4]["databases"]["market.db"]
    if fault == "active":
        events[1]["previous_clean"] = False
    if fault == "input":
        events[2]["input"]["rules"] = {}
    journal.db.execute("DELETE FROM events")
    head = store.ZERO
    for seq, item in enumerate(events, 1):
        payload = zlib.compress(encode(item).encode("ascii"))
        head = store._link(head, payload)
        journal.db.execute("INSERT INTO events VALUES (?,?,?,?)",
                           (seq, item.get("slot"), payload, head))
    journal.anchor.write_text(head)
    before = files(journal)
    sink = Mock()
    watch = reader.Follower(journal.root, sink, PIN)
    with pytest.raises(ValueError):
        watch.poll(LATER)
    if fault in ("result", "input", "restart"):
        sink.assert_not_called()
    assert watch.failed and files(journal) == before


@pytest.mark.parametrize("change", ["changed", "shorter"])
def test_refresh_rechecks_previous_link_and_previous_high_water_mark(journal, rows, change):
    append(journal, rows[0])
    watch = reader.Follower(journal.root, Mock(), PIN)
    assert watch.poll(LATER)
    if change == "changed":
        journal.db.execute("UPDATE events SET data=X'33' WHERE seq=3")
        append(journal, rows[1])
    else:
        journal.db.execute("DELETE FROM events WHERE seq=3")
        head = journal.db.execute("SELECT digest FROM events WHERE seq=2").fetchone()[0]
        journal.anchor.write_text(head)
    with pytest.raises(ValueError):
        watch.poll(LATER)
    assert watch.failed


@pytest.mark.parametrize("fault", ["none", "bad", "invalid", "fd", "missing"])
def test_windows_anchor_shares_delete_and_closes_the_handle(tmp_path, monkeypatch, fault):
    path = tmp_path/"ANCHOR"
    path.write_bytes(b"z"*64 if fault == "bad" else b"f"*64)
    handle = {"missing": None, "invalid": win.HANDLE(-1).value}.get(fault, 123)
    create, close = Mock(return_value=handle), Mock()
    kernel = SimpleNamespace(CreateFileW=create, CloseHandle=close)
    opened = []

    def take(value, flags):
        assert value == 123 and flags == os.O_RDONLY | os.O_BINARY
        if fault == "fd":
            raise OSError("conversion failed")
        opened.append(os.open(path, os.O_RDONLY))
        return opened[-1]

    monkeypatch.setitem(sys.modules, "msvcrt", SimpleNamespace(open_osfhandle=take))
    monkeypatch.setattr(reader, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(os, "O_BINARY", 0x8000, raising=False)
    monkeypatch.setattr(ctypes, "WinDLL", Mock(return_value=kernel), raising=False)
    monkeypatch.setattr(ctypes, "get_last_error", lambda: 5, raising=False)
    monkeypatch.setattr(ctypes, "WinError", lambda code: PermissionError(code), raising=False)
    if fault == "none":
        assert reader._anchor(path) == "f"*64
    else:
        with pytest.raises((ValueError, OSError)):
            reader._anchor(path)
    create.assert_called_once_with(str(path), 0x80000000, 7, None, 3, 0x80, None)
    if fault == "fd":
        assert close.call_count == 1
    else:
        close.assert_not_called()
    for descriptor in opened:
        with pytest.raises(OSError):
            os.fstat(descriptor)


def test_clock_sampled_after_acquiring_batch(journal, rows, monkeypatch):
    source = reader.Follower(journal.root, Mock(), PIN)
    original = source._batch
    latest = [T]

    def batch():
        append(journal, rows[0])
        latest[0] = rows[0]["at_ms"]
        return original()

    monkeypatch.setattr(source, "_batch", batch)
    assert source.poll(lambda: latest[0])
    assert source.at == latest[0] and source.run.count == 1


@pytest.mark.parametrize("name", ["ledger.db-journal", "ANCHOR.next", "ledger.db", "RUN.lock"])
def test_unlinked_marker_never_admits_a_read_or_relaxes_core_checks(
    journal, rows, name, monkeypatch,
):
    append(journal, rows[0])
    marker = name in ("ledger.db-journal", "ANCHOR.next")
    if marker:
        (journal.root/name).write_bytes(b"partial")
    sink = Mock()
    watch = reader.Follower(journal.root, sink, PIN)
    real = reader._plain

    def unlinking(path, **kwargs):
        if path.name == name:
            raise reader.ZeroLinks
        return real(path, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(reader, "_plain", unlinking)
        with pytest.raises(reader.Publishing if marker else reader.ZeroLinks):
            watch.poll(LATER)
    assert watch.failed is not marker and watch.seq == 0 and not sink.called
    if marker:
        (journal.root/name).unlink()
        assert watch.poll(LATER) and watch.run.count == sink.call_count == 1
