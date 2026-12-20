"""Independent public spot trade samples. No orders, ticker approximations or FX proxies."""

import asyncio
import json
import logging
import math
import re
import time
from dataclasses import asdict, dataclass
from datetime import datetime
from decimal import Decimal
from email.utils import parsedate_to_datetime
from typing import Any
from uuid import UUID

import httpx
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Engine

from app.db import AudVenueTrade, record_event
from app.market_data.models import FeedError, decimal_text, integer, numeric_text
from app.market_data.source import now_ms

IR = "independent_reserve"
BTCM = "btc_markets"
CJ = "coinjar"
OKX = "okx_spot"
VENUES = (IR, BTCM, CJ, OKX)
OKX_BASE = "https://www.okx.com/api/v5/"
OKX_MARKET = OKX_BASE + "public/instruments?instType=SPOT&instId=USDT-AUD"
OKX_TRADES = OKX_BASE + "market/trades?instId=USDT-AUD&limit=10"
CJ_MARKET = "https://api.exchange.coinjar.com/products/USDT-AUD"
CJ_TRADES = "https://data.exchange.coinjar.com/products/USDT-AUD/trades?limit=10"
PAIR = "USDTAUD"
MAX_TRADE_AGE_MS = 300_000
MAX_RECEIPT_AGE_MS = 65_000
POLL_SECONDS = 30
BTC_BASE = "https://api.btcmarkets.net/v3/markets"
IR_URL = (
    "https://api.independentreserve.com/Public/GetRecentTrades"
    "?primaryCurrencyCode=usdt&secondaryCurrencyCode=aud&numberOfRecentTradesToRetrieve=10"
)


@dataclass(frozen=True, slots=True)
class VenueTrade:
    source: str
    pair: str
    native_id: str
    trade_ms: int
    received_ms: int
    aud_per_usdt: str
    quantity: str

    def __post_init__(self) -> None:
        if self.source not in VENUES or self.pair != PAIR or not isinstance(self.native_id, str):
            raise FeedError("invalid_aud_venue")
        if self.source == IR:
            if not re.fullmatch(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", self.native_id):
                raise FeedError("invalid_trade_guid")
            if not UUID(self.native_id).int:
                raise FeedError("invalid_trade_guid")
        elif not re.fullmatch(r"[1-9][0-9]{0,19}", self.native_id):
            raise FeedError("invalid_trade_id")
        if integer(self.trade_ms) > integer(self.received_ms) + 5000:
            raise FeedError("future_aud_trade")
        decimal_text(self.aud_per_usdt, positive=True)
        decimal_text(self.quantity, positive=True)

    @property
    def identity(self) -> int:
        return UUID(self.native_id).int if self.source == IR else int(self.native_id)

    def fresh(self, now: int) -> bool:
        return (
            -5000 <= now - self.trade_ms <= MAX_TRADE_AGE_MS
            and 0 <= now - self.received_ms <= MAX_RECEIPT_AGE_MS
        )


def stamp(value: str) -> int:
    if not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,9})?Z", value
    ):
        raise FeedError("invalid_utc_time")
    dt = datetime.fromisoformat(value)
    return int(dt.timestamp()) * 1000 + dt.microsecond // 1000


