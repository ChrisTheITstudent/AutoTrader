"""Public Kraken USDT/AUD trades. Two transports, one source of liquidity."""

import asyncio
import json
from collections import deque
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from app.market_data.aud_venues import stamp
from app.market_data.micro_models import identifier
from app.market_data.models import FeedError, integer, numeric_text
from app.market_data.source import now_ms
from app.market_data.ws_client import connect

PAIR = "USDT/AUD"


@dataclass(frozen=True, slots=True)
class AudRate:
    trade_id: int
    trade_ms: int
    received_ms: int
    aud_per_usdt: str


def parse_frame(message: dict[str, Any], received: int) -> list[AudRate]:
    try:
        rows = message["data"]
        if (
            message["channel"] != "trade"
            or message["type"] not in ("snapshot", "update")
            or not isinstance(rows, list)
            or not 1 <= len(rows) <= 1000
        ):
            raise FeedError("invalid_aud_frame")
        trades: dict[int, AudRate] = {}
        for row in rows:
            if row["symbol"] != PAIR or row["side"] not in ("buy", "sell"):
                raise FeedError("unexpected_aud_instrument")
            numeric_text(row["qty"])
            trade = AudRate(
                identifier(row["trade_id"]),
                integer(stamp(row["timestamp"])),
                integer(received),
                numeric_text(row["price"]),
            )
            if trade.trade_ms > received + 5000:
                raise FeedError("future_aud_trade")
            if not same_trade(trades.setdefault(trade.trade_id, trade), trade):
                raise FeedError("conflicting_kraken_trade")
        ordered = sorted(trades.values(), key=lambda t: t.trade_id)
        if any(b.trade_ms < a.trade_ms for a, b in zip(ordered, ordered[1:], strict=False)):
            raise FeedError("aud_stream_regressed")
        return ordered
    except (KeyError, TypeError, ValueError, OverflowError, AttributeError) as exc:
        raise FeedError("invalid_aud_frame") from exc


async def stream_trades() -> AsyncGenerator[tuple[AudRate, bool]]:
    async with connect(
        "wss://ws.kraken.com/v2", open_timeout=10, close_timeout=2, max_size=262144, max_queue=16
    ) as ws:
        params = {"channel": "trade", "symbol": [PAIR], "snapshot": True}
        await ws.send(json.dumps({"method": "subscribe", "params": params}))
        ready = online = started = False
        deadline = asyncio.get_running_loop().time() + 20
        while True:
            async with asyncio.timeout_at(None if started else deadline):
                frame = await asyncio.wait_for(ws.recv(), 12)
            msg = json.loads(frame, parse_float=Decimal)
            if msg.get("channel") == "status":
                if msg["data"][0]["system"] != "online":
                    raise FeedError("kraken_offline")
                online = True
                continue
            if msg.get("method") == "subscribe":
                if msg.get("success") is not True or msg.get("result") != {
                    **params,
                    "symbol": PAIR,
                }:
                    raise FeedError("aud_subscription_rejected", 60)
                ready = True
                continue
            if msg.get("channel") == "heartbeat":
                continue
            snapshot = msg.get("type") == "snapshot"
            if not ready or not online or snapshot == started:
                raise FeedError("unexpected_aud_sequence")
            batch = parse_frame(msg, now_ms())
            started = True
            for trade in batch[-1:] if snapshot else batch:
                yield trade, snapshot


def same_trade(a: AudRate, b: AudRate) -> bool:
    return (
        a.trade_id == b.trade_id
        and a.trade_ms == b.trade_ms
        and Decimal(a.aud_per_usdt) == Decimal(b.aud_per_usdt)
    )


class Detection:
    """Bounded first receipts. Exclude initial snapshots and duplicate refreshes."""

    def __init__(self) -> None:
        self.pending: dict[int, dict[str, int]] = {}
        self.last = {"rest": -1, "stream": -1}
        self.delay: deque[int] = deque(maxlen=4096)
        self.lead: deque[int] = deque(maxlen=4096)

    def record(self, rate: AudRate, transport: str, snapshot: bool = False) -> None:
        if rate.trade_id <= self.last[transport]:
            return
        self.last[transport] = rate.trade_id
        if snapshot:
            return
        if transport == "stream":
            self.delay.append(rate.received_ms - rate.trade_ms)
        receipts = self.pending.setdefault(rate.trade_id, {})
        receipts[transport] = rate.received_ms
        if len(receipts) == 2:
            self.lead.append(receipts["rest"] - receipts["stream"])
            del self.pending[rate.trade_id]
        if len(self.pending) > 4096:
            del self.pending[next(iter(self.pending))]

    def report(self) -> dict[str, int | None]:
        def percentile(values: deque[int], pct: int) -> int | None:
            return sorted(values)[(len(values) * pct - 1) // 100] if values else None

        return {
            "updates": len(self.delay),
            "matched": len(self.lead),
            "stream_first": sum(v > 0 for v in self.lead),
            "stream_age_p50_ms": percentile(self.delay, 50),
            "stream_age_p95_ms": percentile(self.delay, 95),
            "rest_minus_stream_p50_ms": percentile(self.lead, 50),
        }
