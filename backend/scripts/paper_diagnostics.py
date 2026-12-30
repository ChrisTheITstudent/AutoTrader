"""Private, bounded paper stop reports. Never read or repair a paper database."""

import json
import os
import shutil
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime
from time import monotonic_ns
from typing import Literal

from app.forward.provider_gate import WAIT, GateFault, ProviderGate
from scripts import windows_forward as host
from scripts.windows_observer import _profile

_Mode = Literal["paper", "continuation", "trial_b"]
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


@dataclass
class _Progress:
    mode: _Mode
    started: int
    phase: str = "startup"
    gate: ProviderGate | None = None
    published: int | None = None
    published_at: int | None = None

    def observed(self, count: int) -> None:
        # Only called after publication and construction of the dashboard view.
        self.published = count
        self.published_at = monotonic_ns()


current: ContextVar[_Progress | None] = ContextVar("paper_stop", default=None)


@contextmanager
def session(mode: _Mode) -> Iterator[None]:
    token = current.set(_Progress(mode, monotonic_ns()))
    try:
        yield
    finally:
        current.reset(token)


def phase(name: str) -> None:
    state = current.get()
    if state is not None and name in {
        "handoff", "ports", "probe", "archives", "lease", "session", "dashboard", "prices",
        "pause", "cleanup",
    }:
        state.phase = name


def _number(value: int | None) -> int | None:
    return value if type(value) is int and 0 <= value < 10**12 else None


def render(detail: str, point: str, fault: GateFault | None, sites: list[str]) -> str:
    # detail and point come solely from the program's fixed code and type tables.
    stage, _, reason = detail.partition("/")
    if not reason:
        reason = "multiple" if stage == "multiple" else "unknown"
    state = current.get()
    now = monotonic_ns()
    data: dict[str, object] = dict(
        scope="m13_paper_stop", version=1, release="M13-65", stage=stage, reason=reason,
        point=point, sites=sites, saved_state="unverified", restart_authorised=False,
    )
    if state is not None:
        age = None if state.published_at is None else (now-state.published_at)//1_000_000
        data.update(mode=state.mode, phase=state.phase,
                    elapsed_ms=_number((now-state.started)//1_000_000),
                    last_published=_number(state.published), publication_age_ms=_number(age))
        # A worker failure may have been wrapped during shutdown.
        if state.gate is not None and state.gate.fault is not None:
            fault = state.gate.fault
    lines = [_REASONS[reason]]
    if (type(fault) is GateFault and type(fault.reason) is str and fault.reason in _GATE):
        blocked = fault.blocked_store
        data.update(gate=fault.reason, active=_number(fault.active),
                    market_active=_number(fault.market_active),
                    depth_active=_number(fault.depth_active), oldest_ms=_number(fault.oldest_ms),
                    blocked_store=blocked if type(blocked) is str and
                    blocked in ("market", "depth") else None,
                    waited_ms=_number(fault.waited_ms), limit_ms=round(WAIT*1000))
        lines.append(_GATE[fault.reason])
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
    if (root.parent != base or root.name not in (host.STATE, host.LINKED, host.TRIAL_B)
            or not os.path.samestat(original, host._plain(root, directory=True))
            or shutil.disk_usage(base).free < host.FREE + 65536):
        return False
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S-%fZ")
    path = base/f"AutoTrader-M13-Stop-{stamp}.txt"
    raw = (body+"\n").encode("ascii")
    if len(raw) > 2048:
        return False
    with path.open("xb") as file:
        if file.write(raw) != len(raw):
            return False
        file.flush()
        os.fsync(file.fileno())
    return True