def latest(source: str, payload: Any, received: int) -> VenueTrade:
    try:
        if source == IR:
            if (
                payload["PrimaryCurrencyCode"].upper() != "USDT"
                or payload["SecondaryCurrencyCode"].upper() != "AUD"
            ):
                raise FeedError("wrong_aud_pair")
            rows = payload["Trades"]
        elif source == OKX:
            if payload["code"] != "0":
                raise FeedError("aud_okx_error", 60)
            rows = payload["data"]
        elif source in (BTCM, CJ):
            rows = payload
        else:
            raise FeedError("invalid_aud_venue")
        if not isinstance(rows, list) or not 1 <= len(rows) <= 10:
            raise FeedError("invalid_aud_rows")
        trades: dict[str, VenueTrade] = {}
        for row in rows:
            if source == IR:
                trade = VenueTrade(
                    source,
                    PAIR,
                    row["TradeGuid"],
                    stamp(row["TradeTimestampUtc"]),
                    received,
                    numeric_text(row["SecondaryCurrencyTradePrice"]),
                    numeric_text(row["PrimaryCurrencyAmount"]),
                )
            elif source == OKX:
                if (
                    row["instId"] != "USDT-AUD"
                    or row["side"] not in ("buy", "sell")
                    or row.get("source") != "0"
                    or not re.fullmatch(r"[0-9]{13}", row["ts"])
                ):
                    raise FeedError("invalid_okx_aud_trade")
                trade = VenueTrade(
                    source, PAIR, row["tradeId"], int(row["ts"]), received, row["px"], row["sz"]
                )
            elif source == CJ:
                if type(row["tid"]) is not int:
                    raise FeedError("invalid_trade_id")
                trade = VenueTrade(
                    source,
                    PAIR,
                    str(row["tid"]),
                    stamp(row["timestamp"]),
                    received,
                    row["price"],
                    row["size"],
                )
            else:
                trade = VenueTrade(
                    source,
                    PAIR,
                    row["id"],
                    stamp(row["timestamp"]),
                    received,
                    row["price"],
                    row["amount"],
                )
            if trades.setdefault(trade.native_id, trade) != trade:
                raise FeedError("conflicting_aud_trade")
        return max(trades.values(), key=lambda t: (t.trade_ms, t.identity))
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError) as exc:
        raise FeedError("invalid_aud_venue_payload") from exc


def verify_market(markets: Any) -> None:
    if not isinstance(markets, list):
        raise FeedError("invalid_aud_markets")
    matches = [m for m in markets if isinstance(m, dict) and m.get("marketId") == "USDT-AUD"]
    if len(matches) != 1 or any(
        matches[0].get(k) != v
        for k, v in {"baseAssetName": "USDT", "quoteAssetName": "AUD", "status": "Online"}.items()
    ):
        raise FeedError("inactive_aud_market", 300)


def verify_okx(product: Any) -> None:
    try:
        (row,) = product["data"]
        expected = {
            "instId": "USDT-AUD",
            "baseCcy": "USDT",
            "quoteCcy": "AUD",
            "instType": "SPOT",
            "state": "live",
        }
        if product["code"] != "0" or any(row[k] != v for k, v in expected.items()):
            raise FeedError("inactive_aud_market", 300)
    except (KeyError, TypeError, ValueError) as exc:
        raise FeedError("invalid_aud_product", 300) from exc


def verify_coinjar(product: Any) -> None:
    try:
        if (
            product["id"] != "USDT-AUD"
            or product["name"] != "USDT/AUD"
            or product["base_currency"]["iso_code"] != "USDT"
            or product["counter_currency"]["iso_code"] != "AUD"
        ):
            raise FeedError("wrong_aud_pair", 300)
    except (KeyError, TypeError) as exc:
        raise FeedError("invalid_aud_product", 300) from exc


def retry_seconds(value: str, minimum: int) -> int:
    """Honour both Retry-After forms without bypassing local backoff."""
    value = value.strip()
    if value.isascii() and value.isdecimal():
        return max(minimum, int(value))
    try:
        target = parsedate_to_datetime(value)
        if target.tzinfo is not None:
            return max(minimum, math.ceil(target.timestamp() - time.time()))
    except (ValueError, TypeError, OverflowError, OSError):
        pass
    return minimum


async def fetch(client: httpx.AsyncClient, url: str) -> Any:
    async with client.stream("GET", url) as response:
        if response.status_code != 200:
            retry = response.headers.get("Retry-After", "")
            delay = 300 if response.status_code in (403, 418, 451) else 60
            raise FeedError("aud_venue_http_error", retry_seconds(retry, delay))
        body = bytearray()
        async for chunk in response.aiter_bytes():
            if len(body) + len(chunk) > 262144:
                raise FeedError("oversized_aud_response")
            body.extend(chunk)
    return json.loads(body, parse_float=Decimal)


