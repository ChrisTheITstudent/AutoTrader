"""Read-only USDT/AUD book and trade observations. No qualification output."""

import argparse
import asyncio
import json
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

import httpx
from websockets.exceptions import WebSocketException

from app.market_data.aud_venues import (
    BTC_BASE,
    BTCM,
    OKX,
    OKX_BASE,
    OKX_TRADES,
    fetch,
    latest,
    stamp,
)
from app.market_data.models import FeedError
from app.market_data.source import now_ms
from app.market_data.ws_client import connect

URLS = {
    "btc_book": BTC_BASE + "/USDT-AUD/orderbook?level=1",
    "okx_book": OKX_BASE + "market/books?instId=USDT-AUD&sz=5",
    BTCM: BTC_BASE + "/USDT-AUD/trades?limit=10",
    OKX: OKX_TRADES,
}
Row = dict[str, Any]


def snapshot(data: Row) -> Row:
    if (
        data["marketId"] != "USDT-AUD"
        or data["messageType"] != "orderbookUpdate"
        or data.get("snapshot") is not True
    ):
        raise ValueError("Expected initial full snapshot")
    return {
        "snapshot_id": data["snapshotId"],
        "event_ms": stamp(data["timestamp"]),
        "bids": data["bids"][:5],
        "asks": data["asks"][:5],
    }


async def capture(client: httpx.AsyncClient, key: str, timestamped: bool = False) -> Row:
    start = now_ms()
    try:
        async with asyncio.timeout(12):
            if timestamped and key == "btc_book":
                async with connect(
                    "wss://socket.btcmarkets.net/v2",
                    open_timeout=8,
                    close_timeout=2,
                    max_size=262144,
                ) as ws:
                    await ws.send(
                        json.dumps(
                            {
                                "messageType": "subscribe",
                                "marketIds": ["USDT-AUD"],
                                "channels": ["orderbookUpdate"],
                            }
                        )
                    )
                    message = await ws.recv()
                    end = now_ms()
                    data = snapshot(json.loads(message))
                    if len(json.dumps(data, allow_nan=False)) > 12000:
                        raise ValueError("Oversized snapshot")
                    return {"start": start, "end": end, "data": data}
            data = await fetch(client, URLS[key])
        end = now_ms()
        if key in (BTCM, OKX):
            value = asdict(latest(key, data, end))
        else:
            if key == "btc_book":
                if data["marketId"] != "USDT-AUD":
                    raise ValueError("Wrong pair")
                book = data
                meta = {"snapshot_id": book["snapshotId"]}
            else:
                if data["code"] != "0":
                    raise ValueError("No OKX book")
                (book,) = data["data"]
                meta = {"event_ms": book["ts"]}
            value = {**meta, "bids": book["bids"][:5], "asks": book["asks"][:5]}
        if len(json.dumps(value, allow_nan=False)) > 12000:
            raise ValueError("Oversized summary")
        return {"start": start, "end": end, "data": value}
    except (
        httpx.HTTPError,
        WebSocketException,
        OSError,
        FeedError,
        KeyError,
        ValueError,
        TypeError,
        IndexError,
        OverflowError,
        ArithmeticError,
    ) as exc:
        return {
            "error": type(exc).__name__,
            "retry": max(60, exc.retry_after if isinstance(exc, FeedError) else 0),
        }


async def observe(path: Path, samples: int, timestamped: bool = False) -> None:
    if not 1 <= samples <= 120:
        raise ValueError("Expected 1 to 120 samples")
    async with httpx.AsyncClient(timeout=8, follow_redirects=False) as client:
        with path.open("x", encoding="utf-8") as output:
            for index in range(samples):
                start = time.monotonic()
                readings = await asyncio.gather(
                    *(capture(client, key, timestamped) for key in URLS)
                )
                record = dict(zip(URLS, readings, strict=True))
                print(
                    json.dumps(dict(index=index, samples=samples, readings=record)),
                    file=output,
                    flush=True,
                )
                if index + 1 < samples:
                    delay = max(
                        30 - (time.monotonic() - start), *(row.get("retry", 0) for row in readings)
                    )
                    await asyncio.sleep(delay)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--samples", type=int, default=20)
    parser.add_argument("--timestamped", action="store_true", help="Use BTC Markets WS snapshots")
    args = parser.parse_args()
    asyncio.run(observe(args.path, args.samples, args.timestamped))
