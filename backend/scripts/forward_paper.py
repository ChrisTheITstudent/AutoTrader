"""One supervised, owner-started process. No broker, login or external order interface."""

import asyncio
import logging
import os
import signal
import socket
import sqlite3
import sys
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from time import monotonic
from types import CodeType, FrameType

from sqlalchemy import URL, Engine, create_engine, event
from sqlalchemy.exc import DBAPIError

from app.db import Base
from app.forward.accounts import Forward
from app.forward.inputs import capture
from app.forward.markets import MarketWatch
from app.forward.provider_gate import JournalPresent, ProviderBusy, ProviderGate
from app.forward.store import Journal
from app.forward.web import Dashboard
from app.market_data.source import now_ms
from app.observer.prices import INTERVAL
from app.observer.web import ORIGIN
from app.risk.recording import Feeds
from scripts import windows_forward
from scripts.live_observer import _Reader
from scripts.m4_public_feeds import PublicFeedError, observe_feeds


class ClockChange(ValueError):
    """The wall clock moved backwards or diverged from the interval clock."""


class EmergencyStop(ValueError):
    """The existing emergency marker was detected."""


class DashboardExit(RuntimeError):
    """The local reader exited without an owner pause."""


class MarketWatchExit(RuntimeError):
    """The public comparison worker returned unexpectedly."""


class Server(_Reader):
    @contextmanager
    def capture_signals(self) -> Iterator[None]:
        # Uvicorn normally re-raises the signal after serving. The child must
        # instead flush the ledger and seal the databases on a normal pause.
        old = signal.signal(signal.SIGINT, self.handle_exit)
        try:
            yield
        finally:
            signal.signal(signal.SIGINT, old)

    def handle_exit(self, sig: int, frame: FrameType | None) -> None:
        self.stop.set()


def _bind_providers(market: Engine, depth: Engine) -> ProviderGate:
    gate = ProviderGate()
    for engine in (market, depth):
        event.listen(engine, "checkout", gate.checkout)
        event.listen(engine, "checkin", gate.checkin)
        event.listen(engine, "detach", gate.detach)
    return gate


def _check_stop(journal: Journal) -> None:
    if os.path.lexists(journal.root/"STOP"):
        if not journal.failed:
            journal.emergency()
        raise EmergencyStop("permanent emergency stop")


def _guard(journal: Journal, gate: ProviderGate) -> None:
    _check_stop(journal)
    with gate.inspect():
        _check_stop(journal)
        windows_forward.guard_state(journal.root)
        gate.verify(journal.root)
        _check_stop(journal)


def _code(display: Dashboard) -> None:
    print("Private dashboard code. Keep it on this PC. It expires in one hour.")
    print(display.access.issue(), flush=True)


async def follow(journal: Journal, display: Dashboard, feeds: Feeds, watch: MarketWatch,
                 stop: asyncio.Event, gate: ProviderGate) -> None:
    run = journal.run
    last = baseline = now_ms()
    clock = monotonic()
    due = run.start + (run.last+1)*INTERVAL

    def checked_time() -> int:
        nonlocal last
        now = now_ms()
        if now < last or abs((now-baseline)-(monotonic()-clock)*1000) > INTERVAL:
            raise ClockChange("clock changed")
        last = now
        return now

    while not stop.is_set():
        now = checked_time()
        if os.path.lexists(journal.root/"STOP"):
            _guard(journal, gate)
        if now >= due:
            _guard(journal, gate)
            if display.access.remaining() == 0:
                _code(display)
            # Refresh after draining the pools. capture() can itself borrow a connection.
            now = checked_time()
            raw = capture(feeds, now, watch.rules(now))
            display.current = journal.accept(raw, watch.snapshot, lambda: _guard(journal, gate))
            due = run.start+(run.last+1)*INTERVAL
        try:
            await asyncio.wait_for(stop.wait(), min(0.25, max(0.001, (due-now_ms())/1000)))
        except TimeoutError:
            pass


async def serve(journal: Journal, listener: socket.socket, market: Engine, depth: Engine,
                gate: ProviderGate) -> None:
    display = Dashboard()
    server = Server(display)
    watch = MarketWatch()

    async def reader() -> None:
        await server.serve(sockets=[listener])
        if not server.should_exit:
            raise DashboardExit("local display closed unexpectedly")

    async def markets() -> None:
        await watch.run()
        raise MarketWatchExit("market watch stopped unexpectedly")

    async with asyncio.TaskGroup() as group:
        task = group.create_task(reader())
        try:
            while not server.started:
                if task.done() or server.stop.is_set():
                    raise ValueError("dashboard unavailable")
                await asyncio.sleep(.02)
            if server.stop.is_set() or task.done():
                return
            _guard(journal, gate)
            print(f"Forward paper only. Type {ORIGIN}/ in the address bar.")
            print("Ctrl+C pauses. Closing the browser leaves the simulation running.")
            _code(display)
            screen = group.create_task(markets())
            failure: Exception | None = None
            try:
                async with observe_feeds(market, depth) as feeds:
                    try:
                        await follow(journal, display, feeds, watch, server.stop, gate)
                    except Exception as exc:
                        failure = exc
                        raise
            except PublicFeedError:
                # A failed inspection also blocks final provider flushes. Preserve
                # the original fault if worker shutdown reports a secondary one.
                if failure is not None:
                    raise failure from None
                raise
            finally:
                screen.cancel()
            if display.current:
                display.current = dict(display.current, status="paused")
                await asyncio.sleep(2.5)
        finally:
            display.access.revoke()
            server.should_exit = True


