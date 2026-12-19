"""Optional higher-resolution public collector; independent of candle health."""
import asyncio
import logging
import time
from collections.abc import AsyncGenerator
from contextlib import aclosing, suppress
from dataclasses import asdict
from typing import Any, Protocol

from sqlalchemy.engine import Engine

from app.db import record_event
from app.market_data.micro_models import AggregateTrade, BookQuote
from app.market_data.micro_storage import last_trade_id, prune_micro, save_micro
from app.market_data.models import FeedError
from app.market_data.source import now_ms

logger = logging.getLogger(__name__)
BATCH_SIZE = 256
MAX_REPAIR = 1000


class MicroSource(Protocol):
    def micro_stream(
        self, symbols: tuple[str, ...],
    ) -> AsyncGenerator[AggregateTrade | BookQuote, None]: ...
    async def aggregate_history(
        self, symbol: str, start_id: int, limit: int,
    ) -> list[AggregateTrade]: ...


class MicroFeed:
    def __init__(
        self, engine: Engine, source: MicroSource, symbols: tuple[str, ...],
        enabled: bool, stale_seconds: int, retention_hours: int, row_cap: int,
    ) -> None:
        self.engine, self.source, self.symbols = engine, source, symbols
        self.enabled = enabled
        self.stale_ms = stale_seconds * 1000
        self.retention_ms = retention_hours * 3_600_000
        self.row_cap = row_cap
        self.state = "starting" if enabled else "disabled"
        self.error: str | None = None
        self.reconnects = 0
        self.gaps = 0
        self.repaired = 0
        self.latest_trades: dict[str, AggregateTrade] = {}
        self.quotes: dict[str, BookQuote] = {}
        self.checkpoints: dict[str, int] = {}
        self.pending: list[AggregateTrade] = []
        self.last_flush = time.monotonic()
        self.last_sample = 0.0
        self.last_prune = 0.0

    def snapshot(self, timestamp: int | None = None) -> dict[str, Any]:
        current = now_ms() if timestamp is None else timestamp
        symbols = []
        for symbol in self.symbols:
            trade, quote = self.latest_trades.get(symbol), self.quotes.get(symbol)
            trade_fresh = bool(
                trade and self.state == "streaming" and trade.event_ms is not None
                and -5000 <= current - trade.event_ms <= self.stale_ms
                and -5000 <= current - trade.trade_ms <= self.stale_ms
                and 0 <= current - trade.received_ms <= self.stale_ms
            )
            quote_fresh = bool(
                quote and self.state == "streaming"
                and 0 <= current - quote.received_ms <= self.stale_ms
            )
            symbols.append({
                "symbol": symbol, "trade": asdict(trade) if trade else None,
                "quote": asdict(quote) if quote else None,
                "trade_fresh": trade_fresh, "quote_fresh": quote_fresh,
            })
        connected = self.enabled and self.state == "streaming" and all(
            item["trade_fresh"] and item["quote_fresh"] for item in symbols
        )
        return {
            "enabled": self.enabled, "connected": connected,
            "state": "stale" if self.state == "streaming" and not connected else self.state,
            "last_error": self.error,
            "reconnects": self.reconnects, "unrepaired_gaps_this_run": self.gaps,
            "repaired_trades_this_run": self.repaired,
            "retention_hours": self.retention_ms // 3_600_000, "row_cap_per_symbol": self.row_cap,
            "symbols": symbols,
        }

    async def audit(self, event: str, details: dict[str, Any]) -> None:
        try:
            await asyncio.to_thread(record_event, self.engine, event, details)
        except Exception:
            logger.warning("micro_audit_unavailable")

    async def flush(self, *, force: bool = False) -> None:
        current = time.monotonic()
        sample = force or current - self.last_sample >= 1
        quotes = [
            q for q in self.quotes.values()
            if 0 <= now_ms() - q.received_ms <= self.stale_ms
        ] if sample else []
        if self.pending or quotes:
            await asyncio.to_thread(save_micro, self.engine, self.pending.copy(), quotes)
            self.pending.clear()
        if sample and quotes:
            self.last_sample = current
        self.last_flush = current
        if force or current - self.last_prune >= 60:
            removed = await asyncio.to_thread(
                prune_micro, self.engine, now_ms() - self.retention_ms, self.row_cap
            )
            self.last_prune = current
            if any(count > 0 for count in removed.values()):
                await self.audit("micro.retention_pruned", removed)

    async def accept(self, event: AggregateTrade | BookQuote) -> None:
        if event.symbol not in self.symbols:
            raise FeedError("unexpected_symbol")
        if isinstance(event, BookQuote):
            old = self.quotes.get(event.symbol)
            if old is None or event.update_id > old.update_id:
                self.quotes[event.symbol] = event
            return
        if event.event_ms is None or not -5000 <= now_ms() - event.event_ms <= self.stale_ms:
            raise FeedError("stale_trade_event")
        previous = self.checkpoints.get(event.symbol)
        if previous is not None:
            if event.trade_id <= previous:
                return
            missing = event.trade_id - previous - 1
            if missing:
                await self.flush()
                repaired = []
                if missing <= MAX_REPAIR:
                    repaired = await self.source.aggregate_history(
                        event.symbol, previous + 1, missing
                    )
                if (
                    len(repaired) == missing
                    and all(
                        trade.symbol == event.symbol and trade.trade_id == previous + i + 1
                        for i, trade in enumerate(repaired)
                    )
                ):
                    await asyncio.to_thread(save_micro, self.engine, repaired, [])
                    self.repaired += len(repaired)
                    await self.audit("micro.trade_gap_repaired", {
                        "symbol": event.symbol, "count": missing,
                    })
                else:
                    self.gaps += 1
                    await self.audit("micro.trade_gap", {
                        "symbol": event.symbol, "previous_id": previous,
                        "next_id": event.trade_id, "missing": missing,
                    })
        self.checkpoints[event.symbol] = event.trade_id
        self.latest_trades[event.symbol] = event
        self.pending.append(event)

    async def cycle(self) -> None:
        self.latest_trades.clear()
        self.quotes.clear()
        self.checkpoints.clear()
        await self.flush(force=True)
        for symbol in self.symbols:
            previous = await asyncio.to_thread(last_trade_id, self.engine, symbol)
            if previous is not None:
                self.checkpoints[symbol] = previous
        self.state, self.error = "streaming", None
        ready = False
        await self.audit("micro.stream_connecting", {"symbols": list(self.symbols)})
        async with aclosing(self.source.micro_stream(self.symbols)) as stream:
            pending: asyncio.Task[AggregateTrade | BookQuote] | None = None

            async def next_event() -> AggregateTrade | BookQuote:
                return await anext(stream)

            try:
                while True:
                    if pending is None:
                        pending = asyncio.create_task(next_event())
                    done, _ = await asyncio.wait({pending}, timeout=1)
                    if done:
                        event = pending.result()
                        pending = None
                        await self.accept(event)
                        if not ready and self.snapshot()["connected"]:
                            ready = True
                            await self.audit("micro.stream_ready", {"symbols": list(self.symbols)})
                    if len(self.pending) >= BATCH_SIZE or time.monotonic() - self.last_flush >= 1:
                        await self.flush()
            finally:
                if pending is not None:
                    pending.cancel()
                    with suppress(asyncio.CancelledError, Exception):
                        await pending
                await self.flush(force=True)

    async def run(self) -> None:
        if not self.enabled:
            return
        delay = 2.0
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
                self.reconnects += 1
                if time.monotonic() - started > 60:
                    delay = 2.0
                wait = max(delay, exc.retry_after if isinstance(exc, FeedError) else 0)
                await self.audit(
                    "micro.reconnecting", {"reason": self.error, "retry_seconds": wait}
                )
                logger.warning("micro_feed_retry: %s", self.error)
                await asyncio.sleep(wait)
                delay = min(delay * 2, 60)
