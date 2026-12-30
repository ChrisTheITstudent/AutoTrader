"""Synthetic directory changes and mocked Win32 sharing. No session is launched."""

import ctypes
import os
import sys
from ctypes import wintypes as win
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from scripts import windows_ancestry as ancestry
from scripts.windows_forward import StopPresent, _pin

OLD = "AutoTrader-M13-Forward-v1"
ARCHIVE = "AutoTrader-M13-Checkpoint-99"
SOURCE = "AutoTrader-M13-Trial-A"
CHECKPOINT = "AutoTrader-M13-Trial-A-Checkpoint"
ROOTS = (OLD, ARCHIVE, SOURCE, CHECKPOINT)
FILES = ("RUN.lock", "ANCHOR", "ledger.db", "market.db", "depth.db")


@pytest.fixture
def copies(tmp_path, monkeypatch):
    # Real temporary files exercise stat comparisons. Mock only the Windows handle API.
    for name in ROOTS:
        folder = tmp_path/name
        folder.mkdir()
        revision = ("df318627e1a421d64ba4dbb1771986f0cb44507c" if name in (OLD, ARCHIVE)
                    else "26c969357f8e4648e994515f7a4d17db63175a21")
        (folder/"RUN.lock").write_bytes(_pin(revision))
        for item in FILES[1:]:
            (folder/item).write_bytes(b"synthetic")
    opened = {}

    def read_only(path):
        opened[path] = os.open(path, os.O_RDONLY)
        return opened[path]

    monkeypatch.setattr(ancestry, "_open", read_only)
    monkeypatch.setattr(ancestry, "_profile", lambda: tmp_path)
    monkeypatch.setattr(ancestry, "sys", SimpleNamespace(platform="win32"))
    yield opened
    for descriptor in opened.values():
        with pytest.raises(OSError):
            os.fstat(descriptor)


def test_guard_covers_all_required_handles_through_exit(tmp_path, copies):
    expected = {tmp_path/name/file for name in (SOURCE, CHECKPOINT) for file in FILES}
    expected.update(tmp_path/name/"RUN.lock" for name in (OLD, ARCHIVE))
    initial = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in expected}
    with ancestry.protect(tmp_path) as guard:
        assert set(copies) == expected
        guard()
        # The unrelated child folder must be allowed to grow.
        (tmp_path/"child").mkdir()
        guard()
        for path, fd in copies.items():
            assert os.path.samestat(path.stat(), os.fstat(fd))
            assert os.lseek(fd, 0, os.SEEK_CUR) == (path.stat().st_size
                                                    if path.name == "RUN.lock" else 0)
    with pytest.raises(ValueError):
        guard()
    assert initial == {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in expected}


@pytest.mark.parametrize("name", ROOTS)
@pytest.mark.parametrize("where", ["before", "during", "close"])
def test_ancestor_stops_are_permanent_and_never_sealed_by_child(tmp_path, copies, name, where):
    stop, pin = tmp_path/name/"STOP", tmp_path/name/"RUN.lock"
    initial = pin.read_bytes()
    assert not ancestry.stopped(tmp_path)
    if where == "before":
        stop.touch()
    with pytest.raises(StopPresent), ancestry.protect(tmp_path) as guard:
        assert where != "before"
        stop.touch()
        if where == "during":
            guard()
            pytest.fail("guard did not notice stop")
    assert ancestry.stopped(tmp_path) and stop.exists() and pin.read_bytes() == initial


@pytest.mark.parametrize("name", ROOTS)
@pytest.mark.parametrize("fault", ["sealed", "wrong", "trailing", "empty", "missing"])
def test_never_adopt_changed_or_missing_pins(tmp_path, copies, name, fault):
    path = tmp_path/name/"RUN.lock"
    if fault == "missing":
        path.unlink()
    else:
        path.write_bytes({"sealed": b"EMERGENCY\n", "wrong": _pin("a"*40), "empty": b"",
                          "trailing": path.read_bytes()+b"extra"}[fault])
    with pytest.raises((ValueError, OSError)), ancestry.protect(tmp_path):
        pytest.fail("unsafe pin accepted")


@pytest.mark.parametrize("name", [SOURCE, CHECKPOINT])
@pytest.mark.parametrize("extra", ["depth.db-journal", "ledger.db-wal", "ANCHOR.next", "extra"])
def test_no_extra_sidecar_or_staging_file(tmp_path, copies, name, extra):
    path = tmp_path/name/extra
    path.touch()
    with pytest.raises(ValueError), ancestry.protect(tmp_path):
        pytest.fail("unsafe folder accepted")
    assert not copies and path.exists()


