"""Observe OKX top-of-book context for USDT/AUD trades outside the selector."""

import argparse
import asyncio
import json
import time
from decimal import Decimal, localcontext
from typing import Any

import httpx

from app.market_data.aud_quote import AudQuote, WideQuote
from app.market_data.aud_venues import OKX, OKX_BASE, OKX_TRADES, VenueTrade, fetch, latest
from app.market_data.models import FeedError
from app.market_data.source import now_ms

BOOK = OKX_BASE + "market/books?instId=USDT-AUD&sz=1"


def describe(payload: Any, trade: VenueTrade, now: int) -> dict[str, Any]:
    if trade.source != OKX or payload["code"] != "0":
        raise FeedError("invalid_context")
    (book,) = payload["data"]
    (buy,) = book["bids"]
    (sell,) = book["asks"]
    if not all(isinstance(side, list) and len(side) == 4 for side in (buy, sell)):
        raise FeedError("invalid_level")
    ts = book["ts"]
    if not isinstance(ts, str) or not ts.isascii() or not ts.isdigit() or len(ts) != 13:
        raise FeedError("invalid_timestamp")
    event = int(ts)
    if event > now:
        raise FeedError("future_book")
    try:
        AudQuote(event, now, buy[0], sell[0], buy[1], sell[1])
        wide = False
    except WideQuote:
        wide = True
    bid, ask, price = Decimal(buy[0]), Decimal(sell[0]), Decimal(trade.aud_per_usdt)
    with localcontext() as ctx:
        ctx.prec = 60
        spread = (ask - bid) * 10000 / bid
    return {
        "received_ms": now,
        "book_ms": event,
        "trade_ms": trade.trade_ms,
        "native_id": trade.native_id,
        "trade_fresh": trade.fresh(now),
        "wide": wide,
        "spread_bps": format(spread, ".4f"),
        "inside_current_book": bid <= price <= ask,
    }


async def observe(seconds: int) -> None:
    if not 30 <= seconds <= 3600:
        raise ValueError("Expected 30 to 3600 seconds")
    end = time.monotonic() + seconds
    async with httpx.AsyncClient(timeout=8, follow_redirects=False) as client:
        while time.monotonic() < end:
            delay = 30.0
            try:
                async with asyncio.timeout(20):
                    trades = await fetch(client, OKX_TRADES)
                    trade = latest(OKX, trades, now_ms())
                    book = await fetch(client, BOOK)
                    result = describe(book, trade, now_ms())
            except (
                FeedError,
                httpx.HTTPError,
                TimeoutError,
                ValueError,
                KeyError,
                TypeError,
                OverflowError,
                IndexError,
            ) as exc:
                delay = max(60.0, exc.retry_after if isinstance(exc, FeedError) else 0)
                reason = exc.reason if isinstance(exc, FeedError) else type(exc).__name__
                result = {"received_ms": now_ms(), "error": reason}
            print(json.dumps(result), flush=True)
            await asyncio.sleep(min(delay, max(0, end - time.monotonic())))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=int, default=1440)
    asyncio.run(observe(parser.parse_args().seconds))
