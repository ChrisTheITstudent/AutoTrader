"""Point-in-time evidence from existing provider policies, for offline replay only."""

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.market_data.aud_reference import FX_SOURCE, AudReference
from app.market_data.aud_venues import IR, VENUES
from app.market_data.depth_feed import DepthFeed
from app.market_data.feed import MarketFeed
from app.market_data.micro_feed import MicroFeed
from app.market_data.models import integer
from app.market_data.reference_feed import RedundantReferenceFeed
from app.market_data.reference_models import BACKUP_SOURCES, PAIRS
from app.paper.history import TTL, encode

VERSION: Final = "provider-decisions-v1"
MAX_BYTES = 64 * 1024 * 1024
MAX_EVENTS = 50_000
Row = dict[str, Any]


def digest(value: object) -> str:
    return hashlib.sha256(encode(value).encode("ascii")).hexdigest()


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, hide_input_in_errors=True)


class Book(_Strict):
    update_id: int
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class Price(_Strict):
    price: str | None
    event_ms: int | None
    received_ms: int | None
    fresh: bool
    indicative_aud: str | None


class Selection(_Strict):
    state: str
    reason: str
    evaluated_ms: int | None
    selected: dict[str, str | int] | None
    primary_fresh: bool
    backup_qualification: dict[str, str]
    eligible: list[str]
    book: Book | None
    price: Price


class Conversion(_Strict):
    basis: str
    trade_source: str | None
    trade: dict[str, str | int] | None
    quote_source: Literal["kraken_spot", "independent_reserve"] | None
    quote: dict[str, str | int] | None
    quote_usable: bool
    trade_aligned: bool
    conflict: str | None


class Frame(_Strict):
    at_ms: int
    orders_known: bool
    symbols: dict[str, Selection]
    aud: Conversion


class Policy(_Strict):
    stale_ms: int = Field(gt=0, le=TTL)
    deviation_bps: int = Field(ge=10, le=100)


class Tape(_Strict):
    version: Literal["provider-decisions-v1"]
    policy: Policy
    frames: list[Frame] = Field(min_length=1, max_length=MAX_EVENTS)


def _by_symbol(rows: list[Row]) -> dict[str, Row]:
    indexed = {r["symbol"]: r for r in rows}
    if len(rows) != len(indexed) or set(indexed) != set(PAIRS):
        raise ValueError("missing or duplicate provider symbol")
    return indexed


def _conversion(status: Row, aligned: bool) -> Conversion:
    quote_source = status["quote_source"]
    quote = None
    if quote_source == FX_SOURCE:
        quote = status["quote"]
    elif quote_source == IR:
        quote = status["book"]["quote"]
    source, trade = None, None
    if status["basis"] == "last_trade":
        source = status["selected_source"]
        if source == FX_SOURCE and status["trade_fresh"]:
            trade = status["rate"]
        else:
            trade = next((v["trade"] for v in status["venues"]
                          if v["source"] == source and v["fresh"]), None)
        if (
            trade is None or trade["trade_ms"] != status["selected_event_ms"]
            or trade["aud_per_usdt"] != status["selected_aud_per_usdt"]
        ):
            raise ValueError("inconsistent selected AUD trade")
    return Conversion(
        basis=status["basis"], trade_source=source, trade=trade, quote_source=quote_source,
        quote=quote, quote_usable=status["quote_usable"], trade_aligned=aligned,
        conflict=status["conflict_key"],
    )


