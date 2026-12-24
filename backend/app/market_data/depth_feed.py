"""Public depth workers isolate symbols and never publish a desynchronised book."""
import asyncio
import logging
import time
from collections.abc import AsyncGenerator
from contextlib import aclosing
from typing import Any, Protocol

import httpx
from sqlalchemy.engine import Engine

from app.db import record_event
from app.market_data.depth_models import DepthDelta, DepthSnapshot, LocalBook
from app.market_data.depth_storage import prune_depth, save_depth
from app.market_data.models import FeedError
from app.market_data.source import now_ms

logger = logging.getLogger(__name__)
SAMPLE_SECONDS = 5
MAX_SNAPSHOT_ATTEMPTS = 3


class DepthSource(Protocol):
    async def depth_snapshot(self, symbol: str) -> DepthSnapshot: ...
    def depth_stream(self, symbol: str) -> AsyncGenerator[DepthDelta, None]: ...


async def audit(engine: Engine, event: str, detail: dict[str, Any]) -> None:
    try:
        await asyncio.to_thread(record_event, engine, event, detail)
    except Exception:
        logger.warning("depth_audit_unavailable")


class DepthRefresh:
    """Catch up a replacement snapshot while a validated book is still usable."""

    def __init__(self, source: DepthSource, symbol: str) -> None:
        self.source, self.symbol = source, symbol
        self.task: asyncio.Task[DepthSnapshot] | None = None
        self.buffer: list[DepthDelta] = []
        self.next_attempt = time.monotonic() + 60

    async def close(self) -> None:
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
            self.task = None
        self.buffer.clear()

    def advance(self, book: LocalBook, event: DepthDelta) -> LocalBook:
        # Only invoked after the original book accepts this delta. A sequence
        # gap always terminates the cycle, even with a pending snapshot.
        if self.task is None:
            if min(len(book.bids), len(book.asks)) < 300 and time.monotonic() >= self.next_attempt:
                self.task = asyncio.create_task(self.source.depth_snapshot(self.symbol))
                self.next_attempt = time.monotonic() + 60
            return book
        if len(self.buffer) < 128:
            self.buffer.append(event)
        elif not self.task.done():
            return book
        if not self.task.done():
            return book
        try:
            snapshot = self.task.result()
        except (TimeoutError, httpx.TransportError) as exc:
            self.task = None
            self.buffer.clear()
            logger.warning("depth_refresh_skipped: %s", type(exc).__name__)
            return book
        if snapshot.symbol != self.symbol:
            raise FeedError("unexpected_depth_symbol")
        if snapshot.last_id >= book.last_id and len(self.buffer) < 128:
            return book
        self.task = None
        pending, self.buffer = self.buffer, []
        if (pending[-1].last_id != book.last_id or snapshot.last_id >= book.last_id
                or snapshot.last_id < pending[0].first_id - 1):
            return book
        replacement = LocalBook(snapshot)
        for update in pending:
            replacement.apply(update)
        if replacement.last_id != book.last_id:
            raise FeedError("depth_refresh_mismatch")
        return replacement