def _database(stack: ExitStack, path: Path) -> Engine:
    engine = create_engine(URL.create("sqlite", database=str(path)), hide_parameters=True)
    stack.callback(engine.dispose)
    with engine.connect() as db:
        if db.exec_driver_sql("PRAGMA quick_check(1)").scalar() != "ok":
            raise ValueError("invalid provider database")
    Base.metadata.create_all(engine)
    return engine


def launch(revision: str) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        if sys.platform != "win32":
            raise ValueError("Windows only")
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        listener.bind(("127.0.0.1", 8765))
        root = windows_forward.preflight(revision)
        print("Trial A. Checking paper accounts before connecting.", flush=True)
        journal = Journal(root, revision, now_ms())
        try:
            _guard(journal, ProviderGate())
            if journal.active:
                raise ValueError("interrupted session requires review")
            journal.begin()
            with ExitStack() as stack:
                market = _database(stack, root/"market.db")
                depth = _database(stack, root/"depth.db")
                gate = _bind_providers(market, depth)
                asyncio.run(serve(journal, listener, market, depth, gate))
            _guard(journal, gate)
            journal.pause()
            print("Paused. Account history and database digests saved. No qualification credit.")
        finally:
            journal.close()


# Only inspect code identities after failure. Do not read frame locals, exception
# text, class names, notes, SQL parameters, or other request and session data.
_STAGES: dict[CodeType, str] = {
    launch.__code__: "session",
    windows_forward.preflight.__code__: "preflight",
    _database.__code__: "provider_store",
    serve.__code__: "service",
    follow.__code__: "sampling",
    _code.__code__: "dashboard_access",
    _guard.__code__: "guard",
    windows_forward._files.__code__: "file_check",
    windows_forward._prior.__code__: "state_check",
    windows_forward._supervised.__code__: "supervision",
    capture.__code__: "capture",
    Forward.step.__code__: "simulation",
    Forward._sequence.__code__: "feed_order",
    MarketWatch.snapshot.__code__: "market_screen",
    Journal._recover.__code__: "replay",
    Journal._append.__code__: "journal_write",
    Journal._publish.__code__: "anchor_publish",
    Journal._view.__code__: "saved_view",
    Journal.pause.__code__: "pause",
    Journal.close.__code__: "close",
}


def _failure_kind(exc: BaseException) -> str:
    if isinstance(exc, ProviderBusy):
        return "provider_busy"
    if isinstance(exc, JournalPresent):
        return "journal_present"
    if isinstance(exc, windows_forward.ZeroLinks):
        return "zero_links"
    if isinstance(exc, windows_forward.UnsafeMetadata):
        return "unsafe_metadata"
    if isinstance(exc, windows_forward.UnexpectedEntry):
        return "unexpected_entry"
    if isinstance(exc, windows_forward.LowSpace):
        return "low_space"
    if isinstance(exc, windows_forward.StopPresent):
        return "stop_present"
    if isinstance(exc, ClockChange):
        return "clock_change"
    if isinstance(exc, EmergencyStop):
        return "emergency_stop"
    if isinstance(exc, PublicFeedError):
        return "public_feed"
    if isinstance(exc, DashboardExit):
        return "dashboard_exit"
    if isinstance(exc, MarketWatchExit):
        return "market_watch_exit"
    if isinstance(exc, (KeyboardInterrupt, SystemExit, asyncio.CancelledError)):
        return "interrupted"
    if isinstance(exc, (sqlite3.Error, DBAPIError)):
        original = exc.orig if isinstance(exc, DBAPIError) else exc
        code = getattr(original, "sqlite_errorcode", None)
        if type(code) is int and (code & 255) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            return "database_busy"
        return "database"
    if isinstance(exc, PermissionError):
        return "access_denied"
    if isinstance(exc, OSError):
        return "io"
    if isinstance(exc, ValueError):
        return "validation"
    return "unknown"


def _stop_detail(exc: BaseException) -> str:
    if isinstance(exc, BaseExceptionGroup):
        labels = {_stop_detail(child) for child in exc.exceptions}
        return labels.pop() if len(labels) == 1 else "multiple"
    stage = "unknown"
    trace = exc.__traceback__
    while trace:
        stage = _STAGES.get(trace.tb_frame.f_code, stage)
        trace = trace.tb_next
    return f"{stage}/{_failure_kind(exc)}"


# Handle cancellation only at the process boundary, after worker cleanup.
_EXIT_FAILURES = (Exception, BaseExceptionGroup, SystemExit, KeyboardInterrupt,
                  asyncio.CancelledError)


def main() -> int:
    if len(sys.argv) != 4 or sys.argv[1] != "--revision" or sys.argv[3] != "--paper":
        return 2
    logging.disable(logging.CRITICAL)
    try:
        launch(sys.argv[2])
        return 0
    except _EXIT_FAILURES as exc:
        try:
            detail = _stop_detail(exc)
        except _EXIT_FAILURES:
            detail = "unknown"
        try:
            print("Paper process stopped. Keep the original files. Do not reset balances or stops.")
            print(f"Paper stop detail [{detail}]. Do not retry.")
        except _EXIT_FAILURES:
            # A closed terminal must not turn a safe failure into a traceback.
            pass
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
