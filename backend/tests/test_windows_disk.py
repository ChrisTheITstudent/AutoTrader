"""No host counters, disk traffic or Windows DLLs are needed for these tests."""

import ctypes as c
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock, call

import pytest

from scripts import windows_disk as disk

MISSING = (None, None, None)
QUERY = 2**35
READ = r"\LogicalDisk(C:)\Avg. Disk sec/Read"
WRITE = r"\LogicalDisk(C:)\Avg. Disk sec/Write"
QUEUE = r"\LogicalDisk(C:)\Current Disk Queue Length"


@pytest.fixture
def windows(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    kernel = Mock()
    kernel.GetDriveTypeW.return_value = 3
    pdh = Mock()
    samples = {READ: (0, 0, 0.0064), WRITE: (0, 1, 0.0257), QUEUE: (0, 0, 135.0)}
    paths: dict[int, str] = {}

    def opening(source: None, user: int, output: Any) -> int:
        assert source is None and user == 0
        c.cast(output, c.POINTER(c.c_void_p))[0] = QUERY
        return 0

    def add(query: c.c_void_p, path: str, user: int, output: Any) -> int:
        assert query.value == QUERY and user == 0
        if path not in samples:
            return 1
        handle = QUERY+len(paths)+1
        paths[handle] = path
        c.cast(output, c.POINTER(c.c_void_p))[0] = handle
        return 0

    def format_value(handle: c.c_void_p, flags: int, kind: None, ptr: Any) -> int:
        assert handle.value is not None and flags == 0x8200 and kind is None
        result, status, number = samples[paths[handle.value]]
        output = c.cast(ptr, c.POINTER(disk._Value)).contents
        output.status, output.number = status, number
        return result

    pdh.PdhOpenQueryW.side_effect = opening
    pdh.PdhAddEnglishCounterW.side_effect = add
    pdh.PdhGetFormattedCounterValue.side_effect = format_value
    pdh.PdhCollectQueryData.return_value = 0
    load = Mock(side_effect=[kernel, pdh])
    system = SimpleNamespace(platform="win32")
    monkeypatch.setattr(disk, "sys", system)
    monkeypatch.setattr(disk, "c", SimpleNamespace(**{**vars(c), "WinDLL": load}))
    return SimpleNamespace(load=load, kernel=kernel, pdh=pdh, samples=samples, paths=paths,
                           system=system)


def test_local_query_uses_win64_layout_and_interval_baseline(windows: SimpleNamespace) -> None:
    pdh = windows.pdh
    with disk.drive_counters("c:") as read:
        assert c.sizeof(disk._Value) == 16 and disk._Value.number.offset == 8
        assert windows.load.call_args_list == [
            call("kernel32.dll", winmode=0x800), call("pdh.dll", winmode=0x800),
        ]
        windows.kernel.GetDriveTypeW.assert_called_once_with("C:\\")
        assert pdh.PdhOpenQueryW.argtypes == (c.c_wchar_p, c.c_size_t, c.POINTER(c.c_void_p))
        assert pdh.PdhAddEnglishCounterW.argtypes[0] is c.c_void_p
        assert list(windows.paths.values()) == [READ, WRITE, QUEUE]
        pdh.PdhCollectQueryData.assert_not_called()
        assert read() == (None, None, 135)
        assert read() == (6, 26, 135)
        windows.samples[READ] = (0, 0, 0)
        windows.samples[QUEUE] = (0, 1, 0)
        assert read() == (0, 26, 0)
    pdh.PdhCloseQuery.assert_called_once()
    assert read() == MISSING
    assert pdh.PdhCollectQueryData.call_count == 3


@pytest.mark.parametrize("value", [
    "C", "C:/", "C:\\", "C:*", "C:\x00", "A:\n", "_Total", "É:", r"\\server\share", "",
])
def test_reject_invalid_volume_before_loading_dll(windows: SimpleNamespace, value: str) -> None:
    with disk.drive_counters(value) as read:
        assert read() == MISSING
    windows.load.assert_not_called()


@pytest.mark.parametrize("kind", [0, 1, 2, 4, 5, 6])
def test_skip_unavailable_and_nonfixed_drives(windows: SimpleNamespace, kind: int) -> None:
    windows.kernel.GetDriveTypeW.return_value = kind
    with disk.drive_counters("C:") as read:
        assert read() == MISSING
    windows.load.assert_called_once_with("kernel32.dll", winmode=0x800)


@pytest.mark.parametrize("outlier", [-1.0, float("nan"), float("inf"), 999999.0])
def test_outliers_are_omitted(windows: SimpleNamespace, outlier: float) -> None:
    windows.samples[READ] = windows.samples[QUEUE] = (0, 0, outlier)
    with disk.drive_counters("C:") as read:
        assert read() == MISSING
        assert read() == (None, 26, None)


def test_invalid_and_missing_individual_counters(windows: SimpleNamespace) -> None:
    del windows.samples[WRITE]
    with disk.drive_counters("C:") as read:
        assert read() == (None, None, 135)
        assert read() == (6, None, 135)
        windows.samples[QUEUE] = (0, 0, 3.4)
        windows.samples[READ] = (0, 0xC0000BC6, 0.05)
        assert read() == MISSING
        windows.samples[READ] = (1, 0, 0.06)
        assert read() == MISSING


def test_failed_collection_resets_baseline(windows: SimpleNamespace) -> None:
    windows.pdh.PdhCollectQueryData.side_effect = [0, 1, 0, OSError("private"), 0, 0]
    with disk.drive_counters("C:") as read:
        assert [read() for _ in range(6)] == [
            (None, None, 135), MISSING, (None, None, 135), MISSING, (None, None, 135), (6, 26, 135),
        ]


@pytest.mark.parametrize("fault", ["linux", "dll", "open", "add", "missing", "format"])
def test_unavailable_data_is_silent(
    fault: str, windows: SimpleNamespace, capsys: pytest.CaptureFixture[str],
) -> None:
    if fault == "linux":
        windows.system.platform = "linux"
    elif fault == "dll":
        windows.load.side_effect = OSError("private")
    elif fault == "open":
        windows.pdh.PdhOpenQueryW.side_effect = [1]
    elif fault == "add":
        windows.pdh.PdhAddEnglishCounterW.side_effect = OSError("private")
    elif fault == "missing":
        windows.samples.clear()
    else:
        windows.pdh.PdhGetFormattedCounterValue.side_effect = OSError("private")
    with disk.drive_counters("C:") as read:
        assert read() == read() == MISSING
    if fault in {"add", "missing", "format"}:
        windows.pdh.PdhCloseQuery.assert_called_once()
    else:
        windows.pdh.PdhCloseQuery.assert_not_called()
    assert capsys.readouterr() == ("", "")


def test_close_error_cannot_mask_stop(windows: SimpleNamespace) -> None:
    windows.pdh.PdhCloseQuery.side_effect = OSError("private")
    with pytest.raises(RuntimeError, match="stop"), disk.drive_counters("C:") as read:
        assert read() == (None, None, 135)
        raise RuntimeError("stop")
    windows.pdh.PdhCloseQuery.assert_called_once()
