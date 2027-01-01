"""One supervised, owner-started process. No broker, login or external order interface."""

import asyncio
import logging
import os
import signal
import socket
import sqlite3
import sys
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from functools import partial
from pathlib import Path
from time import monotonic
from types import CodeType, FrameType

from sqlalchemy import URL, Engine, create_engine, event
from sqlalchemy.exc import DBAPIError

from app.db import Base
from app.forward.accounts import Forward
from app.forward.inputs import Row, capture
from app.forward.markets import MarketWatch
from app.forward.provider_gate import (
    WAIT,
    GateFault,
    JournalPresent,
    ProviderBusy,
    ProviderGate,
    Store,
)
from app.forward.store import Journal
from app.forward.web import Dashboard
from app.market_data.source import now_ms
from app.observer.prices import INTERVAL
from app.observer.web import ORIGIN
from app.risk.recording import Feeds
from scripts import paper_diagnostics as diagnostics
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
    providers: tuple[tuple[Engine, Store], ...] = ((market, "market"), (depth, "depth"))
    for engine, name in providers:
        event.listen(engine, "checkout", partial(gate.checkout, store=name))
        event.listen(engine, "checkin", gate.checkin)
        event.listen(engine, "detach", gate.detach)
        gate.trace(engine)
    return gate


def _check_stop(journal: Journal) -> None:
    if windows_forward.stopped(journal.root):
        if not journal.failed:
            journal.emergency()
        raise EmergencyStop("permanent emergency stop")


def _guard(journal: Journal, gate: ProviderGate) -> None:
    _check_stop(journal)
    with gate.inspect():
        _guard_files(journal, gate)


def _guard_files(journal: Journal, gate: ProviderGate) -> None:
    _check_stop(journal)
    windows_forward.guard_state(journal.root)
    gate.verify(journal.root)
    _check_stop(journal)


def _verify_reserved(journal: Journal, gate: ProviderGate, checked_time: Callable[[], int],
                     reservation: ExitStack) -> None:
    _guard_files(journal, gate)
    checked_time()
    # A timed-out checkout invalidates this inspection on exit.
    # Release before append, fsync and dashboard construction.
    reservation.close()


def _reserved_update(journal: Journal, gate: ProviderGate, watch: MarketWatch, raw: Row,
                     checked_time: Callable[[], int], *, can_skip: bool) -> Row | None:
    """Paired trials may discard a busy capture only before the first mutation."""
    _check_stop(journal)
    with ExitStack() as reservation:
        if not reservation.enter_context(gate.inspect(idle_only=can_skip)):
            return None
        _check_stop(journal)
        checked_time()

        verify = partial(_verify_reserved, journal, gate, checked_time, reservation)
        return journal.accept(raw, watch.snapshot, verify)


def _monitor_gap(journal: Journal, gate: ProviderGate) -> None:
    """No price access here. Stop on a broken gate, lease, unsafe file or emergency."""
    try:
        _check_stop(journal)
        if gate.occupied():
            windows_forward.check_waiting(journal.root)
            _check_stop(journal)
            gate.occupied()  # Recheck the latch after the filesystem calls.
        else:
            _guard(journal, gate)
    except BaseException:
        gate.retire()
        raise


async def _sleep_until(stop: asyncio.Event, seconds: float) -> None:
    try:
        await asyncio.wait_for(stop.wait(), max(0.001, min(WAIT, seconds)))
    except TimeoutError:
        pass


def _code(display: Dashboard) -> None:
    print("Private dashboard code. Keep it on this PC. It expires in one hour.")
    print(display.access.issue(), flush=True)


async def follow(journal: Journal, display: Dashboard, feeds: Feeds, watch: MarketWatch,
                 stop: asyncio.Event, gate: ProviderGate) -> None:
    progress = diagnostics.current.get()
    diagnostics.phase("prices")
    run = journal.run
    last = baseline = now_ms()
    clock = monotonic()
    due = run.start + (run.last+1)*INTERVAL
    reserve = journal.root.name in windows_forward.PAIRED_TRIALS
    schedule = reserve or journal.root.name == windows_forward.TRIAL_C
    skipped = False

    def checked_time() -> int:
        nonlocal last
        now = now_ms()
        if now < last or abs((now-baseline)-(monotonic()-clock)*1000) > INTERVAL:
            raise ClockChange("clock changed")
        last = now
        return now

    def omit(*, after_capture: bool) -> None:
        nonlocal skipped, due
        _monitor_gap(journal, gate)
        skipped = True
        due += INTERVAL
        if progress is not None:
            progress.busy_slots += 1
            if after_capture:
                progress.skipped_after_capture += 1
            if progress.busy_slots == 1:
                print("Provider storage busy. Missed one observation. No backfill.", flush=True)

    while not stop.is_set():
        now = checked_time()
        if windows_forward.stopped(journal.root):
            _guard(journal, gate)
        if skipped and now < due:
            _monitor_gap(journal, gate)
        if (schedule and not skipped and due <= now < due+INTERVAL and gate.occupied()):
            # Brief overlaps are common. Poll only before starting an inspection.
            # A busy store after the admission window costs one entire observation.
            remaining = (due-now)/1000 + WAIT
            if remaining > 0:
                await _sleep_until(stop, min(remaining, 0.015))
                continue
            omit(after_capture=False)
            await _sleep_until(stop, (due-now_ms())/1000)
            continue
        if now >= due:
            # No second deferral. A new checkout racing occupied() also has to
            # drain under the original guard. No guard failure can be retried.
            _guard(journal, gate)
            if display.access.remaining() == 0:
                _code(display)
            # Refresh after draining the pools. capture() can itself borrow a connection.
            now = checked_time()
            raw = capture(feeds, now, watch.rules(now))
            if reserve:
                update = _reserved_update(journal, gate, watch, raw, checked_time,
                                          can_skip=not skipped and checked_time() < due+INTERVAL)
                if update is None:
                    omit(after_capture=True)
                    await _sleep_until(stop, (due-now_ms())/1000)
                    continue
                display.current = update
            else:
                display.current = journal.accept(raw, watch.snapshot, lambda: _guard(journal, gate))
            if progress is not None:
                progress.observed(run.count)
            skipped = False
            due = run.start+(run.last+1)*INTERVAL
        await _sleep_until(stop, (due-now_ms())/1000)


