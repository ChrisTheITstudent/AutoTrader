"""Independent Reserve public USDT/AUD order book snapshots."""

import asyncio
import logging
from decimal import Decimal
from typing import Any

import httpx
from sqlalchemy.engine import Engine

from app.db import record_event
from app.market_data.aud_quote import AudQuote, WideQuote, save_quote
from app.market_data.aud_venues import IR, fetch, stamp
from app.market_data.models import FeedError, numeric_text
from app.market_data.source import now_ms

URL = (
    "https://api.independentreserve.com/Public/GetOrderBook"
    "?primaryCurrencyCode=usdt&secondaryCurrencyCode=aud"
)


def best(rows: Any, side: str) -> tuple[str, str]:
    if not isinstance(rows, list) or not 1 <= len(rows) <= 2000:
        raise FeedError("invalid_book_side")
    levels = []
    for row in rows:
        if row["OrderType"] != side:
            raise FeedError("unexpected_order_side")
        price = numeric_text(row["Price"])
        size = numeric_text(row["Volume"])
        levels.append((price, size))
    choose = max if side == "LimitBid" else min
    return choose(levels, key=lambda x: Decimal(x[0]))


def parse_book(data: Any, received: int) -> AudQuote:
    try:
        if (data["PrimaryCurrencyCode"].upper(), data["SecondaryCurrencyCode"].upper()) != (
            "USDT",
            "AUD",
        ):
            raise FeedError("unexpected_quote_pair")
        bid, bid_qty = best(data["BuyOrders"], "LimitBid")
        ask, ask_qty = best(data["SellOrders"], "LimitOffer")
        return AudQuote(stamp(data["CreatedTimestampUtc"]), received, bid, ask, bid_qty, ask_qty)
    except (TypeError, AttributeError, KeyError, ValueError, OverflowError) as exc:
        raise FeedError("invalid_aud_book") from exc


class IndependentQuote:
    def __init__(self, engine: Engine, enabled: bool):
        self.engine = engine
        self.enabled = enabled
        self.state = "starting" if enabled else "disabled"
        self.quote: AudQuote | None = None
        self.error: str | None = None
        self.failures = self.recoveries = 0
        self.wide_books = 0
        self.last_wide_ms = -1

    async def poll(self, client: httpx.AsyncClient) -> None:
        data = await fetch(client, URL)
        previous = max(self.last_wide_ms, self.quote.event_ms if self.quote else -1)
        try:
            sample = parse_book(data, now_ms())
        except WideQuote as exc:
            if exc.event_ms <= previous:
                raise FeedError("nonadvancing_aud_book") from exc
            self.last_wide_ms = exc.event_ms
            self.wide_books += 1
            raise
        if sample.event_ms <= previous:
            raise FeedError("nonadvancing_aud_book")
        sample = await asyncio.to_thread(save_quote, self.engine, sample, IR)
        if not sample.fresh(now_ms()):
            raise FeedError("book_expired_during_save")
        self.quote = sample

    async def audit(self, wait: int) -> None:
        try:
            await asyncio.to_thread(
                record_event,
                self.engine,
                "aud_book." + self.state,
                {"source": IR, "error": self.error, "delay": wait},
            )
        except Exception:
            logging.getLogger(__name__).warning("aud_book_audit_unavailable")

    async def run(self) -> None:
        delay = 5
        try:
            # The five-second poll delay alone consumes HTTPX's default idle lifetime.
            limits = httpx.Limits(
                max_connections=4, max_keepalive_connections=2, keepalive_expiry=45
            )
            async with httpx.AsyncClient(
                timeout=8, follow_redirects=False, limits=limits
            ) as client:
                while self.enabled:
                    try:
                        async with asyncio.timeout(10):
                            await self.poll(client)
                    except Exception as exc:
                        self.state = "retry"
                        self.failures += 1
                        self.error = (
                            exc.reason if isinstance(exc, FeedError) else type(exc).__name__
                        )
                        # A fresh advancing wide book is a successful public fetch.
                        # Keep it unavailable, but check again at normal cadence.
                        if isinstance(exc, WideQuote):
                            delay = wait = 5
                        else:
                            retry = int(exc.retry_after) if isinstance(exc, FeedError) else 0
                            wait = max(delay, retry)
                            delay = min(delay * 2, 120)
                        await self.audit(wait)
                    else:
                        previous = self.state
                        self.state, self.error = "observing", None
                        delay = wait = 5
                        if previous == "retry":
                            self.recoveries += 1
                        if previous != "observing":
                            await self.audit(wait)
                    await asyncio.sleep(wait)
        finally:
            self.state = "stopped"
