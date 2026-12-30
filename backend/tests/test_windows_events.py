"""Simulate the local Windows event API. No host events, accounts or processes."""

import ctypes
from ctypes import wintypes as w
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import Mock, call
from xml.etree import ElementTree

import pytest

from scripts import windows_events as events

WHEN = int(datetime(2026, 1, 1, tzinfo=UTC).timestamp()) * 10**9 + 123456700
EMPTY = dict.fromkeys(("storage", "sleep_wake", "clock_change", "resource_exhaustion"))


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    native = SimpleNamespace(EvtQuery=Mock(side_effect=[1, 2, 3, 4]),
                             EvtNext=Mock(return_value=False), EvtClose=Mock(return_value=True))
    native.load = Mock(return_value=native)
    native.error = Mock(return_value=259)
    monkeypatch.setattr(events, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(ctypes, "WinDLL", native.load, raising=False)
    monkeypatch.setattr(ctypes, "get_last_error", native.error, raising=False)
    monkeypatch.setattr(ctypes, "set_last_error", Mock(), raising=False)
    return native


@pytest.mark.parametrize("delta,low", [(0, "1234567"), (1, "1234568"), (99, "1234568")])
def test_system_only_fixed_window_around_incident(
    api: SimpleNamespace, delta: int, low: str,
) -> None:
    assert events.recent_events(WHEN+delta) == dict.fromkeys(EMPTY, False)
    api.load.assert_called_once_with("wevtapi.dll", use_last_error=True, winmode=0x800)
    assert api.EvtQuery.call_count == api.EvtNext.call_count == api.EvtClose.call_count == 4
    groups = []
    for args, _ in api.EvtQuery.call_args_list:
        session, channel, document, flags = args
        assert session is None and channel == "System" and flags == 0x201
        root = ElementTree.fromstring(document)
        assert root.tag == "QueryList" and len(root) == 1 and root[0].tag == "Query"
        assert len(root[0]) > 0
        for selector in root[0]:
            assert selector.tag == "Select" and selector.attrib == {"Path": "System"}
            assert selector.text is not None
            assert selector.text.startswith(
                f"*[System[TimeCreated[@SystemTime >= '2025-12-31T23:59:00.{low}Z' and "
                "@SystemTime <= '2026-01-01T00:00:00.1234567Z'] and Provider[@Name="
            )
            assert "EventID=" in selector.text and "EventData" not in selector.text
        groups.append(document)
    assert "EventID=153" in groups[0] and "EventID=129" in groups[0] and "Ntfs" in groups[0]
    assert "Kernel-Power" in groups[1] and "Power-Troubleshooter" in groups[1]
    assert "Kernel-General" in groups[2] and "EventID=1" in groups[2]
    assert "Resource-Exhaustion-Detector" in groups[3] and "EventID=2004" in groups[3]
    for args, _ in api.EvtNext.call_args_list:
        assert args[1] == 1 and args[3:5] == (25, 0)
    assert api.EvtClose.call_args_list == [call(i) for i in range(1, 5)]


def test_hit_timeout_empty_and_denial_are_distinct(
    api: SimpleNamespace, capsys: pytest.CaptureFixture[str],
) -> None:
    def read(
        handle: int, _: int, data: ctypes.c_void_p, timeout: int, flags: int,
        count: ctypes.c_void_p,
    ) -> bool:
        if handle == 1:
            ctypes.cast(data, ctypes.POINTER(w.HANDLE))[0] = 123
            ctypes.cast(count, ctypes.POINTER(w.DWORD))[0] = 1
            return True
        if handle == 4:
            raise PermissionError("PRIVATE")
        return False

    api.EvtNext.side_effect = read
    api.error.side_effect = [1460, 259]
    result = events.recent_events(WHEN)
    assert result == dict(storage=True, sleep_wake=None, clock_change=False,
                          resource_exhaustion=None)
    assert [c.args[0].value if isinstance(c.args[0], w.HANDLE) else c.args[0]
            for c in api.EvtClose.call_args_list] == [123, 1, 2, 3, 4]
    assert capsys.readouterr() == ("", "")


def test_query_failures_do_not_suppress_later_results(api: SimpleNamespace) -> None:
    api.EvtQuery.side_effect = [None, PermissionError("PRIVATE"), 3, 4]
    api.error.side_effect = [5, 259]
    assert events.recent_events(WHEN) == {**EMPTY, "resource_exhaustion": False}
    assert api.EvtNext.call_count == 2
    assert api.EvtClose.call_args_list == [call(3), call(4)]


def test_missing_api_and_empty_success_are_unknown(api: SimpleNamespace) -> None:
    api.EvtNext.return_value = True
    assert events.recent_events(WHEN) == EMPTY
    api.error.assert_not_called()
    assert api.EvtClose.call_count == 4
    api.load.side_effect = OSError("PRIVATE")
    assert events.recent_events(WHEN) == EMPTY
    assert api.EvtQuery.call_count == 4


def test_invalid_time_or_other_platform_never_loads_library(
    api: SimpleNamespace, monkeypatch: pytest.MonkeyPatch,
) -> None:
    for timestamp in (0, -1, 10**60, True):
        assert events.recent_events(timestamp) == EMPTY
    monkeypatch.setattr(events, "sys", SimpleNamespace(platform="linux"))
    assert events.recent_events(WHEN) == EMPTY
    api.load.assert_not_called()
