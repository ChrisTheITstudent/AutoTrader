"""Exercise the local Windows report with synthetic clocks, counters and System events."""

import ctypes
import json
from contextlib import nullcontext
from pathlib import PureWindowsPath
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.forward import provider_gate as pools
from scripts import forward_paper as paper
from scripts import paper_diagnostics as diag
from scripts import windows_forward as host
from scripts import windows_health as pc

S = 10**9
STAMP = 1_700_000_000*S


def row(sec, cpu=None, ram=6000, free=80000, io=(2, 4, 0), shift=0):
    return pc._Reading(sec*S, STAMP+sec*S+shift, cpu, ram, free, *io)


def test_window_has_two_distinct_time_scales_and_no_shutdown_noise():
    rows = [
        row(9, ram=1, free=1, io=(9999,)*3),
        row(10, (100, 20, 10)), row(11, (200, 20, 80), 400, 500, (7, 1000, 10)),
        row(35, (2600, 1450, 320)), row(37, (2800, 1600, 360), io=(4, 30, 5), shift=S),
        row(39, (3000, 1760, 390), shift=S),
        row(41, ram=1, free=1, io=(9999,)*3),
    ]
    assert pc._summary(rows, 40*S, STAMP+43*S) == {
        "window_s": 30, "samples": 5, "last_age_ms": 1000, "cpu_peak_pct": 100,
        "app_cpu_peak_pct": 70, "ram_free_min_mib": 400, "disk_free_min_mib": 500,
        "disk_read_peak_ms": 7, "disk_write_peak_ms": 1000, "disk_queue_peak": 10,
        "sample_gap_max_ms": 24000, "clock_shift_max_ms": 2000, "cpu_peak_5s_pct": 25,
        "app_cpu_peak_5s_pct": 20, "disk_read_peak_5s_ms": 4, "disk_write_peak_5s_ms": 30,
        "disk_queue_peak_5s": 5,
    }


def test_latency_pair_must_fit_inside_each_window():
    rows = [row(1), row(11, io=(500, 600, 8)), row(37, io=(20, 30, 4))]
    data = pc._summary(rows, 40*S, STAMP+40*S)
    assert (data["disk_read_peak_ms"], data["disk_write_peak_ms"]) == (20, 30)
    assert data["disk_write_peak_5s_ms"] is data["disk_read_peak_5s_ms"] is None
    assert data["disk_queue_peak_5s"] == 4


def test_missing_and_invalid_values_are_unknown():
    data = pc._summary([row(0)], 40*S, STAMP)
    assert data.pop("samples") == 0 and data.pop("window_s") == 30
    assert set(data.values()) == {None}
    rows = [row(i, (10, 10, 10), "PRIVATE", -9, (True, 2**100, "PRIVATE")) for i in (1, 1, 2)]
    data = pc._summary(rows, 2*S, STAMP+2*S)
    assert data["cpu_peak_pct"] is data["app_cpu_peak_pct"] is data["ram_free_min_mib"] is None
    assert data["disk_free_min_mib"] is data["disk_queue_peak"] is None
    assert data["disk_read_peak_ms"] is data["disk_write_peak_5s_ms"] is None
    assert "PRIVATE" not in json.dumps(data)


