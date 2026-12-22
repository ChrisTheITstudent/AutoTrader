import asyncio
import json
import time
from collections.abc import AsyncGenerator
from contextlib import aclosing
from typing import Any, Protocol

import httpx
from websockets.exceptions import InvalidStatus

from app.market_data.depth_models import (
    SNAPSHOT_LIMIT,
    DepthDelta,
    DepthSnapshot,
    parse_delta,
    parse_snapshot,
)
from app.market_data.micro_models import AggregateTrade, BookQuote, parse_micro, parse_trade
from app.market_data.models import MINUTE_MS, Candle, FeedError, integer, rest_candle, stream_candle
from app.market_data.ws_client import connect

REST_BASE = "https://data-api.binance.vision"
STREAM_BASE = "wss://data-stream.binance.vision/stream"


def now_ms() -> int:
    return time.time_ns() // 1_000_000


class MarketSource(Protocol):
    async def discover(self, symbols: tuple[str, ...]) -> None: ...
    async def history(self, symbol: str, limit: int) -> list[Candle]: ...
    async def history_range(
        self, symbol: str, start_ms: int, end_ms: int, limit: int,
    ) -> list[Candle]: ...
    def stream(self, symbols: tuple[str, ...]) -> AsyncGenerator[tuple[Candle, int], None]: ...


class BinancePublicSource:
    """Fixed, public-only GET and WebSocket endpoints. No key or order support."""

    async def _get(self, path: str, params: dict[str, str | int]) -> Any:
        async with httpx.AsyncClient(
            base_url=REST_BASE, timeout=10, follow_redirects=False
        ) as client:
            reply = await client.get(path, params=params)
        if reply.status_code in (418, 429, 403, 451):
            delay = 60 if reply.status_code == 429 else 300
            retry = reply.headers.get("Retry-After", "")
            if retry.isdecimal():
                delay = max(delay, int(retry))
            raise FeedError("provider_rate_or_access_limit", delay)
        if reply.status_code != 200:
            raise FeedError(
                f"provider_http_{reply.status_code}", 60 if reply.status_code < 500 else 0
            )
        try:
            return reply.json()
        except ValueError as exc:
            raise FeedError("invalid_provider_json") from exc

    async def discover(self, symbols: tuple[str, ...]) -> None:
        data = await self._get(
            "/api/v3/exchangeInfo", {"symbols": json.dumps(symbols, separators=(",", ":"))}
        )
        if not isinstance(data, dict) or not isinstance(data.get("symbols"), list):
            raise FeedError("invalid_instrument_response")
        available = {
            item.get("symbol") for item in data["symbols"]
            if isinstance(item, dict) and item.get("status") == "TRADING"
            and item.get("isSpotTradingAllowed") is True
        }
        for row in data["symbols"]:
            if (
                isinstance(row, dict) and row.get("symbol") in ("BTCUSDT", "ETHUSDT")
                and row.get("quoteAsset") != "USDT"
            ):
                raise FeedError("unexpected_quote_asset")
        if not set(symbols).issubset(available):
            raise FeedError("instrument_not_available", 300)

    async def history(self, symbol: str, limit: int) -> list[Candle]:
        time_data = await self._get("/api/v3/time", {})
        if not isinstance(time_data, dict):
            raise FeedError("invalid_provider_time")
        received = integer(time_data.get("serverTime"))
        data = await self._get("/api/v3/klines", {
            "symbol": symbol, "interval": "1m", "limit": limit,
        })
        if not isinstance(data, list) or len(data) > limit:
            raise FeedError("invalid_history_response")
        candles = [rest_candle(symbol, row, received) for row in data]
        return [candle for candle in candles if candle.closed]

    async def history_range(
        self, symbol: str, start_ms: int, end_ms: int, limit: int,
    ) -> list[Candle]:
        if not 1 <= limit <= 1000 or end_ms < start_ms:
            raise FeedError("invalid_history_range")
        rows = await self._get("/api/v3/klines", {
            "symbol": symbol, "interval": "1m", "startTime": start_ms,
            "endTime": end_ms + MINUTE_MS - 1, "limit": limit,
        })
        if not isinstance(rows, list) or len(rows) > limit:
            raise FeedError("invalid_history_response")
        current = now_ms()
        return [rest_candle(symbol, row, current) for row in rows]

    async def stream(self, symbols: tuple[str, ...]) -> AsyncGenerator[tuple[Candle, int], None]:
        streams = "/".join(f"{symbol.lower()}@kline_1m" for symbol in symbols)
        async with aclosing(self._messages(streams)) as messages:
            async for message in messages:
                yield stream_candle(message, symbols)

    async def micro_stream(
        self, symbols: tuple[str, ...],
    ) -> AsyncGenerator[AggregateTrade | BookQuote, None]:
        streams = "/".join(
            f"{symbol.lower()}@{kind}"
            for symbol in symbols for kind in ("aggTrade", "bookTicker")
        )
        async with aclosing(self._messages(streams)) as messages:
            async for message in messages:
                yield parse_micro(message, symbols, now_ms())

    async def aggregate_history(
        self, symbol: str, start_id: int, limit: int,
    ) -> list[AggregateTrade]:
        rows = await self._get("/api/v3/aggTrades", {
            "symbol": symbol, "fromId": start_id, "limit": limit,
        })
        if not isinstance(rows, list) or len(rows) > limit:
            raise FeedError("invalid_aggregate_history")
        received = now_ms()
        return [parse_trade(symbol, row, received, websocket=False) for row in rows]

    async def depth_snapshot(self, symbol: str) -> DepthSnapshot:
        data = await self._get("/api/v3/depth", {"symbol": symbol, "limit": SNAPSHOT_LIMIT})
        return parse_snapshot(symbol, data)

    async def depth_stream(self, symbol: str) -> AsyncGenerator[DepthDelta, None]:
        async with aclosing(self._messages(f"{symbol.lower()}@depth@100ms")) as messages:
            async for message in messages:
                yield parse_delta(symbol, message, now_ms())

    async def _messages(self, streams: str) -> AsyncGenerator[Any, None]:
        try:
            async with connect(
                f"{STREAM_BASE}?streams={streams}", ping_interval=None,
                open_timeout=10, close_timeout=3, max_size=131_072, max_queue=16,
            ) as socket:
                while True:
                    raw = await asyncio.wait_for(socket.recv(), timeout=25)
                    try:
                        message = json.loads(raw)
                    except ValueError as exc:
                        raise FeedError("invalid_stream_json") from exc
                    yield message
        except InvalidStatus as exc:
            status = exc.response.status_code
            retry = exc.response.headers.get("Retry-After", "")
            minimum = 60 if status == 429 else 300 if status in (403, 418, 451) else 0
            delay = max(minimum, int(retry) if retry.isdecimal() else 0)
            raise FeedError(f"provider_ws_{status}", delay) from exc
