"""One Windows launch via windows_observer. Importing this file starts nothing."""

import asyncio
import json
import logging
import socket
import sys
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from time import monotonic
from types import FrameType
from typing import AsyncIterator

import uvicorn
from sqlalchemy import URL, Engine, create_engine

from app.access import ReadAccess
from app.db import Base
from app.market_data.aud_reference import AudReference, KrakenPublicAudSource
from app.market_data.kraken_reference import KrakenPublicPriceSource
from app.market_data.micro_feed import MicroFeed
from app.market_data.okx_reference import OkxPublicPriceSource
from app.market_data.reference_feed import RedundantReferenceFeed
from app.market_data.source import BinancePublicSource, now_ms
from app.observer.prices import DURATION, INTERVAL, STALE_SECONDS, SYMBOLS, sample
from app.observer.session import Session, encode
from app.observer.web import ORIGIN, Display
from scripts import windows_observer

Feeds = tuple[RedundantReferenceFeed, AudReference]


@asynccontextmanager
async def _sources(db: Engine) -> AsyncIterator[Feeds]:
    # Use the existing public reference and AUD policy. No candle history, depth
    # capture, risk engine, accounts or order services are part of this process.
    primary = MicroFeed(db, BinancePublicSource(), SYMBOLS, True, STALE_SECONDS, 24, 100_000)
    conversion = KrakenPublicAudSource()
    prices = KrakenPublicPriceSource()
    aud = AudReference(db, conversion, True, quote_enabled=True, venues_enabled=True,
                       stream_enabled=True, book_enabled=True)
    reference = RedundantReferenceFeed(db, primary, prices, SYMBOLS, True, STALE_SECONDS, 100,
                                       OkxPublicPriceSource())
    workers = (primary.run, reference.run, aud.run, aud.run_stream, aud.quotes.run,
               aud.book.run, aud.monitor_basis, *(venue.run for venue in aud.venues))
    closing = False

    async def watch(run: Callable[[], Awaitable[None]]) -> None:
        try:
            await run()
        except asyncio.CancelledError:
            if closing:
                raise
        raise RuntimeError("public worker ended")

    async with conversion.lifespan(), prices.lifespan(), asyncio.TaskGroup() as group:
        tasks = [group.create_task(watch(run)) for run in workers]
        try:
            yield reference, aud
        finally:
            closing = True
            failed = any(task.done() for task in tasks)
            for task in tasks:
                if not task.cancelling():
                    task.cancel()
            # A failed final flush may replace cancellation with a reconnect.
            pending = set(tasks)
            cutoff = monotonic() + 4
            while pending:
                _, pending = await asyncio.wait(pending, timeout=0.1)
                if tasks[0] in pending and primary.state == "reconnecting":
                    tasks[0].cancel()
                    failed = True
                if pending and monotonic() >= cutoff:
                    for task in pending:
                        task.cancel()
                    raise RuntimeError("feed shutdown")
            if failed or any(not task.cancelled() for task in tasks):
                raise RuntimeError("worker stopped unexpectedly")


class _Reader(uvicorn.Server):
    def __init__(self, display: Display) -> None:
        self.stop = asyncio.Event()
        super().__init__(uvicorn.Config(
            display, host="127.0.0.1", port=8765, proxy_headers=False, access_log=False,
            log_config=None, lifespan="off", ws="none", server_header=False,
            timeout_keep_alive=3, timeout_graceful_shutdown=1, limit_concurrency=12,
        ))

    def handle_exit(self, sig: int, frame: FrameType | None) -> None:
        self.stop.set()


async def _collect(
    session: Session, feeds: Feeds, deadline: float, stop: asyncio.Event,
) -> None:
    last = session.start
    due = last
    while not stop.is_set():
        at = now_ms()
        if at < last:
            raise ValueError("clock regression")
        last = at
        remaining = min(deadline - monotonic(), (session.start + DURATION - at) / 1000)
        if remaining <= 0:
            session.status = "complete" if at >= session.start + DURATION - 1000 else "failed"
            return
        if at >= due:
            # A late wakeup uses its actual slot. No catch-up or fabricated prices.
            session.record(sample(*feeds, at))
            due = session.start + ((at-session.start)//INTERVAL + 1)*INTERVAL
        try:
            await asyncio.wait_for(stop.wait(), min(0.25, remaining, (due-at)/1000))
        except TimeoutError:
            pass
    session.status = "stopped"


async def _run(
    display: Display, listener: socket.socket, db: Engine, session: Session, deadline: float,
) -> None:
    server = _Reader(display)
    display.session = session
    async def serve() -> None:
        await server.serve(sockets=[listener])
        if not server.should_exit:
            raise RuntimeError("display closed unexpectedly")

    async with asyncio.TaskGroup() as group:
        task = group.create_task(serve())
        try:
            while not server.started:
                if task.done() or server.stop.is_set() or monotonic() >= deadline:
                    raise RuntimeError("local display unavailable")
                await asyncio.sleep(0.01)
            print(f"Market watch - Live prices only. Open {ORIGIN}/")
            print("Private session code. Keep it on this PC. Press Ctrl+C here to stop.")
            print(display.access.issue(), flush=True)
            if (server.stop.is_set() or monotonic() >= deadline
                    or not session.start <= now_ms() < session.start + DURATION):
                raise RuntimeError("session expired")
            async with _sources(db) as feeds:
                await _collect(session, feeds, deadline, server.stop)
            if task.done():
                raise RuntimeError("display closed unexpectedly")
            # Keep the final status available for one last poll after workers stop.
            await asyncio.sleep(2.5)
        finally:
            server.should_exit = True
            display.access.revoke()


def _launch(revision: str) -> int:
    windows_observer.preflight(revision)
    display = Display(ReadAccess())
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        if sys.platform == "win32":
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        listener.bind(("127.0.0.1", 8765))
        deadline = windows_observer.claim(revision)
        start = now_ms()
        root = Path.cwd().parent / "logs" / "market-watch"
        root.mkdir()
        path = root / "samples.ndjson"
        db = create_engine(URL.create("sqlite", database=str(root / "public.db")),
                           hide_parameters=True)
        try:
            Base.metadata.create_all(db)
            with path.open("xb") as stream:
                session = Session(start, revision, stream)
                asyncio.run(_run(display, listener, db, session, deadline))
        finally:
            db.dispose()
        session.review(path)
        report = dict(**session.summary(), local_reopen_verified=True)
        with (root / "result.json").open("xb") as output:
            result = dict(**report, sha256=session.chain.hexdigest(), revision=revision)
            output.write(encode(result))
        print(json.dumps(report), flush=True)
        return 0 if session.status == "complete" and report["all_three"] else 2


def main() -> int:
    if len(sys.argv) == 4 and sys.argv[1] == "--revision" and sys.argv[3] == "--once":
        logging.disable(logging.CRITICAL)
        try:
            return _launch(sys.argv[2])
        except (Exception, KeyboardInterrupt, SystemExit):
            pass
    print("Observation unavailable or interrupted. Preserve the local files. Do not retry.")
    return 2


if __name__ == "__main__":
    sys.exit(main())