@pytest.mark.parametrize("fault", ["hardlink", "symlink", "folder", "file", "edit", "extra"])
def test_detect_path_changes_and_retire_guard(tmp_path, copies, fault):
    root = tmp_path/CHECKPOINT
    target = root/"market.db"
    with pytest.raises(ValueError), ancestry.protect(tmp_path) as guard:
        if fault == "hardlink":
            os.link(target, tmp_path/"other")
        if fault == "symlink":
            target.unlink()
            target.symlink_to(tmp_path/SOURCE/"market.db")
        if fault == "folder":
            root.rename(tmp_path/"moved")
            root.mkdir()
        if fault == "file":
            target.rename(tmp_path/"original")
            target.write_bytes(b"synthetic")
        if fault == "edit":
            target.write_bytes(b"changed data")
        if fault == "extra":
            (root/"market.db-shm").touch()
        guard()
        pytest.fail("changed ancestor accepted")


def test_intermittent_failure_permanently_retires_guard(tmp_path, copies, monkeypatch):
    with pytest.raises(ValueError), ancestry.protect(tmp_path) as guard:
        with monkeypatch.context() as patch:
            patch.setattr(ancestry, "stopped", Mock(side_effect=PermissionError))
            with pytest.raises(PermissionError):
                guard()
        assert not ancestry.stopped(tmp_path)
        guard()
        pytest.fail("guard resumed after check failed")


@pytest.mark.parametrize("fault", ["denied", "substituted"])
def test_partial_acquisition_closes_all_handles(tmp_path, copies, monkeypatch, fault):
    hold = ancestry._open
    alternate = tmp_path/"replacement"
    alternate.write_bytes(b"synthetic")

    def wrong(path):
        if path == tmp_path/ARCHIVE/"RUN.lock":
            if fault == "denied":
                raise PermissionError
            return hold(alternate)
        return hold(path)

    monkeypatch.setattr(ancestry, "_open", wrong)
    with pytest.raises((ValueError, PermissionError)), ancestry.protect(tmp_path):
        pytest.fail("accepted incomplete or substituted handle")
    assert len(copies) >= 11


def test_stop_probe_does_not_suppress_access_failure(tmp_path, copies, monkeypatch):
    original = type(tmp_path).lstat

    def blocked(path):
        if path == tmp_path/OLD/"STOP":
            raise PermissionError
        return original(path)

    monkeypatch.setattr(type(tmp_path), "lstat", blocked)
    with pytest.raises(PermissionError):
        ancestry.stopped(tmp_path)


@pytest.mark.parametrize("fault", ["none", "empty", "replacement", "exception"])
def test_completed_claim_must_stay_in_place(tmp_path, copies, fault):
    path = tmp_path/"claim"
    path.write_bytes(b"" if fault == "empty" else b"claim data")
    if fault == "none":
        with ancestry.hold_file(path):
            assert os.path.samestat(os.fstat(copies[path]), path.stat())
        return
    error = RuntimeError if fault == "exception" else ValueError
    with pytest.raises(error), ancestry.hold_file(path):
        assert fault != "empty"
        if fault == "exception":
            raise RuntimeError
        path.rename(tmp_path/"moved")
        path.write_bytes(b"claim data")


@pytest.mark.parametrize("fault", ["ok", "error", "null", "conversion"])
def test_native_handle_contract_and_ownership(tmp_path, monkeypatch, fault):
    handle = {"error": win.HANDLE(-1).value, "null": None}.get(fault, 123)
    create, close = Mock(return_value=handle), Mock()
    kernel = SimpleNamespace(CreateFileW=create, CloseHandle=close)
    take = Mock(return_value=42, side_effect=OSError if fault == "conversion" else None)
    monkeypatch.setitem(sys.modules, "msvcrt", SimpleNamespace(open_osfhandle=take))
    monkeypatch.setattr(ancestry, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(os, "O_BINARY", 0x8000, raising=False)
    monkeypatch.setattr(os, "O_NOINHERIT", 0x0080, raising=False)
    monkeypatch.setattr(ctypes, "WinDLL", Mock(return_value=kernel), raising=False)
    path = tmp_path/"RUN.lock"
    if fault == "ok":
        assert ancestry._open(path) == 42
    else:
        with pytest.raises(OSError):
            ancestry._open(path)
    create.assert_called_once_with(str(path), 0x80000000, 1, None, 3, 0x00200000, None)
    if fault in ("ok", "conversion"):
        take.assert_called_once_with(123, os.O_RDONLY | os.O_BINARY | os.O_NOINHERIT)
    else:
        take.assert_not_called()
    assert close.call_count == int(fault == "conversion")
