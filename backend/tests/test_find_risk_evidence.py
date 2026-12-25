"""Offline filename discovery. Never parse a recording or infer its source."""

import ctypes
import json
import os
import stat
import subprocess
import sys
from types import SimpleNamespace

import pytest

from scripts import find_risk_evidence as finder

LOOSE = ("decisions.json", "BTCUSDT.atmarket", "ETHUSDT.atmarket")
SAVED = ("manifest.json", "decisions.json", "segment-000000.atmarket", "segment-000001.atmarket")


def make(folder, *names):
    folder.mkdir(parents=True)
    for name in names:
        (folder / name).write_bytes(b"PRIVATE invalid contents")
    return folder


def invoke(monkeypatch, capsys, *args, code=0):
    monkeypatch.setattr(sys, "argv", ["PRIVATE", *map(str, args)])
    assert finder.main() == code
    captured = capsys.readouterr()
    assert not captured.err
    if "--show-paths" not in args:
        assert "PRIVATE" not in captured.out
    return json.loads(captured.out)


def test_isolated_script_no_project_imports_or_writes(tmp_path):
    run = make(tmp_path / "PRIVATE", *SAVED)
    result = subprocess.run(
        [sys.executable, "-I", "-B", finder.__file__, str(tmp_path)], cwd=tmp_path,
        capture_output=True, text=True, check=True, timeout=10,
    )
    assert not result.stderr and "PRIVATE" not in result.stdout
    assert json.loads(result.stdout)["results"] == [{"id": "C001", "kind": "saved_candidate"}]
    assert list(tmp_path.iterdir()) == [run]
    assert {p.name for p in run.iterdir()} == set(SAVED)
    assert all(p.read_bytes() == b"PRIVATE invalid contents" for p in run.iterdir())


def test_defaults_scan_only_checkout_evidence_and_selected_local_folders(
    tmp_path, monkeypatch, capsys
):
    base = tmp_path / "PRIVATE" / "backend"
    monkeypatch.setattr(finder, "__file__", str(base / "scripts" / "finder.py"))
    local = tmp_path / "PRIVATE-AppData"
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    make(base / "data" / "m4-PRIVATE", *SAVED)
    make(base / "logs", "decisions.json")
    make(local / "AutoTraderCopy" / "backend" / "data", *LOOSE)
    make(local / "M3-hour-PRIVATE" / "backend" / "logs", "hour-summary.json")
    make(local / "M4-PRIVATE", "decisions.json", "btcusdt-2.atmarket", "ethusdt-1.atmarket")
    make(local / "unrelated" / "backend" / "logs", *SAVED)
    make(local / "AutoTraderCopy" / ".venv", *SAVED)
    make(base / "other", *SAVED)
    with monkeypatch.context() as guard:
        def forbidden(*args, **kwargs):
            pytest.fail("discovery opened a file")

        for name in ("builtins.open", "io.open", "os.open"):
            guard.setattr(name, forbidden)
        report = invoke(monkeypatch, capsys)
    assert report["scope"] == "filenames_only"
    assert report["counts"] == {
        "saved_candidate": 1, "loose_candidate": 2, "partial": 1, "older_summary": 1,
    }
    assert all(set(row) == {"id", "kind"} for row in report["results"])
    explicit = invoke(monkeypatch, capsys, base / "logs", "--show-paths")
    assert explicit["results"] == [
        {"id": "C001", "kind": "partial", "path": str(base / "logs")}
    ]


def test_no_join_across_folders_or_double_counting(tmp_path, monkeypatch, capsys):
    first = make(tmp_path / "PRIVATE-a", *LOOSE[:2])
    make(tmp_path / "PRIVATE-b", LOOSE[-1])
    make(tmp_path / "PRIVATE-c", *SAVED, "manifest.pending")
    make(tmp_path / "PRIVATE-d", *SAVED[:-1])
    make(tmp_path / "PRIVATE-e", "owner-summary.json")
    report = invoke(monkeypatch, capsys, first, tmp_path, first)
    assert [row["kind"] for row in report["results"]] == ["partial"] * 4 + ["older_summary"]
    assert report["folders_scanned"] == 6


def test_links_in_ancestors_and_files_are_never_followed(tmp_path, monkeypatch, capsys):
    outside = make(tmp_path / "PRIVATE-outside" / "nested", *SAVED)
    root = make(tmp_path / "PRIVATE-inside", "BTCUSDT.atmarket", "ETHUSDT.atmarket")
    try:
        (root / "link").symlink_to(outside.parent, target_is_directory=True)
        (root / "decisions.json").symlink_to(outside / "decisions.json")
    except OSError:
        pytest.skip("symlink creation unavailable")
    result = invoke(monkeypatch, capsys, root)
    assert result["counts"]["partial"] == 1 and result["skipped_links_or_mounts"] == 2
    refused = invoke(monkeypatch, capsys, root / "link" / "nested", code=1)
    assert not refused["results"] and refused["inaccessible_or_refused"] == 1


def test_reparse_points_and_network_roots_do_not_reach_scandir(tmp_path, monkeypatch, capsys):
    junction = SimpleNamespace(
        st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT, st_mode=stat.S_IFDIR
    )
    assert finder._linked(junction)
    monkeypatch.setattr(os, "scandir", lambda *_: pytest.fail("unsafe directory scan"))
    assert not invoke(monkeypatch, capsys, "//PRIVATE/share", tmp_path.anchor, code=1)["results"]
    with monkeypatch.context() as patch:
        patch.setattr(sys, "platform", "win32")
        kernel = SimpleNamespace(GetDriveTypeW=lambda _: 4)
        patch.setattr(ctypes, "windll", SimpleNamespace(kernel32=kernel), raising=False)
        assert not finder._local(tmp_path)


@pytest.mark.parametrize("bound", ["MAX_ENTRIES", "MAX_FOLDERS", "MAX_DEPTH"])
def test_limits_are_reported(tmp_path, monkeypatch, capsys, bound):
    make(tmp_path / "PRIVATE" / "nested", *SAVED)
    monkeypatch.setattr(finder, bound, 1)
    report = invoke(monkeypatch, capsys, tmp_path, code=1)
    assert report["truncated"] and report["results"] == []


def test_unreadable_and_missing_paths_do_not_leak(tmp_path, monkeypatch, capsys):
    def denied(path):
        raise PermissionError(str(path))

    monkeypatch.setattr(os, "scandir", denied)
    report = invoke(monkeypatch, capsys, tmp_path, tmp_path / "PRIVATE", code=1)
    assert report["inaccessible_or_refused"] == 2
    assert report["folders_scanned"] == 0 and report["results"] == []


def test_path_disclosure_requires_exact_flag(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["PRIVATE", "--show", "PRIVATE"])
    with pytest.raises(SystemExit) as exc:
        finder.main()
    assert exc.value.code == 2 and "PRIVATE" not in capsys.readouterr().err
