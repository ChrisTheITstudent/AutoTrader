"""Coordinate the two paper feed pools with synchronous folder inspections."""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from threading import Condition

# At most one existing stop-poll interval to drain the pools. Never retry a write.
WAIT = 0.25


class ProviderBusy(ValueError):
    """The two provider pools could not establish exclusive inspection."""


class JournalPresent(ValueError):
    """A provider rollback journal is still present between transactions."""


class ProviderGate:
    """One per session. Track pool entries until return, even on worker cancellation."""

    def __init__(self) -> None:
        self._condition = Condition()
        self._active: set[object] = set()
        self._inspecting = False
        self._broken = False

    def _fail(self) -> None:
        self._broken = True
        self._condition.notify_all()
        raise ProviderBusy

    def checkout(self, connection: object, record: object, proxy: object) -> None:
        with self._condition:
            ready = self._condition.wait_for(lambda: not self._inspecting or self._broken, WAIT)
            if not ready or self._broken or record in self._active:
                self._fail()
            self._active.add(record)

    def checkin(self, connection: object, record: object) -> None:
        # An invalidated DBAPI handle can be None. Only release its own pool entry.
        with self._condition:
            if record not in self._active:
                self._broken = True
            self._active.discard(record)
            self._condition.notify_all()

    def detach(self, connection: object, record: object) -> None:
        # A detached connection can still write outside the pool.
        with self._condition:
            self._broken = True
            self._condition.notify_all()

    @contextmanager
    def inspect(self) -> Iterator[None]:
        with self._condition:
            if self._inspecting or self._broken:
                self._fail()
            self._inspecting = True
        passed = False
        try:
            with self._condition:
                idle = self._condition.wait_for(lambda: not self._active or self._broken, WAIT)
                if not idle or self._broken:
                    self._fail()
            # Hold admission closed but never hold the condition mutex during file I/O.
            yield
            passed = True
        finally:
            with self._condition:
                # A failed scan must not release queued writes into a suspect directory.
                if not passed:
                    self._broken = True
                self._inspecting = False
                broken = self._broken
                self._condition.notify_all()
        if broken:
            raise ProviderBusy

    def verify(self, root: Path) -> None:
        for name in ("market.db-journal", "depth.db-journal"):
            try:
                (root/name).lstat()
            except FileNotFoundError:
                continue
            raise JournalPresent
