"""Ordered, synthetic AUD publications and the decisions that could see them."""

from dataclasses import asdict
from decimal import Context, Decimal, localcontext
from typing import Any

from app.market_data.aud_quote import AudQuote
from app.market_data.aud_reference import FX_PAIR, FX_SOURCE
from app.market_data.aud_stream import AudRate, same_trade
from app.market_data.aud_venues import (
    IR,
    MAX_RECEIPT_AGE_MS,
    MAX_TRADE_AGE_MS,
    VENUES,
    VenueTrade,
)
from app.market_data.micro_models import identifier
from app.market_data.models import decimal_text, integer
from app.paper.history import encode
from app.risk.reconcile import Key
from app.risk.recording import MAX_BYTES, MAX_EVENTS, Feeds, Frame, Policy

VERSION = "provider-decisions-v2"
Row = dict[str, Any]
Trade = AudRate | VenueTrade


def require(condition: bool) -> None:
    if not condition:
        raise ValueError("invalid offline publication evidence")


def trade_key(rate: Trade) -> Key:
    if isinstance(rate, AudRate):
        return FX_SOURCE, FX_PAIR, identifier(rate.trade_id)
    return rate.source, rate.pair, rate.native_id


class Timeline:
    """Build the same sequence at capture and on independent, forward-only replay."""

    def __init__(self, policy: Policy):
        self.policy = policy
        self.events: list[Row] = []
        self.size = 0
        self.last_sample = -1
        self.conflict_id = -1
        self.first: dict[Key, Trade] = {}
        self.kraken: dict[str, tuple[int, AudRate]] = {}
        self.high: AudRate | None = None
        self.rest_seen = self.rest_retired = 0
        self.venues: dict[str, tuple[int, VenueTrade]] = {}
        self.offline: set[str] = set()
        self.pending: dict[int, tuple[str, AudQuote]] = {}
        self.quotes: dict[str, tuple[int, AudQuote]] = {}
        self.arrivals: dict[tuple[str, int], AudQuote] = {}

    def _append(self, kind: str, at_ms: int, **fields: Any) -> int:
        seq = len(self.events) + 1
        require(seq <= MAX_EVENTS and integer(at_ms) >= 0)
        require(not self.events or self.events[-1]["at_ms"] <= at_ms)
        event = dict(kind=kind, seq=seq, at_ms=at_ms, **fields)
        self.size += len(encode(event)) + 1
        require(self.size <= MAX_BYTES)
        self.events.append(event)
        return seq

    def trade(self, at_ms: int, rate: Trade, transport: str, snapshot: bool) -> None:
        key = trade_key(rate)
        require(integer(rate.received_ms) <= integer(at_ms))
        require(integer(rate.trade_ms) <= rate.received_ms + 5000)
        require(type(snapshot) is bool and (not snapshot or transport == "stream"))
        first = self.first.setdefault(key, rate)
        if isinstance(rate, AudRate):
            require(transport in ("rest", "stream"))
            decimal_text(rate.aud_per_usdt, positive=True)
            require(isinstance(first, AudRate) and same_trade(first, rate))
            if transport in self.kraken:
                _, old = self.kraken[transport]
                require(rate.trade_id >= old.trade_id and rate.trade_ms >= old.trade_ms)
                require(rate.received_ms >= old.received_ms)
                # Stream duplicates are suppressed before publication.
                require(transport == "rest" or rate.trade_id != old.trade_id)
            if self.high is None or rate.trade_id > self.high.trade_id:
                require(self.high is None or rate.trade_ms >= self.high.trade_ms)
                self.high = rate
        else:
            require(transport == "rest" and isinstance(first, VenueTrade))
            require({**asdict(first), "received_ms": rate.received_ms} == asdict(rate))
            if rate.source in self.venues:
                _, previous = self.venues[rate.source]
                require(rate.trade_ms >= previous.trade_ms)
                require(rate.received_ms >= previous.received_ms)
                require(rate.source == IR or rate.identity >= previous.identity)
        seq = self._append("trade", at_ms, source=key[0], transport=transport,
                           snapshot=snapshot, rate=asdict(rate))
        if isinstance(rate, AudRate):
            self.kraken[transport] = (seq, rate)
        else:
            self.venues[rate.source] = (seq, rate)

    def arrival(self, source: str, quote: AudQuote) -> int:
        key = source, quote.event_ms
        require(source in (FX_SOURCE, IR) and key not in self.arrivals)
        seq = self._append("arrival", quote.received_ms, source=source, quote=asdict(quote),
                           transport="stream" if source == FX_SOURCE else "rest")
        self.pending[seq] = source, quote
        self.arrivals[key] = quote
        return seq

    def publish(self, at_ms: int, arrival: int) -> None:
        require(identifier(arrival) in self.pending)
        source, quote = self.pending.pop(arrival)
        if source in self.quotes:
            require(quote.event_ms > self.quotes[source][1].event_ms)
        seq = self._append("publish", at_ms, arrival=arrival)
        self.quotes[source] = seq, quote
        self.offline.discard(source)

    def _selection(
        self, t: int, rest: bool, stream: bool, active: list[str],
        observing: list[str], conflict_id: int,
    ) -> tuple[tuple[int, Trade] | None, tuple[int, AudQuote] | None, str, str | None]:
        # REST recovery needs a successful poll. The initial observing audit may
        # still be pending when the new publication first appears in the log.
        if rest:
            require("rest" in self.kraken and self.kraken["rest"][0] > self.rest_retired)
            self.rest_seen = self.kraken["rest"][0]
        else:
            self.rest_retired = self.rest_seen
        require(not stream or "stream" in self.kraken)
        # A tie chooses REST. A disconnected high ID cannot yield to an older trade.
        options = [
            self.kraken[k] for k, enabled in (("rest", rest), ("stream", stream))
            if enabled and k in self.kraken and self.high is not None
            and same_trade(self.kraken[k][1], self.high)
        ]
        chosen: tuple[int, Trade] | None = None
        if options:
            seq, rate = max(options, key=lambda item: item[1].received_ms)
            if (-5000 <= t - rate.trade_ms <= MAX_TRADE_AGE_MS
                    and 0 <= t - rate.received_ms <= MAX_RECEIPT_AGE_MS):
                chosen = (seq, rate)
        require(active == [s for s in VENUES if s in active])
        require(observing == [s for s in (FX_SOURCE, IR) if s in observing])
        # Reconnecting cannot make an earlier quote visible again. Both quote
        # workers require a successful, advancing publication before recovery.
        self.offline.update(set(self.quotes) - set(observing))
        require(not self.offline.intersection(observing) and set(observing) <= self.quotes.keys())
        backups = [self.venues[s] for s in active]
        require(all(b.fresh(t) for _, b in backups))
        fresh = {s: self.quotes[s] for s in observing
                 if s in self.quotes and self.quotes[s][1].fresh(t)}
        quote = fresh.get(FX_SOURCE) or fresh.get(IR)
        if self.high is not None and self.high.trade_id <= conflict_id:
            return None, None, "disagreement", "kraken_trade_identity"
        # Preserve the provider's tie order when identifying the two extrema.
        prices = {f"{b.source}/trade": Decimal(b.aud_per_usdt) for _, b in backups}
        if chosen:
            prices[f"{FX_SOURCE}/trade"] = Decimal(chosen[1].aud_per_usdt)
        prices.update({f"{s}/quote": q.midpoint for s, (_, q) in fresh.items()})
        with localcontext(Context(prec=60)):
            if prices:
                low, high = min(prices, key=prices.__getitem__), max(prices, key=prices.__getitem__)
                # Kraken alone compares with the trade. A second venue uses the low.
                bound = prices[low] if backups or IR in fresh else next(iter(prices.values()))
                if (prices[high] - prices[low]) * 100 > bound:
                    return None, None, "disagreement", f"low={low},high={high}"
        venues = set(active) | fresh.keys()
        if not chosen and backups and len(venues) >= 2:
            chosen = max(backups, key=lambda item: item[1].trade_ms)
        basis = "last_trade" if chosen else "quote_midpoint" if quote else "unavailable"
        return chosen, quote, basis, None

    def sample(
        self, frame: Frame, rest_observing: bool, stream_observing: bool,
        active_venues: list[str], quote_observing: list[str], conflict_id: int,
    ) -> None:
        t = integer(frame.at_ms)
        require(t > self.last_sample)
        require(type(rest_observing) is bool and type(stream_observing) is bool)
        require(isinstance(active_venues, list) and isinstance(quote_observing, list))
        require(type(conflict_id) is int and (conflict_id == -1 or identifier(conflict_id) >= 0))
        require(conflict_id >= self.conflict_id)
        require(conflict_id == -1 or (self.high is not None and conflict_id <= self.high.trade_id))
        self.conflict_id = conflict_id
        trade, quote, basis, conflict = self._selection(
            t, rest_observing, stream_observing, active_venues, quote_observing, conflict_id,
        )
        aud = frame.aud
        require(aud.basis == basis and aud.conflict == conflict)
        require(aud.trade == (asdict(trade[1]) if trade else None))
        require(aud.trade_source == (trade_key(trade[1])[0] if trade else None))
        require(aud.quote_usable == (quote is not None))
        require(aud.quote == (asdict(quote[1]) if quote else None))
        if quote:
            require(aud.quote_source is not None and self.quotes[aud.quote_source] == quote)
        self._append(
            "sample", t, frame=frame.model_dump(), rest_observing=rest_observing,
            stream_observing=stream_observing, active_venues=active_venues,
            quote_observing=quote_observing, conflict_id=conflict_id,
            trade_ref=trade[0] if trade else None, quote_ref=quote[0] if quote else None,
        )
        self.last_sample = t

    def export(self) -> bytes:
        require(self.last_sample >= 0)
        raw = encode(dict(version=VERSION, source="synthetic", policy=self.policy.model_dump(),
                          events=self.events)).encode("ascii")
        require(len(raw) <= MAX_BYTES)
        return raw


