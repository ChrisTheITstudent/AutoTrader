"""Read-only cross-venue USDT/AUD last-trade reference, not an execution quote."""
import asyncio
import json
import logging
from dataclasses import asdict, dataclass
from decimal import Decimal, InvalidOperation, localcontext
from typing import Any, Protocol

import httpx
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.db import MarketAudReference, record_event
from app.market_data.aud_quote import MAX_AGE, QuoteFeed
from app.market_data.aud_venues import (
    MAX_RECEIPT_AGE_MS,
    MAX_TRADE_AGE_MS,
    POLL_SECONDS,
    VENUES,
    VenueWorker,
)
from app.market_data.micro_models import identifier
from app.market_data.models import FeedError, decimal_text, integer
from app.market_data.source import now_ms

logger = logging.getLogger(__name__)
FX_SOURCE = "kraken_spot"
FX_PAIR = "USDTAUD"
RETENTION_MS = 7 * 24 * 3_600_000
ROW_CAP = 10_000
SUPPORTED_SYMBOLS = frozenset(("BTCUSDT", "ETHUSDT"))


@dataclass(frozen=True, slots=True)
class AudRate:
    trade_id: int
    trade_ms: int
    received_ms: int
    aud_per_usdt: str


def parse_aud_reference(payload: Any, received_ms: int) -> AudRate:
    try:
        if payload["error"] != []:
            raise FeedError("aud_provider_error", 60)
        rows = payload["result"][FX_PAIR]
        if not isinstance(rows, list) or not 1 <= len(rows) <= 10:
            raise FeedError("invalid_aud_trades")
        parsed = []
        for row in rows:
            if not isinstance(row, list) or len(row) < 7:
                raise FeedError("invalid_aud_trade")
            raw_time = row[2]
            if isinstance(raw_time, bool) or not isinstance(raw_time, (int, Decimal)):
                raise FeedError("invalid_aud_time")
            seconds = Decimal(raw_time)
            if not seconds.is_finite() or not 0 <= seconds < Decimal("4102444800"):
                raise FeedError("invalid_aud_time")
            traded = integer(int(seconds * 1000))
            if traded > received_ms + 5000:
                raise FeedError("future_aud_trade")
            parsed.append(AudRate(
                identifier(row[6]), traded, received_ms, decimal_text(row[0], positive=True)
            ))
        return max(parsed, key=lambda item: (item.trade_ms, item.trade_id))
    except (KeyError, TypeError, InvalidOperation, AttributeError, ValueError) as exc:
        raise FeedError("invalid_aud_payload") from exc


class AudSource(Protocol):
    async def fetch(self) -> AudRate: ...


class KrakenPublicAudSource:
    async def fetch(self) -> AudRate:
        async with httpx.AsyncClient(
            base_url="https://api.kraken.com", timeout=10, follow_redirects=False,
        ) as client:
            response = await client.get("/0/public/Trades", params={"pair": FX_PAIR, "count": 10})
        if response.status_code != 200:
            retry = response.headers.get("Retry-After", "")
            minimum = 300 if response.status_code in (403, 418, 451) else 60
            raise FeedError(
                "aud_provider_http_error", max(minimum, int(retry) if retry.isdecimal() else 0)
            )
        try:
            payload = json.loads(response.content, parse_float=Decimal)
        except ValueError as exc:
            raise FeedError("invalid_aud_json") from exc
        return parse_aud_reference(payload, now_ms())


def save_rate(engine: Engine, rate: AudRate) -> None:
    factory = pg_insert if engine.dialect.name == "postgresql" else sqlite_insert
    model = MarketAudReference
    with Session(engine) as session, session.begin():
        session.execute(factory(model).on_conflict_do_nothing(
            index_elements=["source", "pair", "trade_id"]
        ), [{"source": FX_SOURCE, "pair": FX_PAIR, **asdict(rate)}])
        session.execute(delete(model).where(
            model.source == FX_SOURCE, model.pair == FX_PAIR,
            model.trade_ms < rate.received_ms - RETENTION_MS,
        ))
        cutoff = session.scalar(select(model.trade_id).where(
            model.source == FX_SOURCE, model.pair == FX_PAIR
        ).order_by(model.trade_id.desc()).offset(ROW_CAP - 1).limit(1))
        if cutoff is not None:
            session.execute(delete(model).where(
                model.source == FX_SOURCE, model.pair == FX_PAIR, model.trade_id < cutoff
            ))


def recent_rates(engine: Engine, limit: int) -> list[dict[str, Any]]:
    model = MarketAudReference
    with Session(engine) as session:
        rows = session.scalars(select(model).where(
            model.source == FX_SOURCE, model.pair == FX_PAIR
        ).order_by(model.trade_ms.desc(), model.trade_id.desc()).limit(limit))
        return [
            {column.name: getattr(row, column.name) for column in model.__table__.columns}
            for row in rows
        ]


