"""Opt-in public-only capture of simultaneous Kraken ticker and book frames."""

import argparse
import asyncio
import json
import time
from pathlib import Path

from app.market_data.aud_quote import PAIR, SUBSCRIBE
from app.market_data.ws_client import connect
from scripts.aud_evidence import Journal
from scripts.review_evidence import parse, require

BOOK = {"channel": "book", "depth": 10, "snapshot": True}
LIMIT = 64 * 1024 * 1024


async def capture(seconds: int) -> None:
    require(60 <= seconds <= 3600)
    Path("logs").mkdir(mode=0o700, exist_ok=True)
    journal = Journal(Path("logs/kraken-shadow"))
    print(journal.path, flush=True)
    journal.write("start", {"seconds": seconds})
    async with connect(
        "wss://ws.kraken.com/v2", open_timeout=10, close_timeout=2, max_size=65536, max_queue=16
    ) as ws:
        for params in (SUBSCRIBE, BOOK):
            await ws.send(
                json.dumps({"method": "subscribe", "params": {**params, "symbol": [PAIR]}})
            )
        start = time.monotonic_ns()
        frames = 0
        while True:
            remaining = seconds - (time.monotonic_ns() - start) / 1e9
            if remaining <= 0:
                break
            try:
                raw = await asyncio.wait_for(ws.recv(), min(12, remaining))
            except TimeoutError:
                if remaining > 12:
                    raise
                break
            elapsed = time.monotonic_ns() - start
            if elapsed >= seconds * 1_000_000_000:
                break
            if not isinstance(raw, str):
                raise ValueError("Expected a text frame")
            msg = parse(raw.encode())
            if msg.get("channel") == "status":
                require(msg["data"][0]["system"] == "online")
                raw = '{"channel":"status","online":true}'
            elif msg.get("channel") != "heartbeat" and msg.get("method") != "subscribe":
                require(msg["channel"] in ("ticker", "book"))
            # Reserve space for escaping, per-frame metadata and the final record.
            require(len(json.dumps(raw)) < 149000)
            require(journal.path.stat().st_size < LIMIT - 150000)
            journal.write("frame", {"elapsed_ns": elapsed, "raw": raw})
            frames += 1
        duration = time.monotonic_ns() - start
        require(seconds * 10**9 <= duration < (seconds + 1) * 10**9)
        journal.write("final", {"frames": frames, "elapsed_ns": duration})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=int, default=300)
    asyncio.run(capture(parser.parse_args().seconds))
