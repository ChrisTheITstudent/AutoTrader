"""Optional, local Windows measurements. No paths, identifiers or event text in reports."""

import ctypes
import shutil
import sys
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from threading import Event, Thread
from time import monotonic_ns, process_time_ns, time_ns

from scripts.windows_disk import drive_counters
from scripts.windows_events import recent_events

_MS = 1_000_000
_SECOND = 1_000 * _MS
_WINDOW = 30
_EVENT_NAMES = ("storage", "sleep_wake", "clock_change", "resource_exhaustion")


class _Memory(ctypes.Structure):
    # MEMORYSTATUSEX. The seven 64-bit values start with total and available physical RAM.
    _fields_ = [("length", ctypes.c_uint32), ("load", ctypes.c_uint32),
                ("sizes", ctypes.c_uint64 * 7)]


@dataclass(frozen=True, slots=True)
class _Reading:
    at: int
    wall: int
    cpu: tuple[int, int, int] | None
    ram: int | None
    free: int | None
    read_ms: int | None
    write_ms: int | None
    queue: int | None


def _system() -> Callable[[], tuple[tuple[int, int, int] | None, int | None]]:
    if sys.platform != "win32":
        raise OSError
    kernel = ctypes.WinDLL("kernel32.dll", winmode=0x800)
    times = kernel.GetSystemTimes
    times.argtypes = [ctypes.POINTER(ctypes.c_uint64)] * 3
    times.restype = ctypes.c_int
    memory = kernel.GlobalMemoryStatusEx
    memory.argtypes = [ctypes.POINTER(_Memory)]
    memory.restype = ctypes.c_int

    def read() -> tuple[tuple[int, int, int] | None, int | None]:
        idle, system, user = (ctypes.c_uint64() for _ in range(3))
        cpu = None
        if times(ctypes.byref(idle), ctypes.byref(system), ctypes.byref(user)):
            # Kernel time includes idle. All three counters use 100 ns units.
            cpu = system.value + user.value, idle.value, process_time_ns() // 100
        info = _Memory()
        info.length = ctypes.sizeof(info)
        ram = info.sizes[1] // (1024**2) if memory(ctypes.byref(info)) else None
        return cpu, ram

    return read


def _safe(value: object, maximum: int = 10**9) -> int | None:
    return value if type(value) is int and 0 <= value <= maximum else None


def _summary(rows: list[_Reading], incident: int, wall: int) -> dict[str, int | None]:
    # Never use samples taken while cancelling workers to describe the earlier fault.
    window = [row for row in rows if 0 <= incident-row.at <= _WINDOW*_SECOND]
    total: list[int] = []
    app: list[int] = []
    recent_cpu: list[int] = []
    recent_app: list[int] = []
    gaps: list[int] = []
    jumps: list[int] = []
    for a, b in zip(window, window[1:], strict=False):
        elapsed = b.at-a.at
        if elapsed <= 0:
            continue
        gaps.append(elapsed // _MS)
        jumps.append(abs(b.wall-a.wall-elapsed) // _MS)
        if a.cpu and b.cpu:
            ticks, idle, process = (y-x for x, y in zip(a.cpu, b.cpu, strict=True))
            if ticks > 0 and 0 <= idle <= ticks:
                total.append(round(100*(ticks-idle)/ticks))
                if incident-a.at <= 5*_SECOND:
                    recent_cpu.append(total[-1])
                if 0 <= process <= ticks:
                    app.append(round(100*process/ticks))
                    if incident-a.at <= 5*_SECOND:
                        recent_app.append(app[-1])

    def numbers(name: str, seconds: int = _WINDOW) -> list[int]:
        subset = [row for row in window if incident-row.at <= seconds*_SECOND]
        # Latencies average the interval since the previous collection. Do not
        # attribute a long interval crossing the window boundary to its end.
        if name in ("read_ms", "write_ms"):
            subset = subset[1:]
        return [v for row in subset if (v := _safe(getattr(row, name))) is not None]

    age = _safe((incident-window[-1].at)//_MS) if window else None
    if window:
        last = window[-1]
        jumps.append(abs(wall-last.wall-(incident-last.at)) // _MS)
    return dict(window_s=_WINDOW, samples=len(window), last_age_ms=age,
                cpu_peak_pct=max(total, default=None), app_cpu_peak_pct=max(app, default=None),
                ram_free_min_mib=min(numbers("ram"), default=None),
                disk_free_min_mib=min(numbers("free"), default=None),
                disk_read_peak_ms=max(numbers("read_ms"), default=None),
                disk_write_peak_ms=max(numbers("write_ms"), default=None),
                disk_queue_peak=max(numbers("queue"), default=None),
                cpu_peak_5s_pct=max(recent_cpu, default=None),
                app_cpu_peak_5s_pct=max(recent_app, default=None),
                disk_read_peak_5s_ms=max(numbers("read_ms", 5), default=None),
                disk_write_peak_5s_ms=max(numbers("write_ms", 5), default=None),
                disk_queue_peak_5s=max(numbers("queue", 5), default=None),
                sample_gap_max_ms=_safe(max(gaps, default=None)),
                clock_shift_max_ms=_safe(max(jumps, default=None)))


def _events(wall: int) -> dict[str, bool | None]:
    missing: dict[str, bool | None] = dict.fromkeys(_EVENT_NAMES)
    results: list[dict[str, bool | None]] = []

    def read() -> None:
        try:
            values = recent_events(wall)
            results.append({k: v if type(v := values.get(k)) is bool else None
                            for k in _EVENT_NAMES})
        except Exception:
            return

    worker = Thread(target=read, daemon=True)
    worker.start()
    worker.join(timeout=0.3)
    return results[0] if results else missing


class Monitor:
    """Start after lease acquisition. Never block a tick on OS measurements."""

    def __init__(self, drive: str) -> None:
        if len(drive) != 2 or drive[1] != ":" or not drive[0].isascii() or not drive[0].isalpha():
            raise ValueError
        self._rows: deque[_Reading] = deque(maxlen=64)
        self._end = Event()
        self._worker = Thread(target=self._run, args=(drive,), daemon=True)

    def start(self) -> None:
        self._worker.start()

    def stop(self) -> None:
        self._end.set()

    def _run(self, drive: str) -> None:
        try:
            system = _system()
            with drive_counters(drive) as counters:
                while not self._end.is_set():
                    started = monotonic_ns()
                    read, write, queue = counters()
                    try:
                        free = shutil.disk_usage(drive+"\\").free // (1024**2)
                    except OSError:
                        free = None
                    cpu, ram = system()
                    at = monotonic_ns()
                    self._rows.append(_Reading(at, time_ns(), cpu, ram, free, read, write, queue))
                    self._end.wait(max(0.25, 1 - (at-started)/_SECOND))
        except Exception:
            # Optional metrics cannot authorise, interrupt or restart a session.
            return

    def report(self, incident: int, wall: int) -> dict[str, object]:
        self.stop()
        result: dict[str, object] = dict(_summary(list(self._rows.copy()), incident, wall))
        try:
            result["events_60s"] = _events(wall)
        except Exception:
            result["events_60s"] = dict.fromkeys(_EVENT_NAMES)
        return result
