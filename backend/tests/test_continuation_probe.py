"""Real disposable SQLAlchemy pools with a simulated Windows sharing boundary."""

import ctypes
import os
import sqlite3
from ctypes import wintypes as win
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.forward.provider_gate import ProviderGate
from scripts import continuation_probe as probe
from scripts import windows_ancestry


@pytest.fixture
def native(tmp_path, monkeypatch):
    for module in (probe, windows_ancestry):
        monkeypatch.setattr(module, "_profile", lambda: tmp_path)
        monkeypatch.setattr(module, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(windows_ancestry, "_open", lambda p: os.open(p, os.O_RDONLY))
    create = Mock(return_value=win.HANDLE(-1).value)
    kernel = SimpleNamespace(CreateFileW=create, CloseHandle=Mock())
    monkeypatch.setattr(ctypes, "WinDLL", Mock(return_value=kernel), raising=False)
    monkeypatch.setattr(ctypes, "get_last_error", lambda: 32, raising=False)
    return kernel


def test_commit_rollback_and_native_sharing_contract(tmp_path, native, monkeypatch):
    marker = tmp_path/"preserve"
    marker.write_bytes(b"untouched")
    scans = []
    files = probe.host._files

    def inspect(root, *, live_root):
        assert root.parent == tmp_path and root.name.startswith("M13-Probe-")
        assert os.path.samestat(root.stat(), live_root)
        scans.append(root)
        return files(root, live_root=live_root)

    monkeypatch.setattr(probe.host, "_files", inspect)
    probe.verify_platform(tmp_path)
    root, = scans
    assert [call.args for call in native.CreateFileW.call_args_list] == [
        (str(root/name), access, 7, None, 3, 0x00200000, None)
        for name in ("market.db", "depth.db") for access in (0x40000000, 0x10000)
    ]
    native.CloseHandle.assert_not_called()
    assert list(tmp_path.iterdir()) == [marker] and marker.read_bytes() == b"untouched"


@pytest.mark.parametrize("fault", ["write", "rename", "other", "null", "unbound", "read"])
def test_fail_closed_and_clean_only_scratch_files(tmp_path, native, monkeypatch, fault):
    if fault in ("write", "rename"):
        native.CreateFileW.side_effect = [9] if fault == "write" else [win.HANDLE(-1).value, 9]
    if fault == "other":
        monkeypatch.setattr(ctypes, "get_last_error", lambda: 5)
    if fault == "null":
        native.CreateFileW.return_value = None
    if fault == "unbound":
        monkeypatch.setattr(probe, "_bind_providers", lambda *_: ProviderGate())
    if fault == "read":
        monkeypatch.setattr(sqlite3, "connect", Mock(side_effect=sqlite3.OperationalError))
    with pytest.raises((ValueError, sqlite3.OperationalError)):
        probe.verify_platform(tmp_path)
    assert native.CloseHandle.call_count == int(fault in ("write", "rename"))
    assert not list(tmp_path.iterdir())


def test_collision_never_adopts_existing_directory(tmp_path, native, monkeypatch):
    monkeypatch.setattr(probe.secrets, "token_hex", lambda _: "a"*32)
    folder = tmp_path/("M13-Probe-"+"a"*32)
    folder.mkdir()
    file = folder/"market.db"
    file.write_bytes(b"prior")
    with pytest.raises(FileExistsError):
        probe.verify_platform(tmp_path)
    assert list(folder.iterdir()) == [file] and file.read_bytes() == b"prior"


def test_unexpected_files_are_never_cleaned_up(tmp_path, native, monkeypatch):
    def interfere(root, original):
        (root/"other").write_bytes(b"keep")
        raise ValueError

    monkeypatch.setattr(probe, "_transactions", interfere)
    with pytest.raises(OSError):
        probe.verify_platform(tmp_path)
    remaining, = tmp_path.iterdir()
    assert (remaining/"other").read_bytes() == b"keep"
