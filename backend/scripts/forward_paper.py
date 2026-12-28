"""One supervised, owner-started process. No broker, login or external order interface."""

import asyncio
import logging
import os
import signal
import socket
import sys
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from time import monotonic
from types import FrameType

from sqlalchemy import URL, Engine, create_engine

from app.db import Base
from app.forward.inputs import capture
from app.forward.markets import MarketWatch
from app.forward.store import Journal
from app.forward.web import Dashboard
from app.market_data.source import now_ms
from app.observer.prices import INTERVAL
from app.observer.web import ORIGIN
from app.risk.recording import Feeds
from scripts import windows_forward
from scripts.live_observer import _Reader
from scripts.m4_public_feeds import observe_feeds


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


def _guard(journal: Journal) -> None:
    if os.path.lexists(journal.root/"STOP"):
        if not journal.failed:
            journal.emergency()
        raise ValueError("permanent emergency stop")
    windows_forward.guard_state(journal.root)


def _code(display: Dashboard) -> None:
    print("Private dashboard code. Keep it on this PC. It expires in one hour.")
    print(display.access.issue(), flush=True)


async def follow(journal: Journal, display: Dashboard, feeds: Feeds, watch: MarketWatch,
                 stop: asyncio.Event) -> None:
    run = journal.run
    last = baseline = now_ms()
    clock = monotonic()
    due = run.start + (run.last+1)*INTERVAL
    while not stop.is_set():
        now = now_ms()
        if now < last or abs((now-baseline)-(monotonic()-clock)*1000) > INTERVAL:
            raise ValueError("clock changed")
        last = now
        if os.path.lexists(journal.root/"STOP"):
            _guard(journal)
        if now >= due:
            _guard(journal)
            if display.access.remaining() == 0:
                _code(display)
            raw = capture(feeds, now, watch.rules(now))
            display.current = journal.accept(raw, watch.snapshot, lambda: _guard(journal))
            due = run.start+(run.last+1)*INTERVAL
        try:
            await asyncio.wait_for(stop.wait(), min(0.25, max(0.001, (due-now_ms())/1000)))
        except TimeoutError:
            pass


async def serve(journal: Journal, listener: socket.socket, market: Engine, depth: Engine) -> None:
    display = Dashboard()
    server = Server(display)
    watch = MarketWatch()

    async def reader() -> None:
        await server.serve(sockets=[listener])
        if not server.should_exit:
            raise RuntimeError("local display closed unexpectedly")

    async def markets() -> None:
        await watch.run()
        raise RuntimeError("market watch stopped unexpectedly")

    async with asyncio.TaskGroup() as group:
        task = group.create_task(reader())
        try:
            while not server.started:
                if task.done() or server.stop.is_set():
                    raise ValueError("dashboard unavailable")
                await asyncio.sleep(.02)
            if server.stop.is_set() or task.done():
                return
            _guard(journal)
            print(f"Forward paper only. Type {ORIGIN}/ in the address bar.")
            print("Ctrl+C pauses. Closing the browser leaves the simulation running.")
            _code(display)
            screen = group.create_task(markets())
            try:
                async with observe_feeds(market, depth) as feeds:
                    await follow(journal, display, feeds, watch, server.stop)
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
        print("Checking saved paper accounts before connecting.", flush=True)
        journal = Journal(root, revision, now_ms())
        try:
            _guard(journal)
            journal.begin()
            with ExitStack() as stack:
                market = _database(stack, root/"market.db")
                depth = _database(stack, root/"depth.db")
                asyncio.run(serve(journal, listener, market, depth))
            _guard(journal)
            journal.pause()
            print("Paused. Account history and database digests saved. No qualification credit.")
        finally:
            journal.close()


def main() -> int:
    if len(sys.argv) != 4 or sys.argv[1] != "--revision" or sys.argv[3] != "--paper":
        return 2
    logging.disable(logging.CRITICAL)
    try:
        launch(sys.argv[2])
        return 0
    except (Exception, SystemExit, KeyboardInterrupt):
        print("Paper process stopped. Keep the original files. Do not reset balances or stops.")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