async def serve(journal: Journal, listener: socket.socket, market: Engine, depth: Engine,
                gate: ProviderGate) -> None:
    progress = diagnostics.current.get()
    if progress is not None:
        progress.gate = gate
    diagnostics.phase("dashboard")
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
                    except asyncio.CancelledError:
                        # A sibling task may have failed. Its exception still belongs
                        # to the task group, but the incident precedes feed cleanup.
                        diagnostics.note_failure()
                        raise
                    except Exception as exc:
                        diagnostics.note_failure()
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


def _reserve(path: Path, expected: set[str]) -> os.stat_result:
    """Do not let SQLite adopt a file that arrived after the last inspection."""
    host = windows_forward
    root = path.parent
    lease = host._lease
    if (lease is None or lease[0] != root or not os.path.samestat(lease[1], host._safe(root))
            or host.stopped(root) or host._files(root) != expected):
        raise host.UnexpectedEntry
    with path.open("xb") as stream:
        original = os.fstat(stream.fileno())
    if (not os.path.samestat(original, host._plain(path)) or host.stopped(root)
            or host._files(root) != expected | {path.name}):
        raise host.UnexpectedEntry
    return original


class _FreshJournal(Journal):
    """Fresh trials cannot enter interrupted recovery, including during startup races."""

    def _connect(self, db: Path, fresh: bool) -> sqlite3.Connection:
        if not fresh:
            raise windows_forward.UnexpectedEntry
        original = _reserve(db, {"RUN.lock"})
        connection = sqlite3.connect(db.as_uri()+"?mode=rw", uri=True, isolation_level=None,
                                     timeout=1)
        try:
            if not os.path.samestat(original, windows_forward._plain(db)):
                raise windows_forward.UnsafeMetadata
            return connection
        except BaseException:
            connection.close()
            raise

    def _append(self, item: Row) -> None:
        if self.root.name not in windows_forward.PAIRED_TRIALS:
            super()._append(item)
            return
        # Serialize with the companion before BEGIN, including pause and emergency.
        # No retry of any SQL, staging or replacement operation is permitted.
        try:
            with windows_forward.publication(self.root, self.revision, wait=WAIT):
                lease = windows_forward._lease
                if (lease is None or lease[0] != self.root or lease[3] != self.revision
                        or not os.path.samestat(lease[1], windows_forward._plain(
                            self.root, directory=True))
                        or not os.path.samestat(os.fstat(lease[2].fileno()),
                                               windows_forward._plain(self.root/"RUN.lock"))):
                    raise windows_forward.UnsafeMetadata
                if item["kind"] != "emergency" and windows_forward.stopped(self.root):
                    raise windows_forward.StopPresent
                super()._append(item)
        except BaseException:
            self.failed = True
            raise

    def _publish(self) -> None:
        if self.seq == 1 and os.path.lexists(self.anchor):
            raise windows_forward.UnexpectedEntry
        super()._publish()


def _database(stack: ExitStack, path: Path) -> Engine:
    reserved = None
    if path.parent.name in windows_forward.TRIALS.values():
        expected = {"RUN.lock", "ledger.db", "ANCHOR"}
        if path.name == "depth.db":
            expected.add("market.db")
        reserved = _reserve(path, expected)
    engine = create_engine(URL.create("sqlite", database=str(path)), hide_parameters=True)
    stack.callback(engine.dispose)
    with engine.connect() as db:
        if reserved and not os.path.samestat(reserved, windows_forward._plain(path)):
            raise windows_forward.UnsafeMetadata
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
        run_session(root, revision, listener)
        print("Paused. Account history and database digests saved. No qualification credit.")


