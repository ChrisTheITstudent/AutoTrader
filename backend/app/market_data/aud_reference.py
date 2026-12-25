"""Read-only cross-venue USDT/AUD last-trade reference, not an execution quote."""
import asyncio
import json
import logging
from contextlib import aclosing
from dataclasses import asdict
from decimal import Decimal, InvalidOperation, localcontext
from time import monotonic
from typing import Any, Protocol

import httpx
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.db import MarketAudReference, record_event
from app.market_data.aud_quote import MAX_AGE, QuoteFeed
from app.market_data.aud_stream import AudRate as AudRate
from app.market_data.aud_stream import Detection, same_trade, stream_trades
from app.market_data.aud_venues import (
    IR,
    MAX_RECEIPT_AGE_MS,
    MAX_TRADE_AGE_MS,
    POLL_SECONDS,
    VENUES,
    VenueWorker,
    retry_seconds,
)
from app.market_data.independent_quote import IndependentQuote
from app.market_data.kraken_http import KrakenPublicHTTP
from app.market_data.micro_models import identifier
from app.market_data.models import FeedError, decimal_text, integer
from app.market_data.source import now_ms

logger = logging.getLogger(__name__)
FX_SOURCE = "kraken_spot"
FX_PAIR = "USDTAUD"
RETENTION_MS = 7 * 24 * 3_600_000
ROW_CAP = 10_000
SUPPORTED_SYMBOLS = frozenset(("BTCUSDT", "ETHUSDT"))


def parse_aud_reference(payload: Any, received_ms: int) -> AudRate:
    try:
        if payload["error"] != []:
            raise FeedError("aud_provider_error", 60)
        rows = payload["result"][FX_PAIR]
        if not isinstance(rows, list) or not 1 <= len(rows) <= 10:
            raise FeedError("invalid_aud_trades")
        parsed: dict[int, AudRate] = {}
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
            rate = AudRate(
                identifier(row[6]), traded, received_ms, decimal_text(row[0], positive=True)
            )
            if not same_trade(parsed.setdefault(rate.trade_id, rate), rate):
                raise FeedError("conflicting_kraken_trade")
        return max(parsed.values(), key=lambda item: (item.trade_ms, item.trade_id))
    except (KeyError, TypeError, InvalidOperation, AttributeError, ValueError) as exc:
        raise FeedError("invalid_aud_payload") from exc


class AudSource(Protocol):
    async def fetch(self) -> AudRate: ...