class AudReference:
    def __init__(self, engine: Engine, source: AudSource, enabled: bool,
                 quote_enabled: bool = False, venues_enabled: bool = False) -> None:
        self.venues = [VenueWorker(engine, s) for s in VENUES] if enabled and venues_enabled else []
        self.quotes = QuoteFeed(engine, enabled and quote_enabled)
        self.engine, self.source, self.enabled = engine, source, enabled
        self.rate: AudRate | None = None
        self.state = "starting" if enabled else "disabled"
        self.error: str | None = None

    def snapshot(
        self, prices: list[dict[str, Any]], timestamp: int | None = None,
    ) -> dict[str, Any]:
        current = now_ms() if timestamp is None else timestamp
        rate = self.rate
        trade_fresh = bool(
            self.enabled and self.state == "observing" and rate
            and -5000 <= current - rate.trade_ms <= MAX_TRADE_AGE_MS
            and 0 <= current - rate.received_ms <= MAX_RECEIPT_AGE_MS
        )
        quote = self.quotes.quote
        quote_fresh = bool(self.quotes.state == "observing" and quote and quote.fresh(current))
        basis, selected, stamp = "unavailable", None, None
        if trade_fresh and rate:
            basis, selected, stamp = "last_trade", rate.aud_per_usdt, rate.trade_ms
            if quote_fresh and quote:
                with localcontext() as ctx:
                    ctx.prec = 60
                    if abs(quote.midpoint - Decimal(selected)) * 100 > Decimal(selected):
                        basis, selected, stamp = "disagreement", None, None
        elif quote_fresh and quote:
            basis, selected, stamp = "quote_midpoint", format(quote.midpoint, "f"), quote.event_ms
        selected_source = FX_SOURCE if selected is not None else None
        backups = []
        diagnostics = []
        for worker in self.venues:
            sample = worker.available(current)
            if sample:
                backups.append(sample)
            diagnostics.append({
                "source": worker.source, "state": worker.state, "fresh": sample is not None,
                "last_error": worker.error, "trade": asdict(worker.trade) if worker.trade else None,
            })
        if backups:
            values = [Decimal(sample.aud_per_usdt) for sample in backups]
            if trade_fresh and rate:
                values.append(Decimal(rate.aud_per_usdt))
            if quote_fresh and quote:
                values.append(quote.midpoint)
            with localcontext() as ctx:
                ctx.prec = 60
                conflict = (max(values) - min(values)) * 100 > min(values)
            if conflict or basis == "disagreement":
                basis, selected, stamp, selected_source = "disagreement", None, None, None
            elif not trade_fresh and len(values) >= 2:
                best = max(backups, key=lambda item: item.trade_ms)
                basis, selected = "last_trade", best.aud_per_usdt
                stamp, selected_source = best.trade_ms, best.source
        fresh = selected is not None
        tolerance = MAX_AGE if basis == "quote_midpoint" else MAX_TRADE_AGE_MS
        converted = []
        for item in prices:
            value = None
            if (
                selected is not None and stamp is not None
                and item["symbol"] in SUPPORTED_SYMBOLS
                and item["fresh"] and item["price"] is not None and item["event_ms"] is not None
                and abs(item["event_ms"] - stamp) <= tolerance
            ):
                with localcontext() as ctx:
                    ctx.prec = 100
                    value = format(Decimal(item["price"]) * Decimal(selected), "f")
            converted.append({
                "symbol": item["symbol"], "indicative_aud": value,
                "price_event_ms": item["event_ms"],
            })
        return {
            "enabled": self.enabled, "fresh": fresh,
            "state": "observing" if fresh else (
                basis if basis == "disagreement" else
                "stale" if self.state == "observing" else self.state
            ),
            "selected_source": selected_source, "venues": diagnostics,
            "trade_fresh": trade_fresh, "trade_state": self.state,
            "quote_fresh": quote_fresh, "quote_state": self.quotes.state,
            "quote": asdict(quote) if quote else None, "max_quote_age_ms": MAX_AGE,
            "basis": basis, "selected_aud_per_usdt": selected, "selected_event_ms": stamp,
            "last_error": self.error, "source": FX_SOURCE, "pair": FX_PAIR,
            "rate": asdict(rate) if rate else None, "symbols": converted,
            "max_trade_age_ms": MAX_TRADE_AGE_MS, "poll_seconds": POLL_SECONDS,
        }

    async def _audit(self, event: str, detail: dict[str, Any]) -> None:
        try:
            await asyncio.to_thread(record_event, self.engine, event, detail)
        except Exception:
            logger.warning("aud_reference_audit_unavailable")

    async def monitor_basis(self) -> None:
        previous = None
        while self.quotes.enabled or self.venues:
            status = self.snapshot([])
            key = (status["basis"], status["selected_source"])
            if key != previous:
                await self._audit("aud_reference.basis", {
                    "previous": previous, "basis": status["basis"],
                    "selected_source": status["selected_source"],
                    "selected_event_ms": status["selected_event_ms"],
                })
                previous = key
            await asyncio.sleep(1)

    async def run(self) -> None:
        if not self.enabled:
            return
        while True:
            wait: float = POLL_SECONDS
            try:
                rate = await self.source.fetch()
                if self.rate and (rate.trade_ms, rate.trade_id) < (
                    self.rate.trade_ms, self.rate.trade_id
                ):
                    raise FeedError("aud_reference_regressed")
                await asyncio.to_thread(save_rate, self.engine, rate)
                if self.state != "observing":
                    await self._audit("aud_reference.observing", {"source": FX_SOURCE})
                self.rate, self.state, self.error = rate, "observing", None
            except asyncio.CancelledError:
                self.state = "stopped"
                raise
            except Exception as exc:
                self.state = "reconnecting"
                self.error = exc.reason if isinstance(exc, FeedError) else type(exc).__name__
                wait = max(wait, exc.retry_after if isinstance(exc, FeedError) else 0)
                await self._audit(
                    "aud_reference.retry", {"reason": self.error, "retry_seconds": wait}
                )
            await asyncio.sleep(wait)
