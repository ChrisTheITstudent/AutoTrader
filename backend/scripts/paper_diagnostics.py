"""Private, bounded paper stop reports. Never read or repair a paper database."""

import json
import os
import shutil
import sqlite3
import sys
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from time import monotonic_ns, time_ns
from typing import Literal

from app.forward.provider_gate import WAIT, GateFault, ProviderGate
from scripts import windows_forward as host
from scripts.windows_health import Monitor
from scripts.windows_observer import _profile

_Mode = Literal["paper", "continuation", "trial_b", "trial_c", "trial_d", "trial_e"]
_MONITORED = {"trial_c": host.TRIAL_C, "trial_d": host.TRIAL_D, "trial_e": host.TRIAL_E}
_PAIRED_RELEASES = {"trial_d": "M13-71", "trial_e": "M13-72"}
_REASONS = {
    "provider_busy": "The program could not isolate the price databases for inspection.",
    "journal_present": "A temporary database journal remained after the connections returned.",
    "zero_links": "Windows reported a file with no remaining links.",
    "unsafe_metadata": "A file or folder failed a type or link check.",
    "unexpected_entry": "The session folder contained an unexpected entry.",
    "low_space": "The disk has too little free space.",
    "stop_present": "The program detected a permanent stop.",
    "emergency_stop": "The program detected a permanent emergency stop.",
    "clock_change": "The system clock moved outside the permitted range.",
    "public_feed": "A public price worker failed or could not close normally.",
    "dashboard_exit": "The local dashboard closed unexpectedly.",
    "market_watch_exit": "The market comparison worker stopped unexpectedly.",
    "interrupted": "The program received an interruption before it confirmed a pause.",
    "database_busy": "A database was busy or locked.",
    "database": "A database operation failed.",
    "access_denied": "The operating system denied access.",
    "io": "An input or output operation failed.",
    "validation": "The program could not verify a required condition.",
    "multiple": "Several checks failed. The first cause is uncertain.",
    "unknown": "The program could not classify this stop.",
}
_GATE = {
    "drain_timeout": "The file check waited too long for database connections to return.",
    "checkout_timeout": "A price worker waited too long for a file check to finish.",
    "duplicate_checkout": "The program saw the same connection in use twice.",
    "unknown_checkin": "A connection returned without a matching checkout.",
    "detached": "A connection left the pool while it could still write.",
    "nested_inspection": "A second file check started during an existing check.",
    "inspection_failed": "An incomplete file check blocked further database access.",
}
_ANCHOR = {
    "lock": "The program could not lock the publication check.",
    "unlock": "The program could not release the publication lock.",
    "timeout": "The publication lock was still busy at the time limit.",
    "read": "The program could not read the publication marker.",
    "stage": "The program could not prepare the next publication marker.",
    "commit": "The ledger commit reported a failure.",
    "replace": "The ledger commit returned, but the marker replacement failed.",
    "verify": "The program could not verify the replacement marker.",
}
# File-system failures only. Never include messages, filenames, paths or other OS codes.
_WINERROR = {2, 3, 5, 6, 19, 32, 33, 39, 80, 87, 112, 183, 206, 1450}
_ERRNO = {1, 2, 5, 9, 11, 13, 16, 17, 20, 21, 22, 23, 24, 28, 30, 32, 36}


def failures(exc: BaseException) -> Iterator[BaseException]:
    """Bound traversal of worker groups and chained failures, including cycles."""
    pending = [exc]
    seen: set[int] = set()
    while pending and len(seen) < 16:
        item = pending.pop()
        if id(item) in seen:
            continue
        seen.add(id(item))
        if isinstance(item, BaseExceptionGroup):
            pending.extend(reversed(item.exceptions[:16]))
        else:
            yield item
            cause = item.__cause__
            if cause is None and not item.__suppress_context__:
                cause = item.__context__
            if cause is not None:
                pending.append(cause)


