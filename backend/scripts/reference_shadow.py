"""Standalone public trade comparison. Never register a source or provide prices to the app."""

import argparse
import asyncio
import json
import re
import time
from contextlib import aclosing
from dataclasses import asdict, dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx

from app.market_data.micro_models import AggregateTrade, identifier, parse_micro
from app.market_data.models import decimal_text, integer
from app.market_data.okx_reference import OkxPublicPriceSource
from app.market_data.source import STREAM_BASE, BinancePublicSource, now_ms
from app.market_data.ws_client import connect
from scripts.aud_evidence import Journal
from scripts.review_evidence import parse, require

PAIRS = {"BTC_USDT": "BTCUSDT", "ETH_USDT": "ETHUSDT"}
SYMBOLS = tuple(PAIRS.values())
VENUES = ("binance", "okx", "gate")
STEP_MS = 2000
WARMUP_MS = 10_000


@dataclass(frozen=True)
class Trade:
    venue: str
    symbol: str
    trade_id: int
    trade_ms: int
    received_ms: int
    price: str

    def __post_init__(self) -> None:
        require(self.venue in VENUES and self.symbol in SYMBOLS)
        identifier(self.trade_id)
        require(0 < integer(self.trade_ms) <= integer(self.received_ms) + 5000)
        decimal_text(self.price, positive=True)


class Latest:
    def __init__(self) -> None:
        self.rows: dict[tuple[str, str], Trade] = {}

    def observe(self, row: Trade) -> None:
        key = row.venue, row.symbol
        old = self.rows.get(key)
        if old:
            if row.trade_id == old.trade_id:
                require(row.trade_ms == old.trade_ms and Decimal(row.price) == Decimal(old.price))
                return
            require(row.trade_id > old.trade_id and row.trade_ms >= old.trade_ms)
            require(row.received_ms >= old.received_ms)
        self.rows[key] = row


def verify_gate(pair: str, meta: dict[str, Any]) -> None:
    require(pair in PAIRS and meta.get("id") == pair and meta.get("type") == "normal")
    require(meta.get("base") == pair.split("_")[0] and meta.get("quote") == "USDT")
    require(meta.get("trade_status") == "tradable" and meta.get("st_tag") is False)


async def discover() -> None:
    try:
        await BinancePublicSource().discover(SYMBOLS)
    except httpx.TimeoutException:
        print("Metadata timeout (binance)", flush=True)
        raise
    async with httpx.AsyncClient(timeout=10, follow_redirects=False) as client:
        for pair, symbol in PAIRS.items():
            target = "okx"
            try:
                await OkxPublicPriceSource().discover(symbol)
                target = "gate"
                url = f"https://api.gateio.ws/api/v4/spot/currency_pairs/{pair}"
                response = await client.get(url)
            except httpx.TimeoutException:
                print(f"Metadata timeout ({target} {symbol})", flush=True)
                raise
            require(response.status_code == 200)
            verify_gate(pair, parse(response.content))


def ack(message: dict[str, Any]) -> None:
    require(message.get("channel") == "spot.trades" and message.get("event") == "subscribe")
    require(message.get("payload") == list(PAIRS) and message.get("error") is None)
    require(message.get("result") == {"status": "success"})