class PublicationRecorder:
    """One unconnected simulation. Record each successful publication before sampling."""

    def __init__(self, feeds: Feeds):
        self._feeds = feeds
        self._log = Timeline(feeds.policy())
        self._failed = False

    def _begin(self) -> Timeline:
        require(not self._failed)
        self._failed = True
        return self._log

    def trade(
        self, at_ms: int, rate: Trade, transport: str, snapshot: bool = False,
    ) -> None:
        self._begin().trade(at_ms, rate, transport, snapshot)
        self._failed = False

    def arrival(self, source: str, quote: AudQuote) -> int:
        ref = self._begin().arrival(source, quote)
        self._failed = False
        return ref

    def publish(self, at_ms: int, arrival: int) -> None:
        self._begin().publish(at_ms, arrival)
        self._failed = False

    def sample(self, at_ms: int, *, orders_known: bool) -> None:
        log = self._begin()
        require(self._feeds.policy() == log.policy)
        aud = self._feeds.aud
        frame = self._feeds.read(integer(at_ms), orders_known)
        # Check even the unselected channels. A sample cannot manufacture a publication.
        for name, value in (("rest", aud.rate), ("stream", aud.stream_rate)):
            require(value == (log.kraken[name][1] if name in log.kraken else None))
        require(aud.highest == log.high)
        observing = []
        for source, worker in ((FX_SOURCE, aud.quotes), (IR, aud.book)):
            # Kraken clears the quote before closing its socket and changing state.
            if worker.quote is None:
                continue
            require(worker.quote == (log.quotes[source][1] if source in log.quotes else None))
            if worker.state == "observing":
                observing.append(source)
        active = []
        for venue in aud.venues:
            name = venue.source
            require(venue.trade == (log.venues[name][1] if name in log.venues else None))
            if venue.available(at_ms) is not None:
                active.append(name)
        log.sample(frame, aud.state == "observing", aud.stream_state == "observing",
                   active, observing, aud.conflict_id)
        self._failed = False

    def export(self) -> bytes:
        require(not self._failed)
        return self._log.export()