def io_fields(exc: BaseException) -> dict[str, object]:
    """Report only a single, unambiguous set of file error codes."""
    operations: set[str] = set()
    codes: set[tuple[int | None, int | None]] = set()
    for item in failures(exc):
        if not isinstance(item, (OSError, sqlite3.Error)):
            continue
        operation = getattr(item, "anchor_operation", None)
        if type(operation) is str and operation in _ANCHOR:
            operations.add(operation)
        if not isinstance(item, OSError):
            continue
        win, err = getattr(item, "winerror", None), item.errno
        win = win if type(win) is int and win in _WINERROR else None
        err = err if type(err) is int and err in _ERRNO else None
        if win is not None or err is not None:
            codes.add((win, err))
    fields: dict[str, object] = {}
    if len(operations) == 1:
        fields["anchor_operation"] = operations.pop()
    if len(codes) == 1:
        win, err = codes.pop()
        fields.update(winerror=win, errno=err)
    return fields


def aest(seconds: int) -> str:
    local = datetime.fromtimestamp(seconds, timezone(timedelta(hours=10)))
    return local.isoformat(timespec="seconds")


@dataclass
class _Progress:
    mode: _Mode
    started: int
    phase: str = "startup"
    gate: ProviderGate | None = None
    published: int | None = None
    published_at: int | None = None
    busy_slots: int = 0
    skipped_after_capture: int = 0
    monitor: Monitor | None = None
    incident: tuple[int, int] | None = None

    def observed(self, count: int) -> None:
        # Only called after publication and construction of the dashboard view.
        self.published = count
        self.published_at = monotonic_ns()


current: ContextVar[_Progress | None] = ContextVar("paper_stop", default=None)


@contextmanager
def session(mode: _Mode) -> Iterator[None]:
    state = _Progress(mode, monotonic_ns())
    token = current.set(state)
    try:
        yield
    finally:
        current.reset(token)
        if state.monitor is not None:
            with suppress(Exception):
                state.monitor.stop()


def start_pc(root: Path) -> None:
    state = current.get()
    if (state is None or state.mode not in _MONITORED
            or state.monitor is not None or sys.platform != "win32" or host._lease is None
            or host._lease[0] != root
            or root.name != _MONITORED[state.mode]):
        return
    with suppress(Exception):
        monitor = Monitor(root.drive)
        monitor.start()
        state.monitor = monitor


def note_failure() -> None:
    """Freeze the diagnostic window before closing the feed workers whenever possible."""
    state = current.get()
    if (state is None or state.mode not in _MONITORED
            or state.incident is not None):
        return
    state.incident = monotonic_ns(), time_ns()
    if state.gate is not None:
        first = state.gate.failed_at
        if first is not None and state.started <= first[0] <= state.incident[0]:
            state.incident = first
    if state.monitor is not None:
        with suppress(Exception):
            state.monitor.stop()


def phase(name: str) -> None:
    state = current.get()
    if state is not None and name in {
        "handoff", "ports", "probe", "archives", "lease", "session", "dashboard", "prices",
        "pause", "cleanup",
    }:
        state.phase = name


def _number(value: int | None) -> int | None:
    return value if type(value) is int and 0 <= value < 10**12 else None


def _pc_lines(summary: object) -> list[str]:
    if not isinstance(summary, dict):
        return ["Windows measurements unavailable."]
    lines = []
    cpu, write = summary.get("cpu_peak_5s_pct"), summary.get("disk_write_peak_5s_ms")
    if type(cpu) is int:
        lines.append(f"Peak system CPU in the last 5 seconds was {cpu}%.")
    if type(write) is int:
        lines.append(f"Highest average disk write time in the last 5 seconds was {write} ms.")
    flags = summary.get("events_60s")
    if isinstance(flags, dict):
        for key, name in (("storage", "storage"), ("sleep_wake", "sleep or wake"),
                          ("clock_change", "clock change"),
                          ("resource_exhaustion", "resource exhaustion")):
            if flags.get(key) is True:
                lines.append(f"Windows logged a {name} event in the previous minute.")
    return lines