class KrakenPublicAudSource(KrakenPublicHTTP):
    async def fetch(self) -> AudRate:
        async with self.client() as client:
            async with client.stream(
                "GET", "/0/public/Trades", params={"pair": FX_PAIR, "count": 10}
            ) as response:
                if response.status_code != 200:
                    minimum = 300 if response.status_code in (403, 418, 451) else 60
                    raise FeedError(
                        "aud_provider_http_error",
                        retry_seconds(response.headers.get("Retry-After", ""), minimum),
                    )
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    if len(body) + len(chunk) > 262144:
                        raise FeedError("oversized_aud_response")
                    body.extend(chunk)
        try:
            payload = json.loads(body, parse_float=Decimal)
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
        stored = session.get(model,(FX_SOURCE, FX_PAIR, rate.trade_id))
        if stored is None or stored.trade_ms != rate.trade_ms or (
            Decimal(stored.aud_per_usdt) != Decimal(rate.aud_per_usdt)
        ):
            raise FeedError("conflicting_kraken_trade")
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
                 quote_enabled: bool = False, venues_enabled: bool = False,
                 stream_enabled: bool = False, book_enabled: bool = False) -> None:
        self.stream_enabled = enabled and stream_enabled
        self.stream_state = "starting" if self.stream_enabled else "disabled"
        self.stream_rate: AudRate | None = None
        self.detection = Detection()
        self.highest: AudRate | None = None
        self.lock = asyncio.Lock()
        self.conflict_id = -1
        self.venues = [VenueWorker(engine, s) for s in VENUES] if enabled and venues_enabled else []
        self.book = IndependentQuote(engine, enabled and quote_enabled and book_enabled)
        self.quotes = QuoteFeed(engine, enabled and quote_enabled)
        self.engine, self.source, self.enabled = engine, source, enabled
        self.rate: AudRate | None = None
        self.state = "starting" if enabled else "disabled"
        self.error: str | None = None

    def snapshot(
        self, prices: list[dict[str, Any]], timestamp: int | None = None,
    ) -> dict[str, Any]:
        current = now_ms() if timestamp is None else timestamp
        options = [
            (item, name) for item, name, status in (
                (self.rate,"rest",self.state), (self.stream_rate,"stream",self.stream_state)
            ) if status == "observing" and item and (
                self.highest is None or same_trade(item,self.highest)
            )
        ]
        rate, transport = max(options, key=lambda pair:pair[0].received_ms,
                              default=(self.highest or self.rate,None))
        trade_fresh = bool(
            self.enabled and transport and rate
            and -5000 <= current - rate.trade_ms <= MAX_TRADE_AGE_MS
            and 0 <= current - rate.received_ms <= MAX_RECEIPT_AGE_MS
        )
        quote = self.quotes.quote
        quote_fresh = bool(self.quotes.state == "observing" and quote and quote.fresh(current))
        kraken_fresh = quote_fresh
        book = self.book.quote
        book_fresh = bool(self.book.state == "observing" and book and book.fresh(current))
        quote_source = FX_SOURCE if kraken_fresh else IR if book_fresh else None
        if not kraken_fresh and book_fresh:
            quote, quote_fresh = book, True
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
        if basis == "quote_midpoint":
            selected_source = quote_source
        backups = []
        diagnostics = []
        for worker in self.venues:
            sample = worker.available(current)
            if sample:
                backups.append(sample)
            diagnostics.append({
                "failures": worker.failures, "recoveries": worker.recoveries,
                "source": worker.source, "state": worker.state, "fresh": sample is not None,
                "last_error": worker.error, "trade": asdict(worker.trade) if worker.trade else None,
            })
        if backups or book_fresh:
            values = [Decimal(sample.aud_per_usdt) for sample in backups]
            if trade_fresh and rate:
                values.append(Decimal(rate.aud_per_usdt))
            if quote_fresh and quote:
                values.append(quote.midpoint)
            if book_fresh and kraken_fresh and book:
                values.append(book.midpoint)
            with localcontext() as ctx:
                ctx.prec = 60
                conflict = (max(values) - min(values)) * 100 > min(values)
            if conflict or basis == "disagreement":
                basis, selected, stamp, selected_source = "disagreement", None, None, None
            elif not trade_fresh and backups and len(
                {sample.source for sample in backups}
                | ({quote_source} if quote_source else set())
                | ({IR} if book_fresh else set())
            ) >= 2:
                best = max(backups, key=lambda item: item.trade_ms)
                basis, selected = "last_trade", best.aud_per_usdt
                stamp, selected_source = best.trade_ms, best.source
        # Record extrema for investigation. Do not infer which venue is correct.
        conflict_key = None
        spread = None
        if basis == "disagreement":
            observed = {f"{x.source}/trade": Decimal(x.aud_per_usdt) for x in backups}
            if trade_fresh and rate:
                observed[f"{FX_SOURCE}/trade"] = Decimal(rate.aud_per_usdt)
            if kraken_fresh and quote:
                observed[f"{FX_SOURCE}/quote"] = quote.midpoint
            if book_fresh and book:
                observed[f"{IR}/quote"] = book.midpoint
            if observed:
                low = min(observed, key=observed.__getitem__)
                high = max(observed, key=observed.__getitem__)
                conflict_key = f"low={low},high={high}"
                with localcontext() as ctx:
                    ctx.prec = 60
                    bps = (observed[high] - observed[low]) * 10000 / observed[low]
                spread = {
                    "low": low, "high": high, "range_bps": format(bps, ".6f"),
                    "prices": {k: format(v, "f") for k, v in observed.items()},
                }
        if self.highest and self.highest.trade_id <= self.conflict_id:
            spread = None
            conflict_key = "kraken_trade_identity"
            basis, selected, stamp, selected_source = "disagreement", None, None, None
            trade_fresh = False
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
            "conflict_key": conflict_key, "conflict_detail": spread,
            "trade_fresh": trade_fresh, "trade_state": self.state,
            "trade_transport": transport if trade_fresh else None,
            "stream_state": self.stream_state, "detection": self.detection.report(),
            "quote_diagnostics": self.quotes.diagnostics(current),
            "quote_recovery": {
                "expired_snapshots": self.quotes.expired_snapshots,
                "same_socket_recoveries": self.quotes.recovered_snapshots,
                "retries": self.quotes.retries,
            },
            "quote_source": quote_source if basis != "disagreement" else None,
            "quote_usable": quote_fresh and basis != "disagreement",
            "book": {"source": IR, "fresh": book_fresh, "state": self.book.state,
                     "failures": self.book.failures, "recoveries": self.book.recoveries,
                     "wide_books": self.book.wide_books,
                     "error": self.book.error, "quote": asdict(book) if book else None},
            "quote_fresh": kraken_fresh, "quote_state": self.quotes.state,
            "quote": asdict(self.quotes.quote) if self.quotes.quote else None,
            "max_quote_age_ms": MAX_AGE,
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
        while self.quotes.enabled or self.venues or self.stream_enabled:
            status = self.snapshot([])
            key = (status["basis"], status["selected_source"], status["quote_source"])
            if key != previous:
                await self._audit("aud_reference.basis", {
                    "quote_source": status["quote_source"],
                    "previous": previous, "basis": status["basis"],
                    "selected_source": status["selected_source"],
                    "selected_event_ms": status["selected_event_ms"],
                })
                previous = key
            await asyncio.sleep(1)

    async def accept(self, rate: AudRate, transport: str, snapshot: bool = False) -> None:
        async with self.lock:
            old = self.rate if transport == "rest" else self.stream_rate
            if old and (rate.trade_id < old.trade_id or rate.trade_ms < old.trade_ms):
                raise FeedError("aud_reference_regressed")
            high = self.highest
            if high and rate.trade_id == high.trade_id and not same_trade(rate, high):
                self.conflict_id = high.trade_id
                raise FeedError("conflicting_kraken_trade")
            if high and rate.trade_id > high.trade_id and rate.trade_ms < high.trade_ms:
                raise FeedError("aud_reference_regressed")
            if old and transport == "stream" and old.trade_id == rate.trade_id:
                if not same_trade(rate,old):
                    raise FeedError("conflicting_kraken_trade")
                return
            await asyncio.to_thread(save_rate, self.engine, rate)
            self.detection.record(rate, transport, snapshot)
            if not high or rate.trade_id > high.trade_id:
                self.highest = rate
            if transport == "rest":
                self.rate = rate
            else:
                self.stream_rate = rate

    async def run_stream(self) -> None:
        delay = 5
        while self.stream_enabled:
            try:
                async with aclosing(stream_trades()) as events:
                    async for rate, snapshot in events:
                        await self.accept(rate,"stream",snapshot)
                        if self.stream_state != "observing":
                            self.stream_state = "observing"
                            await self._audit("aud_stream.observing", {"source": FX_SOURCE})
                        if not snapshot:
                            delay = 5
                raise FeedError("aud_stream_ended")
            except asyncio.CancelledError:
                self.stream_state = "stopped"
                raise
            except Exception as exc:
                self.stream_state = "retry"
                reason = exc.reason if isinstance(exc,FeedError) else type(exc).__name__
                wait = max(delay, exc.retry_after if isinstance(exc,FeedError) else 0)
                await self._audit("aud_stream.retry", {"reason":reason,"delay":wait})
                await asyncio.sleep(wait)
                delay = min(delay*2,120)

    async def run(self) -> None:
        if not self.enabled:
            return
        recovered = False
        try:
            while True:
                wait: float = POLL_SECONDS
                started = monotonic()
                fetching = True
                try:
                    rate = await self.source.fetch()
                    fetching = False
                    await self.accept(rate, "rest")
                    if self.state != "observing":
                        await self._audit("aud_reference.observing", {"source": FX_SOURCE})
                    self.state, self.error = "observing", None
                    recovered = True
                except Exception as exc:
                    self.state = "reconnecting"
                    self.error = exc.reason if isinstance(exc, FeedError) else type(exc).__name__
                    # Only the first read timeout following a successful poll can
                    # consume time from the interval. Never run concurrent retries.
                    if fetching and recovered and isinstance(exc, httpx.ReadTimeout):
                        wait = max(5.0, POLL_SECONDS - (monotonic() - started))
                    elif isinstance(exc, FeedError):
                        wait = max(wait, exc.retry_after)
                    recovered = False
                    await self._audit(
                        "aud_reference.retry", {"reason": self.error, "retry_seconds": wait}
                    )
                await asyncio.sleep(wait)
        finally:
            self.state = "stopped"