@dataclass(frozen=True)
class Feeds:
    candles: MarketFeed
    reference: RedundantReferenceFeed
    aud: AudReference
    depth: DepthFeed

    def policy(self) -> Policy:
        ref = self.reference
        sources = [w.source for w in self.aud.venues]
        stale = self.candles.stale_ms
        if (
            not isinstance(ref.primary, MicroFeed) or not ref.primary.enabled
            or ref.primary.stale_ms != stale
            or not all((self.candles.enabled, ref.enabled, self.aud.enabled, self.depth.enabled,
                     self.aud.quotes.enabled, self.aud.book.enabled, self.aud.stream_enabled))
            or tuple(sources) != VENUES or set(ref.workers) != set(PAIRS)
            or set(ref.tertiary_workers) != set(PAIRS) or set(ref.policies) != set(PAIRS)
            or ref.primary_stale_ms != stale or any(w.stale_ms != stale for w in self.depth.workers)
            or any(p.primary_stale_ms != stale or p.max_deviation_bps != ref.max_deviation_bps
                   for p in ref.policies.values())
        ):
            raise ValueError("incomplete or inconsistent provider configuration")
        return Policy(stale_ms=stale, deviation_bps=ref.max_deviation_bps)

    def read(self, t: int, orders_known: bool) -> Frame:
        # All four public snapshots run on the caller's event loop without yielding.
        # No policy step, clock advance, external request or feed mutation here.
        candles = _by_symbol(self.candles.snapshot(t)["symbols"])
        references = self.reference.snapshot(t)
        if references["execution_data_available_from_fallback"] is not False:
            raise ValueError("unexpected reference semantics")
        refs = _by_symbol(references["symbols"])
        books = _by_symbol([w.snapshot(t) for w in self.depth.workers])
        status = self.aud.snapshot(list(candles.values()), t)
        converted = _by_symbol(status["symbols"])
        symbols = {}
        for symbol, decision in refs.items():
            venues = decision["backup_venues"]
            if tuple(v["source"] for v in venues) != BACKUP_SOURCES:
                raise ValueError("incomplete reference evidence")
            raw = books[symbol]["book"] if books[symbol]["fresh"] else None
            book = Book(update_id=raw["update_id"], sha256=digest(raw)) if raw else None
            candle = candles[symbol]
            if candle["event_ms"] != converted[symbol]["price_event_ms"]:
                raise ValueError("mismatched conversion clock")
            price = Price(price=candle["price"], event_ms=candle["event_ms"],
                          received_ms=candle["received_ms"], fresh=candle["fresh"],
                          indicative_aud=converted[symbol]["indicative_aud"])
            symbols[symbol] = Selection(
                state=decision["state"], reason=decision["reason"],
                evaluated_ms=self.reference.evaluated_ms.get(symbol),
                selected=decision["selected"], primary_fresh=decision["primary_fresh"],
                backup_qualification={v["source"]: v["qualification"] for v in venues},
                eligible=[v["source"] for v in venues if v["eligible"]],
                book=book, price=price,
            )
        aligned = status["basis"] == "last_trade" and all(
            p.price.indicative_aud is not None for p in symbols.values()
        )
        return Frame(at_ms=t, orders_known=orders_known, symbols=symbols,
                     aud=_conversion(status, aligned))


class Recorder:
    """One bounded, append-only offline scenario. Discard on a failed sample."""

    def __init__(self, feeds: Feeds):
        self._feeds = feeds
        self._policy = feeds.policy()
        self._frames: list[Frame] = []
        self._size = 0
        self._failed = False

    def sample(self, at_ms: int, *, orders_known: bool) -> None:
        if self._failed:
            raise ValueError("failed provider recording")
        self._failed = True
        t = integer(at_ms)
        if self._frames and t <= self._frames[-1].at_ms:
            raise ValueError("duplicate or unordered provider sample")
        if len(self._frames) >= MAX_EVENTS or self._feeds.policy() != self._policy:
            raise ValueError("provider limit or policy changed")
        frame = self._feeds.read(t, orders_known)
        self._size += len(encode(frame.model_dump())) + 1
        if self._size > MAX_BYTES:
            raise ValueError("provider recording too large")
        self._frames.append(frame)
        self._failed = False

    def export(self) -> bytes:
        if self._failed or not self._frames:
            raise ValueError("incomplete provider recording")
        tape = Tape(version=VERSION, policy=self._policy, frames=self._frames).model_dump()
        result = encode(dict(tape=tape, sha256=digest(tape))).encode("ascii")
        if len(result) > MAX_BYTES:
            raise ValueError("provider recording too large")
        return result


def read_tape(raw: bytes) -> Tape:
    """Check the exact encoding and digest. The source must still be trusted."""
    if len(raw) > MAX_BYTES:
        raise ValueError("provider recording too large")
    try:
        data = json.loads(raw)
        tape = Tape.model_validate(data["tape"])
        payload = tape.model_dump()
        if raw == encode(dict(tape=payload, sha256=digest(payload))).encode("ascii"):
            return tape
    except (KeyError, ValueError, RecursionError, TypeError):
        pass
    raise ValueError("invalid provider recording")