def render(detail: str, point: str, fault: GateFault | None, sites: list[str],
           *, exc: BaseException | None = None) -> str:
    # detail and point come solely from the program's fixed code and type tables.
    stage, _, reason = detail.partition("/")
    if not reason:
        reason = "multiple" if stage == "multiple" else "unknown"
    state = current.get()
    now = monotonic_ns()
    data: dict[str, object] = dict(
        scope="m13_paper_stop", version=1, release="M13-67", stage=stage, reason=reason,
        point=point, sites=sites, saved_state="unverified", restart_authorised=False,
    )
    if exc is not None:
        with suppress(Exception):
            data.update(io_fields(exc))
    if state is not None:
        age = None if state.published_at is None else (now-state.published_at)//1_000_000
        data.update(mode=state.mode, phase=state.phase,
                    elapsed_ms=_number((now-state.started)//1_000_000),
                    last_published=_number(state.published), publication_age_ms=_number(age))
        # A worker failure may have been wrapped during shutdown.
        if state.gate is not None and state.gate.fault is not None:
            fault = state.gate.fault
        if state.mode in _PAIRED_RELEASES:
            data.update(release=_PAIRED_RELEASES[state.mode],
                        skipped_after_capture=_number(state.skipped_after_capture))
            if state.incident is not None:
                tick, wall = state.incident
                data["incident_elapsed_ms"] = _number((tick-state.started)//1_000_000)
                if state.published_at is not None:
                    data["last_publish_to_incident_ms"] = _number(
                        (tick-state.published_at)//1_000_000)
                with suppress(Exception):
                    data["incident_aest"] = aest(wall//10**9)
        if state.mode in _MONITORED:
            data["busy_slots"] = _number(state.busy_slots)
            data["pc"] = None
            if state.incident is not None:
                data["report_delay_ms"] = _number((now-state.incident[0])//1_000_000)
                if state.monitor is not None:
                    with suppress(Exception):
                        data["pc"] = state.monitor.report(*state.incident)
    lines = [_REASONS[reason]]
    operation = data.get("anchor_operation")
    if isinstance(operation, str):
        lines.append(_ANCHOR[operation])
    if (type(fault) is GateFault and type(fault.reason) is str and fault.reason in _GATE):
        blocked = fault.blocked_store
        data.update(gate=fault.reason, active=_number(fault.active),
                    market_active=_number(fault.market_active),
                    depth_active=_number(fault.depth_active), oldest_ms=_number(fault.oldest_ms),
                    blocked_store=blocked if type(blocked) is str and
                    blocked in ("market", "depth") else None,
                    waited_ms=_number(fault.waited_ms), limit_ms=round(WAIT*1000))
        for store, marker, age_ms in (
            ("market", fault.market_phase, fault.market_oldest_ms),
            ("depth", fault.depth_phase, fault.depth_oldest_ms),
        ):
            if type(marker) is str and marker in ("execute", "commit", "rollback", "other"):
                data[store+"_phase"] = marker
                data[store+"_oldest_ms"] = _number(age_ms)
        lines.append(_GATE[fault.reason])
    if "pc" in data:
        lines.extend(_pc_lines(data["pc"]))
    lines.extend([
        "Saved progress needs verification. Keep all files. Never clear a stop. Do not retry.",
        "Copy only the following JSON line for troubleshooting.",
        json.dumps(data, separators=(",", ":")),
    ])
    return "\n".join(lines)


def save(body: str) -> bool:
    """One new sibling of the run directory after verified lease acquisition only."""
    lease = host._lease
    if lease is None:
        return False
    root, original, _, _ = lease
    base = _profile()
    if (root.parent != base or root.name not in (host.STATE, host.LINKED, *host.TRIALS.values())
            or not os.path.samestat(original, host._plain(root, directory=True))
            or shutil.disk_usage(base).free < host.FREE + 65536):
        return False
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S-%fZ")
    path = base/f"AutoTrader-M13-Stop-{stamp}.txt"
    raw = (body+"\n").encode("ascii")
    if len(raw) > 3072:
        return False
    with path.open("xb") as file:
        if file.write(raw) != len(raw):
            return False
        file.flush()
        os.fsync(file.fileno())
    return True