class DepthWorker:
    def __init__(
        self, engine: Engine, source: DepthSource, symbol: str, stale_ms: int, enabled: bool,
        sample_ms: int = SAMPLE_SECONDS * 1000,
    ) -> None:
        self.engine, self.source, self.symbol = engine, source, symbol
        self.sample_seconds = sample_ms / 1000
        self.stale_ms = stale_ms
        self.state = "starting" if enabled else "disabled"
        self.book: LocalBook | None = None
        self.error: str | None = None
        self.resyncs = 0
        self.sequence_gaps = 0
        self.samples = 0
        self.refreshes = 0

    def snapshot(self, current_ms: int) -> dict[str, Any]:
        observation = (
            self.book.observation(current_ms, self.stale_ms)
            if self.state == "streaming" and self.book else None
        )
        return {
            "symbol": self.symbol,
            "state": "stale" if self.state == "streaming" and observation is None else self.state,
            "fresh": observation is not None,
            "book": observation,
            "last_error": self.error,
            "resyncs": self.resyncs,
            "refreshes": self.refreshes,
            "sequence_gaps_this_run": self.sequence_gaps,
            "samples_this_run": self.samples,
        }

    async def cycle(self) -> None:
        self.book = None
        self.state = "synchronising"
        self.error = None
        await audit(self.engine, "depth.synchronising", {"symbol": self.symbol})
        refresh = DepthRefresh(self.source, self.symbol)
        last_sample = 0.0
        ready = False
        started = time.monotonic()
        try:
            # Read the first streamed event before accessing the snapshot. The socket's
            # bounded queue/backpressure retains subsequent updates during the REST request.
            async with aclosing(self.source.depth_stream(self.symbol)) as stream:
                first = await anext(stream)
                for attempt in range(MAX_SNAPSHOT_ATTEMPTS):
                    snapshot = await self.source.depth_snapshot(self.symbol)
                    if snapshot.symbol != self.symbol:
                        raise FeedError("unexpected_depth_symbol")
                    if snapshot.last_id >= first.first_id - 1:
                        break
                    if attempt + 1 < MAX_SNAPSHOT_ATTEMPTS:
                        await asyncio.sleep(1)
                else:
                    raise FeedError("depth_snapshot_too_old")
                book = LocalBook(snapshot)

                async def consume(event: DepthDelta) -> None:
                    nonlocal last_sample, ready, book
                    if not book.apply(event):
                        return
                    replacement = refresh.advance(book, event)
                    if replacement is not book:
                        self.refreshes += 1
                        book = replacement
                        if ready:
                            self.book = book
                        await audit(self.engine, "depth.refreshed", {
                            "symbol": self.symbol, "update_id": book.last_id,
                        })
                    # Validate every change, but only sort and copy levels for a sample.
                    if not book.fresh(now_ms(), self.stale_ms):
                        if ready or time.monotonic() - started > 30:
                            raise FeedError("stale_depth_event")
                        return
                    if not ready:
                        self.book, self.state, ready = book, "streaming", True
                        await audit(self.engine, "depth.ready", {
                            "symbol": self.symbol, "update_id": book.last_id,
                        })
                    current = time.monotonic()
                    if current - last_sample >= self.sample_seconds:
                        # An awaited ready/refresh audit can consume the freshness window.
                        observed = book.observation(now_ms(), self.stale_ms)
                        if observed is None:
                            raise FeedError("stale_depth_event")
                        await asyncio.to_thread(save_depth, self.engine, observed, now_ms())
                        self.samples += 1
                        last_sample = current

                await consume(first)
                async for event in stream:
                    await consume(event)
                raise FeedError("depth_stream_ended")
        finally:
            # Includes exceptions, cancellation, stream end and snapshot failure.
            self.book = None
            self.state = "synchronising"
            await refresh.close()

    async def run(self) -> None:
        delay = 5.0
        while True:
            started = time.monotonic()
            try:
                await self.cycle()
            except asyncio.CancelledError:
                self.state = "stopped"
                raise
            except Exception as exc:
                self.state = "reconnecting"
                self.error = exc.reason if isinstance(exc, FeedError) else type(exc).__name__
                self.resyncs += 1
                if self.error == "depth_sequence_gap":
                    self.sequence_gaps += 1
                if time.monotonic() - started > 60:
                    delay = 5.0
                wait = max(delay, exc.retry_after if isinstance(exc, FeedError) else 0)
                await audit(self.engine, "depth.reconnecting", {
                    "symbol": self.symbol, "reason": self.error, "retry_seconds": wait,
                })
                logger.warning("depth_feed_retry: %s", self.error)
                await asyncio.sleep(wait)
                delay = min(delay * 2, 60)


class DepthFeed:
    def __init__(
        self, engine: Engine, source: DepthSource, symbols: tuple[str, ...], enabled: bool,
        stale_seconds: int, retention_hours: int, row_cap: int,
        sample_ms: int = SAMPLE_SECONDS * 1000,
    ) -> None:
        self.sample_seconds = sample_ms / 1000
        self.engine, self.enabled = engine, enabled
        self.retention_ms = retention_hours * 3_600_000
        self.row_cap = row_cap
        self.workers = [
            DepthWorker(engine, source, symbol, stale_seconds * 1000, enabled, sample_ms)
            for symbol in symbols
        ]

    def snapshot(self) -> dict[str, Any]:
        timestamp = now_ms()
        symbols = [worker.snapshot(timestamp) for worker in self.workers]
        return {
            "enabled": self.enabled,
            "connected": self.enabled and all(item["fresh"] for item in symbols),
            "sample_seconds": self.sample_seconds,
            "retention_hours": self.retention_ms // 3_600_000,
            "row_cap_per_symbol": self.row_cap,
            "symbols": symbols,
        }

    async def maintenance(self) -> None:
        while True:
            try:
                removed = await asyncio.to_thread(
                    prune_depth, self.engine, now_ms() - self.retention_ms, self.row_cap
                )
                if removed:
                    await audit(self.engine, "depth.retention_pruned", {"rows": removed})
            except Exception as exc:
                await audit(self.engine, "depth.retention_failed", {"reason": type(exc).__name__})
                logger.warning("depth_retention_failed: %s", type(exc).__name__)
            await asyncio.sleep(60)

    async def run(self) -> None:
        if not self.enabled:
            return
        async with asyncio.TaskGroup() as group:
            group.create_task(self.maintenance())
            for worker in self.workers:
                group.create_task(worker.run())
