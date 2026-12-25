"""Lifecycle for the owner's bounded public observation. Importing starts no workers."""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from sqlalchemy import Engine

from app.market_data.aud_reference import AudReference, KrakenPublicAudSource
from app.market_data.depth_feed import DepthFeed
from app.market_data.feed import MarketFeed
from app.market_data.kraken_reference import KrakenPublicPriceSource
from app.market_data.micro_feed import MicroFeed
from app.market_data.okx_reference import OkxPublicPriceSource
from app.market_data.reference_feed import RedundantReferenceFeed
from app.market_data.source import BinancePublicSource
from app.risk.recording import Feeds

SYMBOLS = ("BTCUSDT", "ETHUSDT")
STALE_SECONDS = 15
Run = Callable[[], Awaitable[None]]


class PublicFeedError(RuntimeError):
    """A setup, worker or shutdown failure. Do not expose the transport error."""


async def _watch(run: Run, closing: asyncio.Event) -> None:
    try:
        await run()
    except asyncio.CancelledError:
        if closing.is_set():
            raise
    if not closing.is_set():
        # An enabled worker must stay alive until cancelled by the owner.
        raise PublicFeedError("unexpected public worker exit")


async def _drain(
    tasks: dict[Run, asyncio.Task[None]], candles: MarketFeed, micro: MicroFeed
) -> None:
    pending = set(tasks.values())
    for task in pending:
        if not task.cancelling():
            task.cancel()
    # WebSockets have up to 3 s to close. Other feeds back off for at least 5 s.
    loop = asyncio.get_running_loop()
    deadline = loop.time() + 4
    failed = False
    while pending:
        _, pending = await asyncio.wait(pending, timeout=0.25)
        # A failed final flush can replace CancelledError and enter a 2 s retry.
        # Cancel that retry while allowing unrelated sockets to finish closing.
        for feed in (candles, micro):
            if tasks[feed.run] in pending and feed.state == "reconnecting":
                tasks[feed.run].cancel()
                failed = True
        if pending and loop.time() >= deadline:
            for task in pending:
                task.cancel()
            raise PublicFeedError("public worker drain expired")
    if failed:
        raise PublicFeedError("public worker retried during shutdown")


@asynccontextmanager
async def observe_feeds(engine: Engine, depth_engine: Engine) -> AsyncIterator[Feeds]:
    """Borrow two private SQLite stores. The caller owns the deadline and both engines."""
    if (
        engine is depth_engine
        or any(db.dialect.name != "sqlite" for db in (engine, depth_engine))
        or (engine.url.database not in (None, "", ":memory:")
            and engine.url.database == depth_engine.url.database)
    ):
        raise PublicFeedError("expected separate observation and depth databases")
    body_failure: BaseException | None = None
    stage = "setup"
    try:
        # Pin the M3 hour settings independently of the owner's application environment.
        primary = BinancePublicSource()
        candles = MarketFeed(engine, primary, SYMBOLS, True, 241, STALE_SECONDS)
        micro = MicroFeed(engine, primary, SYMBOLS, True, STALE_SECONDS, 24, 100_000)
        depth = DepthFeed(
            depth_engine, primary, SYMBOLS, True, STALE_SECONDS, 24, 10_000, sample_ms=250
        )
        conversion = KrakenPublicAudSource()
        prices = KrakenPublicPriceSource()
        aud = AudReference(
            engine, conversion, True, quote_enabled=True, venues_enabled=True,
            stream_enabled=True, book_enabled=True,
        )
        reference = RedundantReferenceFeed(
            engine, micro, prices, SYMBOLS, True, STALE_SECONDS, 100, OkxPublicPriceSource()
        )
        feeds = Feeds(candles, reference, aud, depth)
        feeds.policy()
        workers: tuple[Run, ...] = (
            candles.run, micro.run, depth.run, aud.run, aud.run_stream,
            *(venue.run for venue in aud.venues),
            aud.book.run, aud.quotes.run, aud.monitor_basis, reference.run,
        )
        async with conversion.lifespan(), prices.lifespan():
            stage = "worker"
            closing = asyncio.Event()
            async with asyncio.TaskGroup() as group:
                tasks = {run: group.create_task(_watch(run, closing)) for run in workers}
                try:
                    yield feeds
                except BaseException as exc:
                    # Preserve the caller's exception outside the group's worker errors.
                    body_failure = exc
                finally:
                    closing.set()
                    await _drain(tasks, candles, micro)
            stage = "shutdown"
    except Exception:
        raise PublicFeedError(f"public feed {stage} failed") from None
    if body_failure is not None:
        raise body_failure