def run_session(root: Path, revision: str, listener: socket.socket) -> None:
    """Requires the supervised lease and an exclusive local dashboard socket."""
    diagnostics.start_pc(root)
    writer = _FreshJournal if root.name in windows_forward.TRIALS.values() else Journal
    journal = writer(root, revision, now_ms())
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
        diagnostics.phase("pause")
        journal.pause()
    finally:
        journal.close()


# Only inspect code identities after failure. Do not read frame locals, exception
# text, class names, notes, SQL parameters, or other request and session data.
_STAGES: dict[CodeType, str] = {
    launch.__code__: "session",
    run_session.__code__: "session",
    windows_forward._handoff.__code__: "handoff",
    windows_forward._acquire.__code__: "lease",
    windows_forward.preflight.__code__: "preflight",
    _database.__code__: "provider_store",
    _reserve.__code__: "file_check",
    _FreshJournal._connect.__code__: "journal_create",
    _FreshJournal._append.__code__: "anchor_lock",
    _FreshJournal._publish.__code__: "anchor_publish",
    serve.__code__: "service",
    follow.__code__: "sampling",
    _code.__code__: "dashboard_access",
    _guard.__code__: "guard",
    _guard_files.__code__: "guard",
    _reserved_update.__code__: "guard",
    _verify_reserved.__code__: "guard",
    _monitor_gap.__code__: "gap_check",
    windows_forward.check_waiting.__code__: "gap_check",
    windows_forward._files.__code__: "file_check",
    windows_forward.guard_state.__code__: "guard",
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


def _evidence(exc: BaseException) -> tuple[str, GateFault | None]:
    """Locate the two inspections without reading exception text or frame data."""
    if isinstance(exc, BaseExceptionGroup):
        found = [_evidence(child) for child in exc.exceptions]
        return found[0] if all(pair == found[0] for pair in found) else ("multiple", None)
    trace = exc.__traceback__
    frames: set[CodeType] = set()
    while trace:
        frames.add(trace.tb_frame.f_code)
        trace = trace.tb_next
    point = "other"
    if _monitor_gap.__code__ in frames:
        point = "missed_slot"
    elif (_verify_reserved.__code__ in frames
          or (_reserved_update.__code__ in frames and Journal.accept.__code__ not in frames)):
        point = "before_publish"
    elif _guard.__code__ in frames:
        if Journal.accept.__code__ in frames:
            point = "before_publish"
        elif follow.__code__ in frames:
            point = "before_capture"
        else:
            point = "session_check"
    return point, exc.fault if isinstance(exc, ProviderBusy) else None


def _sites(exc: BaseException) -> Iterator[str]:
    """At most one location per failure. Use known code objects and numeric lines only."""
    if isinstance(exc, BaseExceptionGroup):
        for child in exc.exceptions:
            yield from _sites(child)
        return
    trace = exc.__traceback__
    site = "unmapped"
    while trace:
        stage = _STAGES.get(trace.tb_frame.f_code)
        if stage is not None:
            site = f"{stage}@{trace.tb_lineno}"
        trace = trace.tb_next
    yield f"{site}/{_failure_kind(exc)}"


def report_stop(exc: BaseException, *, continuation: bool = False) -> None:
    """Reporting is best effort. A failed save or terminal can never authorise a retry."""
    try:
        diagnostics.note_failure()
        detail = _stop_detail(exc)
        point, fault = _evidence(exc)
        sites = list(dict.fromkeys(_sites(exc)))[:4]
        report = diagnostics.render(detail, point, fault, sites, exc=exc)
    except _EXIT_FAILURES:
        detail = "unknown"
        report = (
            "Stop detail unavailable. Keep all files. Do not retry.\n"
            "Copy only the following JSON line for troubleshooting.\n"
            '{"scope":"m13_paper_stop","version":1,"stage":"unknown","reason":"unknown",'
            '"saved_state":"unverified","restart_authorised":false}'
        )
    try:
        if continuation:
            print(f"Continuation stopped [{detail}]. Keep all files. No retry.")
        else:
            print("Paper process stopped. Keep the original files. Do not reset balances or stops.")
            print(f"Paper stop detail [{detail}]. Do not retry.")
        if windows_forward._lease is not None:
            print("If saved, look in %LOCALAPPDATA% for AutoTrader-M13-Stop-*.txt.")
        print(report, flush=True)
    except _EXIT_FAILURES:
        pass
    # The same storage stall may delay saving. Flush the terminal first.
    try:
        diagnostics.save(report)
    except _EXIT_FAILURES:
        pass


def main() -> int:
    if len(sys.argv) != 4 or sys.argv[1] != "--revision" or sys.argv[3] != "--paper":
        return 2
    logging.disable(logging.CRITICAL)
    with diagnostics.session("paper"):
        try:
            launch(sys.argv[2])
            return 0
        except _EXIT_FAILURES as exc:
            report_stop(exc)
            return 2


if __name__ == "__main__":
    raise SystemExit(main())
