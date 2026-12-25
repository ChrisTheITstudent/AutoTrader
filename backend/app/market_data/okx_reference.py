"""OKX public spot aggregate-trade stream: immutable instrument identity, no orders."""

import asyncio
import json
from collections.abc import AsyncGenerator
from typing import Any

import httpx
from websockets.exceptions import InvalidStatus

from app.market_data.micro_models import identifier
from app.market_data.models import FeedError, decimal_text, integer
from app.market_data.reference_models import PAIRS, TERTIARY, PriceObservation
from app.market_data.source import now_ms
from app.market_data.ws_client import connect

WS_URL = "wss://ws.okx.com/ws/v5/public"


def native_pair(symbol: str) -> str:
    if symbol not in PAIRS:
        raise FeedError("unsupported_reference_instrument")
    return f"{PAIRS[symbol][0]}-USDT"


def verify_pair(symbol: str, payload: Any) -> None:
    try:
        if payload["code"] != "0" or len(payload["data"]) != 1:
            raise FeedError("okx_metadata_error", 60)
        row = payload["data"][0]
        if (
            row["instId"] != native_pair(symbol)
            or row["instType"] != "SPOT"
            or row["baseCcy"] != PAIRS[symbol][0]
            or row["quoteCcy"] != "USDT"
            or row["state"] != "live"
        ):
            raise FeedError("okx_pair_mismatch", 60)
    except (KeyError, TypeError, AttributeError, IndexError) as exc:
        raise FeedError("invalid_okx_metadata", 60) from exc


def unsigned_text(value: Any, *, trade_id: bool = False) -> int:
    if not isinstance(value, str) or not value.isascii() or not value.isdecimal():
        raise FeedError("invalid_okx_integer")
    if len(value) > 19:
        raise FeedError("invalid_okx_integer")
    return identifier(int(value)) if trade_id else integer(int(value))


def parse_trades(symbol: str, payload: Any, received_ms: int) -> list[PriceObservation]:
    try:
        native = native_pair(symbol)
        if payload["arg"] != {"channel": "trades", "instId": native}:
            raise FeedError("okx_stream_pair_mismatch")
        rows = payload["data"]
        if not isinstance(rows, list) or not 1 <= len(rows) <= 1000:
            raise FeedError("invalid_okx_trades")
        observations: dict[int, PriceObservation] = {}
        for row in rows:
            if row["instId"] != native:
                raise FeedError("okx_stream_pair_mismatch")
            traded = unsigned_text(row["ts"])
            if traded > received_ms + 5000:
                raise FeedError("future_okx_trade")
            item = PriceObservation(
                TERTIARY, symbol, native, PAIRS[symbol][0], "USDT", "aggregate_trade",
                unsigned_text(row["tradeId"], trade_id=True), traded, received_ms,
                decimal_text(row["px"], positive=True),
            )
            if not observations.setdefault(item.trade_id, item).same_trade(item):
                raise FeedError("conflicting_reference_trade")
        return sorted(observations.values(), key=lambda item: (item.trade_ms, item.trade_id))
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        raise FeedError("invalid_okx_trade") from exc


class OkxPublicPriceSource:
    async def discover(self, symbol: str) -> None:
        async with httpx.AsyncClient(
            base_url="https://www.okx.com", timeout=10, follow_redirects=False
        ) as client:
            reply = await client.get(
                "/api/v5/public/instruments",
                params={"instType": "SPOT", "instId": native_pair(symbol)},
            )
        if reply.status_code != 200:
            retry = reply.headers.get("Retry-After", "")
            minimum = 300 if reply.status_code in (403, 418, 451) else 60
            raise FeedError(
                "okx_metadata_http_error",
                max(minimum, int(retry) if retry.isdecimal() else 0),
            )
        verify_pair(symbol, reply.json())

    async def stream(self, symbol: str) -> AsyncGenerator[PriceObservation, None]:
        arg = {"channel": "trades", "instId": native_pair(symbol)}
        try:
            async with connect(
                WS_URL, open_timeout=10, close_timeout=3, max_size=256_000, max_queue=32,
                ping_interval=20, ping_timeout=10,
            ) as ws:
                await ws.send(json.dumps({"op": "subscribe", "args": [arg]}))
                async with asyncio.timeout(10):
                    raw = await ws.recv()
                    message = json.loads(raw)
                    if message.get("event") != "subscribe" or message.get("arg") != arg:
                        raise FeedError("okx_subscription_rejected", 60)
                while True:
                    try:
                        raw = await asyncio.wait_for(ws.recv(), timeout=20)
                    except TimeoutError:
                        await ws.send("ping")
                        raw = await asyncio.wait_for(ws.recv(), timeout=10)
                    if raw == "pong":
                        continue
                    message = json.loads(raw)
                    if message.get("event"):
                        raise FeedError("okx_stream_control_error", 60)
                    for item in parse_trades(symbol, message, now_ms()):
                        yield item
        except InvalidStatus as exc:
            status = exc.response.status_code
            retry = exc.response.headers.get("Retry-After", "")
            delay = 300 if status in (403, 418, 451) else 60
            raise FeedError(
                "okx_stream_http_error", max(delay, int(retry) if retry.isdecimal() else 0)
            ) from exc
