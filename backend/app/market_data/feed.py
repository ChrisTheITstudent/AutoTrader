import asyncio
import logging
from contextlib import aclosing
from typing import Any

from sqlalchemy.engine import Engine

from app.db import record_event
from app.market_data.models import MINUTE_MS, SOURCE, Candle, FeedError
from app.market_data.source import MarketSource, now_ms
from app.market_data.storage import latest_open, save_closed

logger = logging.getLogger(__name__)
MAX_CANDLE_REPAIR = 2000


class MarketFeed:
    def __init__(
        self, engine: Engine, source: MarketSource, symbols: tuple[str, ...],
        enabled: bool, history_limit: int, stale_seconds: int,
    ) -> None:
        self.engine = engine
        self.source = source
        self.symbols = symbols
        self.enabled = enabled
        self.history_limit = history_limit
        self.stale_ms = stale_seconds * 1000
        self.state = "starting" if enabled else "disabled"
        self.error: str | None = None
        self.prices: dict[str, tuple[Candle, int, int]] = {}
        self.last_closed: dict[str, int] = {}
        self.reconnects = 0
        self.history_gap_detected = False
        self.repaired_candles = 0
        self.had_fresh_data = False

    def snapshot(self, timestamp: int | None = None) -> dict[str, Any]:
        current = now_ms() if timestamp is None else timestamp
        data: list[dict[str, Any]] = []
        for symbol in self.symbols:
            item = self.prices.get(symbol)
            fresh = bool(
                item and self.state == "streaming" and
                -5_000 <= current - item[1] <= self.stale_ms and
                0 <= current - item[2] <= self.stale_ms
            )
            data.append({
                "symbol": symbol, "price": item[0].close if item else None,
                "event_ms": item[1] if item else None, "received_ms": item[2] if item else None,
                "fresh": fresh, "latest_closed_open_ms": self.last_closed.get(symbol),
            })
        connected = self.enabled and self.state == "streaming" and all(
            item["fresh"] for item in data
        )
        return {
            "source": SOURCE, "enabled": self.enabled, "state": (
                "stale" if self.state == "streaming" and not connected else self.state
            ), "connected": connected, "last_error": self.error, "reconnects": self.reconnects,
            "history_gap_detected": self.history_gap_detected,
            "repaired_candles_this_run": self.repaired_candles, "symbols": data,
        }

    async def _audit(self, event: str, details: dict[str, Any]) -> None:
        try:
            await asyncio.to_thread(record_event, self.engine, event, details)
        except Exception:
            logger.warning("market_feed_audit_unavailable")

    async def _backfill(self, symbol: str) -> None:
        candles = await self.source.history(symbol, self.history_limit)
        if not candles or any(not c.closed or c.symbol != symbol for c in candles):
            raise FeedError("history_unavailable")
        if any(
            b.open_ms - a.open_ms != MINUTE_MS for a, b in zip(candles, candles[1:], strict=False)
        ):
            raise FeedError("history_not_contiguous")
        previous = await asyncio.to_thread(latest_open, self.engine, symbol)
        if previous is not None and candles[0].open_ms > previous + MINUTE_MS:
            first = candles[0].open_ms
            missing = (first - previous) // MINUTE_MS - 1
            repaired: list[Candle] = []
            if missing <= MAX_CANDLE_REPAIR:
                for offset in range(0, missing, 1000):
                    count = min(1000, missing - offset)
                    start = previous + (offset + 1) * MINUTE_MS
                    end = start + (count - 1) * MINUTE_MS
                    page = await self.source.history_range(symbol, start, end, count)
                    if len(page) != count or any(
                        c.symbol != symbol or not c.closed or c.open_ms != start + i * MINUTE_MS
                        for i, c in enumerate(page)
                    ):
                        break
                    repaired.extend(page)
            if len(repaired) == missing:
                await asyncio.to_thread(save_closed, self.engine, repaired)
                self.repaired_candles += len(repaired)
                await self._audit("market.history_gap_repaired", {
                    "symbol": symbol, "candles": missing,
                })
            else:
                self.history_gap_detected = True
                await self._audit("market.history_gap", {
                    "symbol": symbol, "previous_open_ms": previous,
                    "next_open_ms": first, "missing": missing,
                })
        await asyncio.to_thread(save_closed, self.engine, candles)
        self.last_closed[symbol] = max(candles[-1].open_ms, previous or 0)
        await self._audit("market.backfill", {"symbol": symbol, "candles": len(candles)})

    async def _bridge_one_minute(self, previous: int, candle: Candle, event_ms: int) -> None:
        """Repair a single missed close without advancing the stream on partial evidence."""
        symbol = candle.symbol
        self.prices.pop(symbol, None)
        missing = previous + MINUTE_MS
        if candle.open_ms != missing + MINUTE_MS or candle.close_ms > event_ms:
            raise FeedError("stream_history_gap")
        async with asyncio.timeout(min(5.0, self.stale_ms / 1000)):
            rows = await self.source.history_range(symbol, missing, missing, 1)
        if (len(rows) != 1 or rows[0].symbol != symbol or rows[0].open_ms != missing
                or not rows[0].closed or rows[0].close_ms >= now_ms()):
            raise FeedError("stream_history_gap")
        await asyncio.to_thread(save_closed, self.engine, rows, "rest")
        self.repaired_candles += 1
        await self._audit("market.stream_gap_repaired", {"symbol": symbol, "open_ms": missing})
        if not -5000 <= now_ms() - event_ms <= self.stale_ms:
            raise FeedError("stale_or_future_event")

    async def accept(self, candle: Candle, event_ms: int) -> None:
        current = now_ms()
        if candle.symbol not in self.symbols:
            raise FeedError("unexpected_symbol")
        if not -5_000 <= current - event_ms <= self.stale_ms:
            raise FeedError("stale_or_future_event")
        existing = self.prices.get(candle.symbol)
        if candle.closed:
            previous = self.last_closed.get(candle.symbol)
            if previous is not None and candle.open_ms > previous + MINUTE_MS:
                await self._bridge_one_minute(previous, candle, event_ms)
            await asyncio.to_thread(save_closed, self.engine, [candle], "websocket")
            self.last_closed[candle.symbol] = max(candle.open_ms, previous or 0)
        if existing is None or event_ms >= existing[1]:
            self.prices[candle.symbol] = (candle, event_ms, current)

    async def cycle(self) -> None:
        self.state = "backfilling"
        self.prices.clear()
        await self.source.discover(self.symbols)
        for symbol in self.symbols:
            await self._backfill(symbol)
        self.state = "streaming"
        self.error = None
        await self._audit("market.stream_connecting", {"symbols": list(self.symbols)})
        started = now_ms()
        async with aclosing(self.source.stream(self.symbols)) as stream:
            async for candle, event_ms in stream:
                await self.accept(candle, event_ms)
                connected = self.snapshot()["connected"]
                if not connected and (self.had_fresh_data or now_ms() - started > 30_000):
                    raise FeedError("symbol_stream_stale")
                if connected and not self.had_fresh_data:
                    self.had_fresh_data = True
                    await self._audit("market.stream_ready", {"symbols": list(self.symbols)})
        raise FeedError("stream_ended")

    async def run(self) -> None:
        if not self.enabled:
            return
        delay = 2.0
        while True:
            self.had_fresh_data = False
            try:
                await self.cycle()
            except asyncio.CancelledError:
                self.state = "stopped"
                raise
            except Exception as exc:
                self.state = "reconnecting"
                self.error = exc.reason if isinstance(exc, FeedError) else type(exc).__name__
                self.reconnects += 1
                if self.had_fresh_data:
                    delay = 2.0
                wait = max(delay, exc.retry_after if isinstance(exc, FeedError) else 0)
                logger.warning("market_feed_retry: %s; wait=%s", self.error, wait)
                await self._audit("market.reconnecting", {
                    "reason": self.error, "retry_seconds": wait,
                })
                await asyncio.sleep(wait)
                delay = min(delay * 2, 60)
