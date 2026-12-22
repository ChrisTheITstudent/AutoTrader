"""Observe CoinSpot completed orders separately. No accepted prices or trade IDs."""

import argparse
import asyncio
import json
import time
from typing import Any

import httpx

from app.market_data.aud_venues import MAX_TRADE_AGE_MS, fetch, stamp
from app.market_data.models import FeedError, numeric_text
from app.market_data.source import now_ms

URL = "https://www.coinspot.com.au/pubapi/v2/orders/completed/USDT/AUD"


def latest_stamp(payload: Any, received: int) -> int | None:
    """Return only the newest completion time. Both sides may repeat a match."""
    if not isinstance(payload, dict) or payload.get("status") != "ok":
        raise FeedError("candidate_status")
    newest = None
    for side in ("buyorders", "sellorders"):
        rows = payload.get(side)
        if not isinstance(rows, list) or len(rows) > 100:
            raise FeedError("candidate_rows")
        for row in rows:
            if not isinstance(row, dict) or (row.get("coin"), row.get("market")) != (
                "USDT",
                "USDT/AUD",
            ):
                raise FeedError("candidate_pair")
            numeric_text(row.get("rate"))
            numeric_text(row.get("amount"))
            raw = row.get("solddate")
            if not isinstance(raw, str):
                raise FeedError("candidate_time")
            event = stamp(raw)
            if event > received:
                raise FeedError("candidate_future")
            newest = event if newest is None else max(event, newest)
    return newest


async def observe(seconds: int) -> None:
    if not 30 <= seconds <= 3600:
        raise ValueError("Expected 30 to 3600 seconds")
    end = time.monotonic() + seconds
    async with httpx.AsyncClient(timeout=8, follow_redirects=False) as client:
        while time.monotonic() < end:
            delay = 30.0
            try:
                async with asyncio.timeout(12):
                    payload = await fetch(client, URL)
                received = now_ms()
                event = latest_stamp(payload, received)
                row: dict[str, Any] = {
                    "received_ms": received,
                    "event_ms": event,
                    "within_age": event is not None and received - event <= MAX_TRADE_AGE_MS,
                }
            except (
                FeedError,
                ValueError,
                TypeError,
                OverflowError,
                httpx.HTTPError,
                TimeoutError,
            ) as exc:
                delay = max(60.0, exc.retry_after if isinstance(exc, FeedError) else 0)
                row = {"received_ms": now_ms(), "error": type(exc).__name__}
            print(json.dumps(row), flush=True)
            await asyncio.sleep(min(delay, max(0, end - time.monotonic())))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=int, default=1800)
    asyncio.run(observe(parser.parse_args().seconds))
