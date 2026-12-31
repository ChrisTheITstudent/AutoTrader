"""Coordinate the two paper feed pools with synchronous folder inspections."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from threading import Condition
from time import monotonic_ns, time_ns
from typing import Literal

from sqlalchemy import Connection, Engine, event

# At most one existing stop-poll interval to drain the pools. Never retry a write.
WAIT = 0.25

Store = Literal["market", "depth"]
Phase = Literal["execute", "commit", "rollback", "other"]
FaultReason = Literal[
    "drain_timeout", "checkout_timeout", "duplicate_checkout", "unknown_checkin",
    "detached", "nested_inspection", "inspection_failed",
]


@dataclass(frozen=True, slots=True)
class GateFault:
    """The first failure, without pool identities, paths or exception text."""

    reason: FaultReason
    active: int
    waited_ms: int | None
    market_active: int = 0
    depth_active: int = 0
    oldest_ms: int | None = None
    blocked_store: Store | None = None
    market_phase: Phase | None = None
    depth_phase: Phase | None = None
    market_oldest_ms: int | None = None
    depth_oldest_ms: int | None = None


class ProviderBusy(ValueError):
    """The two provider pools could not establish exclusive inspection."""

    # Only the gate attaches evidence. Exception arguments are never a source.
    fault: GateFault | None = None


class JournalPresent(ValueError):
    """A provider rollback journal is still present between transactions."""


class ProviderGate:
    """One per session. Track pool entries until return, even on worker cancellation."""

    def __init__(self) -> None:
        self._condition = Condition()
        self._active: dict[object, tuple[Store | None, int]] = {}
        self._phases: dict[object, tuple[int, Phase]] = {}
        self._tracing = False
        self._inspecting = False
        self._broken = False
        self._fault: GateFault | None = None
        self._failed_at: tuple[int, int] | None = None

    @property
    def failed_at(self) -> tuple[int, int] | None:
        with self._condition:
            return self._failed_at

    @property
    def fault(self) -> GateFault | None:
        with self._condition:
            return self._fault

    def trace(self, engine: Engine) -> None:
        """Install before workers start. Retain the last event, never SQL or its arguments."""
        def mark(db: Connection, phase: Phase) -> None:
            # Looking up an invalidated connection could cause another checkout.
            if db.closed or db.invalidated:
                return
            proxy = id(db.connection)
            with self._condition:
                for record, (key, _) in self._phases.items():
                    if proxy == key:
                        self._phases[record] = key, phase
                        return

        def executing(db: Connection, *_: object) -> None:
            mark(db, "execute")

        def other(db: Connection, *_: object) -> None:
            mark(db, "other")

        def committing(db: Connection) -> None:
            mark(db, "commit")

        def rolling_back(db: Connection) -> None:
            mark(db, "rollback")

        event.listen(engine, "begin", other)
        event.listen(engine, "before_cursor_execute", executing)
        event.listen(engine, "after_cursor_execute", other)
        event.listen(engine, "commit", committing)
        event.listen(engine, "rollback", rolling_back)
        self._tracing = True

    def _oldest(self, store: Store, now: int) -> tuple[Phase | None, int | None]:
        if not self._tracing:
            return None, None
        held = ((record, since) for record, (name, since) in self._active.items()
                if name == store)
        first = min(held, default=None, key=lambda pair: pair[1])
        if first is None:
            return None, None
        record, since = first
        observed = self._phases.get(record)
        return observed[1] if observed else None, (now - since) // 1_000_000

    def _latch(
        self, reason: FaultReason, started_ns: int | None = None,
        blocked_store: Store | None = None,
    ) -> None:
        # Called under the condition. A late return or cleanup must not change the evidence.
        self._broken = True
        if self._fault is None:
            now = monotonic_ns()
            self._failed_at = now, time_ns()
            loans = self._active.values()
            oldest = min((when for _, when in loans), default=None)
            market_phase, market_age = self._oldest("market", now)
            depth_phase, depth_age = self._oldest("depth", now)
            self._fault = GateFault(
                reason=reason,
                active=len(loans),
                waited_ms=None if started_ns is None else (now - started_ns) // 1_000_000,
                market_active=sum(store == "market" for store, _ in loans),
                depth_active=sum(store == "depth" for store, _ in loans),
                oldest_ms=None if oldest is None else (now - oldest) // 1_000_000,
                blocked_store=blocked_store,
                market_phase=market_phase, depth_phase=depth_phase,
                market_oldest_ms=market_age, depth_oldest_ms=depth_age,
            )

    def _check(self) -> None:
        if self._broken:
            self._condition.notify_all()
            error = ProviderBusy()
            error.fault = self._fault
            raise error

    def checkout(
        self, connection: object, record: object, proxy: object, *, store: Store | None = None,
    ) -> None:
        if type(store) is not str or store not in ("market", "depth"):
            store = None
        with self._condition:
            started = monotonic_ns()
            ready = self._condition.wait_for(lambda: not self._inspecting or self._broken, WAIT)
            if not ready:
                self._latch("checkout_timeout", started, store)
            elif not self._broken and record in self._active:
                self._latch("duplicate_checkout")
            self._check()
            # Only count time after admission, excluding any wait behind an inspection.
            self._active[record] = store, monotonic_ns()
            if self._tracing:
                # A transient key only. Retaining the proxy would keep the loan alive.
                self._phases[record] = id(proxy), "other"

    def checkin(self, connection: object, record: object) -> None:
        # An invalidated DBAPI handle can be None. Only release its own pool entry.
        with self._condition:
            if record not in self._active:
                self._latch("unknown_checkin")
            self._active.pop(record, None)
            self._phases.pop(record, None)
            self._condition.notify_all()

    def detach(self, connection: object, record: object) -> None:
        # A detached connection can still write outside the pool.
        with self._condition:
            self._latch("detached")
            self._condition.notify_all()

    @contextmanager
    def inspect(self, *, idle_only: bool = False) -> Iterator[bool]:
        """When optional, decline a busy slot before starting any inspection or mutation."""
        with self._condition:
            if self._inspecting:
                self._latch("nested_inspection")
            self._check()
            # One atomic decision. No checkout can slip between the idle test
            # and reservation. Never hold the mutex while the caller runs.
            defer = idle_only and bool(self._active)
            if not defer:
                self._inspecting = True
        if defer:
            yield False
            return
        passed = False
        try:
            with self._condition:
                started = monotonic_ns()
                idle = self._condition.wait_for(lambda: not self._active or self._broken, WAIT)
                if not idle:
                    self._latch("drain_timeout", started)
                self._check()
            # Hold admission closed but never hold the condition mutex during file I/O.
            yield True
            passed = True
        finally:
            with self._condition:
                # A failed scan must not release queued writes into a suspect directory.
                if not passed:
                    self._latch("inspection_failed")
                self._inspecting = False
                if passed:
                    self._check()
                self._condition.notify_all()

    def verify(self, root: Path) -> None:
        for name in ("market.db-journal", "depth.db-journal"):
            try:
                (root/name).lstat()
            except FileNotFoundError:
                continue
            raise JournalPresent

    def occupied(self) -> bool:
        """Scheduling hint only. Even an idle result must be followed by a full guard."""
        with self._condition:
            if self._inspecting:
                self._latch("nested_inspection")
            self._check()
            return bool(self._active)

    def retire(self) -> None:
        """Block later checkouts on a failed safety check between samples."""
        with self._condition:
            self._latch("inspection_failed")
            self._condition.notify_all()
