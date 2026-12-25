"""Optional, sampled Kraken public USDT/AUD best bid and offer."""

import asyncio
import json
import logging
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import datetime
from decimal import Decimal, localcontext
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Engine
from websockets.asyncio.client import ClientConnection
from websockets.exceptions import WebSocketException

from app.db import MarketAudQuote, record_event
from app.market_data.models import FeedError, decimal_text, integer, numeric_text
from app.market_data.source import now_ms
from app.market_data.ws_client import connect

MAX_AGE = 15_000
PAIR = "USDT/AUD"
SUBSCRIBE = {"channel": "ticker", "event_trigger": "bbo", "snapshot": True}


class WideQuote(FeedError):
    """Fresh uncrossed prices outside the spread limit. Never a usable quote."""

    def __init__(self, event_ms: int) -> None:
        super().__init__("invalid_quote_spread")
        self.event_ms = event_ms


class ExpiredQuote(FeedError):
    """A structurally valid quote beyond the exchange age limit."""


@dataclass(frozen=True, slots=True)
class AudQuote:
    event_ms: int
    received_ms: int
    bid: str
    ask: str
    bid_qty: str
    ask_qty: str

    def __post_init__(self) -> None:
        age = integer(self.received_ms) - integer(self.event_ms)
        if age < -5000:
            raise FeedError("invalid_quote_age")
        for field in (self.bid, self.ask, self.bid_qty, self.ask_qty):
            decimal_text(field, positive=True)
        with localcontext() as ctx:
            ctx.prec = 60
            bid, ask = Decimal(self.bid), Decimal(self.ask)
            if bid >= ask:
                raise FeedError("invalid_quote_spread")
            if (ask - bid) * 10000 > bid * 25:
                if age <= MAX_AGE:
                    raise WideQuote(self.event_ms)
                raise FeedError("invalid_quote_spread")

        if age > MAX_AGE:
            raise ExpiredQuote("invalid_quote_age")

    @property
    def midpoint(self) -> Decimal:
        with localcontext() as ctx:
            ctx.prec = 60
            return (Decimal(self.bid) + Decimal(self.ask)) / 2

    def fresh(self, current: int) -> bool:
        return (
            -5000 <= current - self.event_ms <= MAX_AGE
            and 0 <= current - self.received_ms <= MAX_AGE
        )


def parse_quote(message: dict[str, Any], received: int) -> AudQuote:
    try:
        (row,) = message["data"]
        stamp = row["timestamp"]
        if (
            message["channel"] != "ticker"
            or message["type"] not in ("snapshot", "update")
            or row["symbol"] != PAIR
            or not stamp.endswith("Z")
        ):
            raise FeedError("unexpected_quote")
        dt = datetime.fromisoformat(stamp)
        event = int(dt.timestamp()) * 1000 + dt.microsecond // 1000
        return AudQuote(
            event,
            received,
            numeric_text(row["bid"]),
            numeric_text(row["ask"]),
            numeric_text(row["bid_qty"]),
            numeric_text(row["ask_qty"]),
        )
    except (KeyError, ValueError, TypeError, AttributeError, OverflowError) as exc:
        raise FeedError("invalid_quote") from exc


def save_quote(engine: Engine, quote: AudQuote, source: str = "kraken_spot") -> AudQuote:
    """Return the first durable observation. A replay cannot refresh its receipt."""
    if source not in ("kraken_spot", "independent_reserve"):
        raise FeedError("unexpected_quote_source")
    factory = pg_insert if engine.dialect.name == "postgresql" else sqlite_insert
    model = MarketAudQuote
    scope = (model.source == source, model.pair == "USDTAUD")
    with engine.begin() as conn:
        inserted = conn.execute(
            factory(model).on_conflict_do_nothing(),
            {"source": source, "pair": "USDTAUD", **asdict(quote)},
        )
        persisted = quote
        if inserted.rowcount != 1:
            stored = conn.execute(
                select(model.received_ms, model.bid, model.ask, model.bid_qty, model.ask_qty)
                .where(*scope, model.event_ms == quote.event_ms)
            ).one_or_none()
            if stored is None:
                raise FeedError("missing_aud_quote")
            persisted = AudQuote(
                quote.event_ms, stored.received_ms, stored.bid, stored.ask,
                stored.bid_qty, stored.ask_qty,
            )
            if (
                Decimal(persisted.bid) != Decimal(quote.bid)
                or Decimal(persisted.ask) != Decimal(quote.ask)
                or Decimal(persisted.bid_qty) != Decimal(quote.bid_qty)
                or Decimal(persisted.ask_qty) != Decimal(quote.ask_qty)
            ):
                raise FeedError("conflicting_aud_quote")
        cutoff = conn.scalar(
            select(model.event_ms)
            .where(*scope)
            .order_by(model.event_ms.desc())
            .offset(9999)
            .limit(1)
        )
        oldest = max(cutoff or 0, quote.received_ms - 604_800_000)
        conn.execute(delete(model).where(*scope, model.event_ms < oldest))
    return persisted