def save_trade(engine: Engine, trade: VenueTrade) -> None:
    model = AudVenueTrade
    scope = (model.source == trade.source, model.pair == PAIR)
    factory = pg_insert if engine.dialect.name == "postgresql" else sqlite_insert
    with engine.begin() as conn:
        conn.execute(factory(model).on_conflict_do_nothing(), asdict(trade))
        row = conn.execute(
            select(model.trade_ms, model.aud_per_usdt, model.quantity).where(
                *scope, model.native_id == trade.native_id
            )
        ).one()
        if tuple(row) != (trade.trade_ms, trade.aud_per_usdt, trade.quantity):
            raise FeedError("conflicting_aud_trade")
        conn.execute(delete(model).where(*scope, model.trade_ms < trade.received_ms - 604800000))
        excess = (
            select(model.native_id)
            .where(*scope)
            .order_by(model.trade_ms.desc(), model.native_id.desc())
            .offset(10000)
        )
        conn.execute(delete(model).where(*scope, model.native_id.in_(excess)))


def history(engine: Engine, source: str, limit: int) -> list[dict[str, Any]]:
    m = AudVenueTrade
    with engine.connect() as conn:
        rows = conn.execute(
            select(m)
            .where(m.source == source, m.pair == PAIR)
            .order_by(m.trade_ms.desc(), m.native_id.desc())
            .limit(limit)
        )
        return [dict(row) for row in rows.mappings()]


class VenueWorker:
    def __init__(self, engine: Engine, source: str) -> None:
        if source not in VENUES:
            raise ValueError("Unsupported venue")
        self.engine, self.source = engine, source
        self.trade: VenueTrade | None = None
        self.state = "starting"
        self.error: str | None = None
        self.until = 0.0
        self.failures = 0
        self.recoveries = 0

    def available(self, now: int) -> VenueTrade | None:
        if self.source in (BTCM, CJ, OKX) and time.monotonic() >= self.until:
            return None
        return (
            self.trade
            if self.state == "observing" and self.trade and self.trade.fresh(now)
            else None
        )

    async def poll(self, client: httpx.AsyncClient) -> None:
        if self.source in (BTCM, CJ, OKX) and time.monotonic() >= self.until - 30:
            if self.source == BTCM:
                verify_market(await fetch(client, BTC_BASE))
            elif self.source == OKX:
                verify_okx(await fetch(client, OKX_MARKET))
            else:
                verify_coinjar(await fetch(client, CJ_MARKET))
            self.until = time.monotonic() + 1800
        url = {
            OKX: OKX_TRADES,
            IR: IR_URL,
            CJ: CJ_TRADES,
            BTCM: BTC_BASE + "/USDT-AUD/trades?limit=10",
        }[self.source]
        payload = await fetch(client, url)
        trade = latest(self.source, payload, now_ms())
        if self.trade and (
            trade.trade_ms < self.trade.trade_ms
            or (self.source in (BTCM, CJ, OKX) and trade.identity < self.trade.identity)
        ):
            raise FeedError("regressed_aud_trade")
        await asyncio.to_thread(save_trade, self.engine, trade)
        self.trade = trade

    async def audit(self, delay: int) -> None:
        try:
            await asyncio.to_thread(
                record_event,
                self.engine,
                "aud_venue." + self.state,
                {"source": self.source, "error": self.error, "delay": delay},
            )
        except Exception:
            logging.getLogger(__name__).warning("aud_venue_audit_unavailable")

    async def run(self) -> None:
        delay = POLL_SECONDS
        async with httpx.AsyncClient(timeout=10, follow_redirects=False) as client:
            while True:
                try:
                    async with asyncio.timeout(25):
                        await self.poll(client)
                    if self.state == "retry":
                        self.recoveries += 1
                    notify = self.state != "observing"
                    self.state, self.error = "observing", None
                    delay = wait = POLL_SECONDS
                    if notify:
                        await self.audit(delay)
                except asyncio.CancelledError:
                    self.state = "stopped"
                    raise
                except Exception as exc:
                    self.failures += 1
                    self.state = "retry"
                    self.error = exc.reason if isinstance(exc, FeedError) else type(exc).__name__
                    wait = max(delay, int(exc.retry_after) if isinstance(exc, FeedError) else 0)
                    delay = min(300, delay * 2)
                    await self.audit(wait)
                await asyncio.sleep(wait)