def gate_trade(message: dict[str, Any], received: int) -> Trade:
    require(message.get("channel") == "spot.trades" and message.get("event") == "update")
    require(message.get("error") is None and isinstance(message.get("result"), dict))
    row = message["result"]
    pair = row["currency_pair"]
    require(pair in PAIRS and row["stock"] == pair.split("_")[0] and row["money"] == "USDT")
    require(integer(row["trade_mode"]) == 0 and row["side"] in ("buy", "sell"))
    decimal_text(row["amount"], positive=True)
    event = row["create_time_ms"]
    require(isinstance(event, str) and re.fullmatch(r"[0-9]{13}(\.[0-9]{1,9})?", event) is not None)
    traded = int(event.split(".")[0])
    require(integer(row["create_time"]) == traded // 1000)
    return Trade("gate", PAIRS[pair], row["id"], traded, received, row["price"])


async def gate(latest: Latest) -> None:
    async with connect(
        "wss://api.gateio.ws/ws/v4/", open_timeout=10, close_timeout=3, max_size=65536,
    ) as ws:
        await ws.send(json.dumps({
            "time": int(time.time()), "channel": "spot.trades",
            "event": "subscribe", "payload": list(PAIRS),
        }))
        ack(parse(await asyncio.wait_for(ws.recv(decode=False), timeout=10)))
        while True:
            raw = await ws.recv(decode=False)
            receipt = now_ms()
            latest.observe(gate_trade(parse(raw), receipt))


async def binance(latest: Latest) -> None:
    streams = "/".join(f"{symbol.lower()}@aggTrade" for symbol in SYMBOLS)
    async with connect(
        f"{STREAM_BASE}?streams={streams}", max_size=65536, open_timeout=10,
        ping_interval=None, close_timeout=3,
    ) as ws:
        while True:
            raw = await asyncio.wait_for(ws.recv(decode=False), 25)
            receipt = now_ms()
            row = parse_micro(parse(raw), SYMBOLS, receipt)
            if not isinstance(row, AggregateTrade):
                raise ValueError("Unexpected stream")
            latest.observe(Trade("binance", row.symbol, row.trade_id, row.trade_ms,
                                 row.received_ms, row.price))


async def okx(latest: Latest, symbol: str) -> None:
    async with aclosing(OkxPublicPriceSource().stream(symbol)) as rows:
        async for row in rows:
            latest.observe(Trade("okx", symbol, row.trade_id, row.trade_ms,
                                 row.received_ms, row.price))
    raise ValueError("Stream ended")


async def revalidate() -> None:
    async with asyncio.timeout(60):
        await discover()


async def capture(seconds: int) -> None:
    require(type(seconds) is int and 60 <= seconds <= 1800 and seconds % 2 == 0)
    Path("logs").mkdir(mode=0o700, exist_ok=True)
    journal = Journal(Path("logs/reference-shadow"))
    print(journal.path, flush=True)
    await revalidate()
    latest = Latest()
    async with asyncio.TaskGroup() as group:
        tasks = [group.create_task(gate(latest)), group.create_task(binance(latest))]
        tasks.extend(group.create_task(okx(latest, s)) for s in SYMBOLS)
        start = time.monotonic_ns()
        wall = now_ms()
        journal.write("start", {"version": 2, "seconds": seconds, "wall_ms": wall})
        for slot in range(seconds // 2 + 1):
            target = WARMUP_MS + slot * STEP_MS
            if seconds > 1500 and slot == 600:
                group.create_task(revalidate())
            deadline = start + target * 1_000_000
            while (delay := deadline - time.monotonic_ns()) > 0:
                await asyncio.sleep(delay / 1e9)
            elapsed = (time.monotonic_ns() - start) // 1_000_000
            at = now_ms()
            require(target <= elapsed < target + STEP_MS and abs(at - wall - elapsed) <= 500)
            if slot == seconds // 2:
                break
            sample = [asdict(row) for row in latest.rows.values()]
            journal.write("sample", {
                "slot": slot, "elapsed_ms": elapsed, "at_ms": at,
                "trades": sample,
            })
        require(len(sample) == len(SYMBOLS) * len(VENUES))
        for task in tasks:
            task.cancel()
    journal.write("complete", {"slots": slot, "elapsed_ms": elapsed, "at_ms": at})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=int, required=True)
    try:
        asyncio.run(capture(parser.parse_args().seconds))
    except Exception as error:
        # Show only the exception class. Do not print raw provider responses.
        cause: BaseException = error
        while isinstance(cause, BaseExceptionGroup):
            cause = cause.exceptions[0]
        raise SystemExit(f"Capture incomplete ({type(cause).__name__})") from None