class QuoteFeed:
    def __init__(self, engine: Engine, enabled: bool) -> None:
        self.engine = engine
        self.enabled = enabled
        self.quote: AudQuote | None = None
        self.state = "starting" if enabled else "disabled"
        self.last_event = -1
        self.expired_snapshots = 0
        self.recovered_snapshots = 0
        self.retries = 0
        self.phase = "idle"
        self.frames: Counter[str] = Counter()
        self.retry_causes: Counter[str] = Counter()
        self.last_retry: str | None = None
        self.last_delay = 0
        self._skipped: AudQuote | None = None

    def diagnostics(self, current: int) -> dict[str, Any]:
        """No prices or raw errors. A skipped frame is never a replacement quote."""
        return {
            "phase": self.phase,
            "frames": dict(self.frames),
            "retry_causes": dict(self.retry_causes),
            "last_retry": self.last_retry,
            "last_delay_s": self.last_delay,
            "skipped_fresh": bool(
                self.phase == "receiving" and self._skipped and self._skipped.fresh(current)
            ),
        }

    def retry_cause(self, exc: Exception) -> str:
        if isinstance(exc, FeedError) and exc.reason == "conflicting_aud_quote":
            return "invalid_frame"
        if self.phase == "saving":
            return "storage"
        if isinstance(exc, FeedError):
            if exc.reason == "quote_stream_stalled":
                return "no_progress"
            if exc.reason == "quote_expired_during_save":
                return "expired_during_save"
            if exc.reason == "venue_offline":
                return "offline"
            if exc.reason == "subscription_rejected":
                return "subscription"
            return "invalid_frame"
        if isinstance(exc, TimeoutError):
            return "read_timeout" if self.phase == "receiving" else "connection_timeout"
        if isinstance(exc, (ValueError, TypeError, AttributeError, IndexError, KeyError)):
            return "invalid_frame"
        return "connection" if isinstance(exc, (OSError, WebSocketException)) else "other"

    async def audit(self, state: str, **details: Any) -> None:
        self.state = state
        try:
            await asyncio.to_thread(record_event, self.engine, "aud_quote." + state, details)
        except Exception:
            logging.getLogger(__name__).warning("aud_quote_audit_unavailable")

    async def stream(self) -> None:
        async with connect(
            "wss://ws.kraken.com/v2", open_timeout=10, close_timeout=2, max_size=65536, max_queue=16
        ) as ws:
            try:
                await self.receive(ws)
            finally:
                # Invalidate before the socket close handshake can block.
                self.quote = None
                self._skipped = None

    async def receive(self, ws: ClientConnection) -> None:
        await ws.send(
            json.dumps({"method": "subscribe", "params": {**SUBSCRIBE, "symbol": [PAIR]}})
        )
        self.phase = "receiving"
        ready = False
        first = True
        waiting = False
        deadline = asyncio.get_running_loop().time() + 30
        while True:
            if asyncio.get_running_loop().time() > deadline:
                raise FeedError("quote_stream_stalled")
            try:
                async with asyncio.timeout_at(deadline):
                    raw = await asyncio.wait_for(ws.recv(), 12)
            except TimeoutError as exc:
                if asyncio.get_running_loop().time() >= deadline:
                    raise FeedError("quote_stream_stalled") from exc
                raise
            msg = json.loads(raw, parse_float=Decimal)
            if msg.get("channel") == "status":
                if msg["data"][0]["system"] != "online":
                    raise FeedError("venue_offline")
                continue
            if msg.get("method") == "subscribe":
                if (
                    msg.get("success") is not True
                    or not {**SUBSCRIBE, "symbol": PAIR}.items() <= msg["result"].items()
                ):
                    raise FeedError("subscription_rejected")
                self.frames["ack"] += 1
                ready = True
                continue
            if msg.get("channel") == "heartbeat":
                self.frames["heartbeat"] += 1
                continue
            if not ready:
                raise FeedError("unconfirmed_quote")
            snapshot = msg.get("type") == "snapshot"
            if snapshot and not first:
                raise FeedError("unexpected_quote_snapshot")
            first = False
            try:
                sample = parse_quote(msg, now_ms())
            except ExpiredQuote:
                if not snapshot:
                    raise
                # No price, timestamp or deadline credit for an old opening snapshot.
                self.quote = None
                self.expired_snapshots += 1
                waiting = True
                await self.audit("awaiting_update", reason="expired_snapshot")
                continue
            if sample.event_ms < self.last_event:
                raise FeedError("regressed_quote")
            if sample.event_ms == self.last_event:
                self.frames["duplicate"] += 1
                continue
            deadline = asyncio.get_running_loop().time() + 30
            self.last_event = sample.event_ms
            if (
                self.quote
                and self.quote.fresh(sample.received_ms)
                and sample.received_ms - self.quote.received_ms < 2000
            ):
                self.frames["sampled_out"] += 1
                self._skipped = sample
                continue
            self._skipped = None
            self.phase = "saving"
            sample = await asyncio.to_thread(save_quote, self.engine, sample)
            self.phase = "receiving"
            if not sample.fresh(now_ms()):
                raise FeedError("quote_expired_during_save")
            self.frames["published"] += 1
            self.quote = sample
            if waiting:
                self.recovered_snapshots += 1
                waiting = False
            if self.state != "observing":
                await self.audit("observing", event_ms=sample.event_ms)

    async def run(self) -> None:
        if not self.enabled:
            return
        delay = 5
        try:
            while self.enabled:
                self.phase = "connecting"
                try:
                    await self.stream()
                except Exception as exc:
                    if self.state == "observing":
                        delay = 5
                    self.quote = self._skipped = None
                    reason = exc.reason if isinstance(exc, FeedError) else type(exc).__name__
                    self.retries += 1
                    self.last_retry = self.retry_cause(exc)
                    self.retry_causes[self.last_retry] += 1
                    self.last_delay = delay
                    self.phase = "backoff"
                    await self.audit("retry", reason=reason, delay=delay)
                    await asyncio.sleep(delay)
                    delay = min(120, delay * 2)
        finally:
            self.quote = self._skipped = None
            self.phase = self.state = "stopped"