def test_windows_calls_use_physical_available_memory_and_include_idle(monkeypatch):
    def times(idle, kernel, user):
        idle._obj.value, kernel._obj.value, user._obj.value = 100, 200, 40
        return 1

    def memory(info):
        assert info._obj.length == ctypes.sizeof(pc._Memory) == 64
        info._obj.sizes[:2] = (8000*1024**2, 501*1024**2+11)
        return 1

    kernel = SimpleNamespace(GetSystemTimes=Mock(side_effect=times),
                             GlobalMemoryStatusEx=Mock(side_effect=memory))
    library = Mock(return_value=kernel)
    monkeypatch.setattr(pc, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(ctypes, "WinDLL", library, raising=False)
    monkeypatch.setattr(pc, "process_time_ns", lambda: 5034)
    read = pc._system()
    library.assert_called_once_with("kernel32.dll", winmode=0x800)
    assert read() == ((240, 100, 50), 501)
    kernel.GetSystemTimes.side_effect = lambda *_: 0
    kernel.GlobalMemoryStatusEx.side_effect = lambda *_: 0
    assert read() == (None, None)


def test_sampler_is_bounded_and_closes_even_without_disk_access(monkeypatch):
    monitor = pc.Monitor("C:")
    monkeypatch.setattr(pc, "_system", lambda: lambda: (None, 543))
    monkeypatch.setattr(pc, "drive_counters", lambda drive: nullcontext(lambda: (1, 3, 5)))
    monkeypatch.setattr(pc.shutil, "disk_usage", Mock(side_effect=OSError("PRIVATE")))
    calls = []

    def wait(seconds):
        calls.append(seconds)
        if len(calls) == 200:
            monitor.stop()

    monkeypatch.setattr(monitor._end, "wait", wait)
    monitor.start()
    monitor._worker.join(timeout=2)
    assert not monitor._worker.is_alive() and len(calls) == 200
    assert 0.25 <= min(calls) <= max(calls) <= 1
    assert len(monitor._rows) == 64
    assert all(r.free is None and r.ram == 543 and r.write_ms == 3 for r in monitor._rows)
    with pytest.raises(ValueError):
        pc.Monitor(r"\\remote\PRIVATE")


def test_event_query_has_a_hard_join_budget_and_cannot_leak(monkeypatch):
    release, entered = Event(), Event()

    def wait(_):
        entered.set()
        release.wait(4)
        return {"storage": True}

    monkeypatch.setattr(pc, "recent_events", wait)
    try:
        assert pc._events(STAMP) == dict.fromkeys(pc._EVENT_NAMES)
        assert entered.is_set()
    finally:
        release.set()
    monkeypatch.setattr(pc, "recent_events", lambda _: {
        "storage": False, "sleep_wake": "PRIVATE", "clock_change": 1,
        "resource_exhaustion": True, "PRIVATE": True,
    })
    assert pc._events(STAMP) == {"storage": False, "sleep_wake": None,
                                 "clock_change": None, "resource_exhaustion": True}


@pytest.mark.parametrize("mode,path", [
    ("trial_c", host.TRIAL_C), ("trial_d", host.TRIAL_D), ("trial_e", host.TRIAL_E),
])
def test_one_line_report_uses_first_gate_fault_and_no_identifiers(monkeypatch, capsys, mode, path):
    root = PureWindowsPath("C:/PRIVATE")/path
    monitor = pc.Monitor("C:")
    monitor._rows.extend([row(37, (100, 10, 5)), row(38, (200, 20, 10)), row(43, ram=1)])
    monkeypatch.setattr(monitor, "start", Mock())
    monkeypatch.setattr(diag, "Monitor", Mock(return_value=monitor))
    monkeypatch.setattr(diag, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(diag, "monotonic_ns", Mock(side_effect=[S, 42*S, 49*S]))
    monkeypatch.setattr(diag, "time_ns", lambda: STAMP+42*S)
    flushed = []
    monkeypatch.setattr(diag, "save", Mock(side_effect=lambda _: flushed.append(
        capsys.readouterr().out)))
    monkeypatch.setattr(pc, "recent_events", Mock(return_value={"storage": True}))
    monkeypatch.setattr(pools, "monotonic_ns", lambda: 40*S)
    monkeypatch.setattr(pools, "time_ns", lambda: STAMP+40*S)
    monkeypatch.setattr(host, "_lease", (root, object(), object(), "PRIVATE"))
    with diag.session(mode):
        diag.start_pc(root)
        diag.start_pc(root)
        diag.Monitor.assert_called_once_with("C:")
        monitor.start.assert_called_once()
        gate = pools.ProviderGate()
        diag.current.get().gate = gate
        gate.detach(None, None)
        diag.note_failure()
        assert monitor._end.is_set()
        paper.report_stop(paper.PublicFeedError("PRIVATE"))
    pc.recent_events.assert_called_once_with(STAMP+40*S)
    text, = flushed
    assert not capsys.readouterr().out
    assert "Windows logged a storage event" in text
    assert "Peak system CPU in the last 5 seconds was 90%" in text
    assert "PRIVATE" not in text and str(STAMP) not in text and "C:" not in text
    line, = [s for s in text.splitlines() if s.startswith("{")]
    report = json.loads(line)
    assert line == text.splitlines()[-1]
    assert report["gate"] == "detached" and report["reason"] == "public_feed"
    assert report["report_delay_ms"] == 9000
    assert report["pc"]["ram_free_min_mib"] == 6000
    assert report["pc"]["samples"] == 2 and report["pc"]["cpu_peak_pct"] == 90
    assert report["pc"]["events_60s"]["storage"] is True
    assert report["pc"]["events_60s"]["sleep_wake"] is None
    assert not report["restart_authorised"] and report["saved_state"] == "unverified"
    assert len(diag.save.call_args.args[0].encode("ascii")) < 3072


@pytest.mark.parametrize("case", ["no_lease", "old_trial", "wrong_folder", "start", "report"])
def test_optional_monitor_never_blocks_or_masks_stop(case, monkeypatch, capsys):
    root = PureWindowsPath("C:/PRIVATE")/host.TRIAL_C
    mock = Mock()
    if case == "start":
        mock.start.side_effect = OSError("PRIVATE")
    mock.stop.side_effect = mock.report.side_effect = RuntimeError("PRIVATE")
    monkeypatch.setattr(diag, "Monitor", Mock(return_value=mock))
    monkeypatch.setattr(diag, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(diag, "save", Mock(return_value=False))
    monkeypatch.setattr(host, "_lease", None if case == "no_lease" else (root, None, None, ""))
    with diag.session("trial_b" if case == "old_trial" else "trial_c"):
        diag.start_pc(root.parent if case == "wrong_folder" else root)
        paper.report_stop(paper.EmergencyStop("PRIVATE"))
    assert mock.start.called == (case in {"start", "report"})
    text = capsys.readouterr().out
    assert "PRIVATE" not in text
    data = json.loads(text.splitlines()[-1])
    assert data["reason"] == "emergency_stop" and data.get("pc") is None
    assert not data["restart_authorised"]


@pytest.mark.parametrize("mode,release", [("trial_d", "M13-71"), ("trial_e", "M13-72")])
def test_paired_timing_distinguishes_incident_report_and_publication(monkeypatch, mode, release):
    monkeypatch.setattr(diag, "monotonic_ns", Mock(side_effect=[S, 20*S, 24*S, 30*S]))
    monkeypatch.setattr(diag, "time_ns", lambda: 24*S)
    with diag.session(mode):
        state = diag.current.get()
        state.observed(8)
        state.busy_slots = 3
        state.skipped_after_capture = 1
        diag.note_failure()
        raw = diag.render("guard/provider_busy", "before_publish", None, [])
    report = json.loads(raw.splitlines()[-1])
    assert report["incident_aest"] == "1970-01-01T10:00:24+10:00"
    assert report["incident_elapsed_ms"] == 23000 and report["report_delay_ms"] == 6000
    assert report["last_publish_to_incident_ms"] == 4000 and report["publication_age_ms"] == 10000
    assert report["skipped_after_capture"] == 1 and report["busy_slots"] == 3
    assert report["release"] == release and not report["restart_authorised"]


@pytest.mark.parametrize("mode,folder", [("trial_d", host.TRIAL_E), ("trial_e", host.TRIAL_D)])
def test_monitor_rejects_crossed_paired_lease(monkeypatch, mode, folder):
    root = PureWindowsPath("C:/PRIVATE")/folder
    monkeypatch.setattr(host, "_lease", (root, None, None, ""))
    monkeypatch.setattr(diag, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(diag, "Monitor", Mock())
    with diag.session(mode):
        diag.start_pc(root)
    diag.Monitor.assert_not_called()
