"""One simultaneous M2 decision, immutable full-depth inputs and M4 checks."""

from dataclasses import asdict, dataclass
from decimal import Decimal as D
from typing import Any

from sqlalchemy.orm import Session

from app.db import MarketAggregateTrade
from app.market_data.aud_quote import AudQuote
from app.market_data.aud_reference import FX_SOURCE
from app.market_data.depth_models import TOP_LEVELS, levels
from app.market_data.micro_feed import MicroFeed
from app.market_data.micro_models import BookQuote, identifier
from app.market_data.models import SOURCE, FeedError, integer
from app.observer.prices import INTERVAL, SYMBOLS
from app.paper.history import History
from app.paper.venue import Rules, positive
from app.risk.evidence import Observation, snapshot
from app.risk.pricing import Market
from app.risk.reconcile import Key, _quote, _reference, _trade, reconcile_frame
from app.risk.recording import Feeds, Frame, Policy
from app.watch_replay.ledger import RULES
from app.watch_replay.types import Frame as Tick

Row = dict[str, Any]
TICK = D("0.00001")
POLICY = Policy(stale_ms=15000, deviation_bps=100)


def _original(micro: MicroFeed, symbol: str, key: int) -> Row | None:
    # During a storage flush the websocket receipt may still be in the pending batch.
    for trade in reversed(micro.pending):
        if trade.symbol == symbol and trade.trade_id == key:
            return asdict(trade)
    with Session(micro.engine) as db:
        stored = db.get(MarketAggregateTrade, (SOURCE, symbol, key))
        if stored is None:
            return None
        return {c.name: getattr(stored, c.name) for c in stored.__table__.columns}


def capture(feeds: Feeds, now: int, rules: dict[str, Rules]) -> Row:
    """Do not await between provider snapshots. Keep the exact trade receipt at decision."""
    primary = feeds.reference.primary
    if not isinstance(primary, MicroFeed) or feeds.policy() != POLICY:
        raise ValueError("incorrect public policy")
    frame = feeds.read(now, orders_known=True)
    depth = {w.symbol: w.snapshot(now)["book"] for w in feeds.depth.workers}
    aud = feeds.aud.snapshot([], now)
    originals = {}
    for s, decision in frame.symbols.items():
        selected = decision.selected
        if selected and selected["source"] == SOURCE:
            originals[s] = _original(primary, s, identifier(selected["trade_id"]))
    filters = {s: {k: format(v, "f") if isinstance(v, D) else v
                   for k, v in asdict(r).items()} for s, r in rules.items()}
    return dict(at_ms=now, frame=frame.model_dump(), depth=depth, originals=originals,
                conversion=aud, rules=filters)


def _filters(raw: Row) -> dict[str, Rules]:
    if set(raw) != set(SYMBOLS):
        return {}
    result = {}
    for s in SYMBOLS:
        r, floor = raw[s], RULES[s]
        tick, step = positive(r["tick"]), positive(r["step"])
        if (s != r["symbol"] or floor.tick % tick or floor.step % step):
            return {}
        bound = D(200) if r["maximum"] is None else min(D(200), positive(r["maximum"]))
        value = Rules(s, max(floor.min_price, positive(r["min_price"])),
                      min(floor.max_price, positive(r["max_price"])), floor.tick,
                      max(floor.min_qty, positive(r["min_qty"])),
                      min(floor.max_qty, positive(r["max_qty"])), floor.step,
                      max(floor.minimum, positive(r["minimum"])), bound)
        if (value.min_price > value.max_price or value.min_qty > value.max_qty
                or value.minimum > bound):
            return {}
        result[s] = value
    return result


def _depth(s: str, raw: Row, at: int) -> Row:
    if (s != raw["symbol"] or not integer(raw["event_ms"]) <= integer(raw["received_ms"]) <= at
            or raw["display_levels_per_side"] != TOP_LEVELS):
        raise FeedError("invalid_depth")
    identifier(raw["update_id"])
    for key in ("asks", "bids"):
        prices = [positive(p) for p, _ in levels(raw[key], TOP_LEVELS, positive=True)]
        if len(prices) != TOP_LEVELS or prices != sorted(prices, reverse=key == "bids"):
            raise FeedError("invalid_depth")
    if D(raw["asks"][0][0]) <= D(raw["bids"][0][0]):
        raise FeedError("crossed_depth")
    return dict(**raw, sampled_ms=at, source=SOURCE)


class Instant(History):
    """Only inputs visible at the current call. Use the existing History selection logic."""

    def __init__(self, raw: Row, now: int, *, only: str | None = None):
        self.books = {s: [] for s in SYMBOLS}
        self.times = {s: [] for s in SYMBOLS}
        self.quotes = {"kraken_spot": [], "independent_reserve": []}
        for s in SYMBOLS:
            if only in (None, s) and raw["depth"][s] is not None:
                self.books[s].append(_depth(s, raw["depth"][s], now))
                self.times[s].append(now)
        aud = raw["conversion"]
        if aud["quote_fresh"] and aud["quote_state"] == "observing":
            self.quotes["kraken_spot"].append(AudQuote(**aud["quote"]))
        if aud["book"]["fresh"] and aud["book"]["state"] == "observing":
            self.quotes["independent_reserve"].append(AudQuote(**aud["book"]["quote"]))


def _trades(raw: Row, f: Frame) -> dict[Key, Row]:
    trades: dict[Key, Row] = {}
    for s, trade in raw["originals"].items():
        if trade and (trade["symbol"] == s and trade.get("source", SOURCE) == SOURCE
                      and trade["event_ms"] is not None
                      and trade["trade_ms"] <= trade["event_ms"] <= f.at_ms):
            trades[SOURCE, s, trade["trade_id"]] = trade
    # Keep the current published AUD receipt, including later confirmations of
    # the same trade. Do not substitute the database's first receipt.
    aud = raw["conversion"]
    if f.aud.basis == "last_trade":
        venue = aud["selected_source"]
        if (not aud["fresh"] or aud["conflict_key"] or aud["basis"] != f.aud.basis
                or aud["quote_source"] != f.aud.quote_source or not aud["quote_usable"]):
            raise FeedError("conversion_unavailable")
        if venue == FX_SOURCE and aud["trade_fresh"]:
            rate = aud["rate"]
            key = rate["trade_id"]
        else:
            active = {v["source"]: v["trade"] for v in aud["venues"]
                      if v["fresh"] and v["state"] == "observing"}
            if venue not in active or len(set(active) | {aud["quote_source"]}) < 2:
                raise FeedError("unconfirmed_conversion")
            rate = active[venue]
            key = rate["native_id"]
        trades[venue, "USDTAUD", key] = rate
    return trades


def _marks(raw: Row, now: int) -> dict[str, tuple[History, Observation]]:
    """Repeat M4 checks for valuation only. Do not invent a replacement decision."""
    found: dict[str, tuple[History, Observation]] = {}
    try:
        frame = Frame.model_validate(raw["frame"])
        if not frame.orders_known or frame.at_ms != now or set(frame.symbols) != set(SYMBOLS):
            return found
        trades = _trades(raw, frame)
        aud = frame.aud
        if (_trade(frame, trades, POLICY) is None or aud.basis != "last_trade"
                or not aud.quote_usable or aud.conflict is not None):
            return found
    except (ValueError, TypeError, KeyError, FeedError):
        return found
    for sym, item in frame.symbols.items():
        if item.price.indicative_aud is None:
            continue
        try:
            history = Instant(raw, now, only=sym)
            stamp = _quote(frame, history)
            ref = _reference(sym, item, now, history, trades, POLICY)
            if stamp is not None and ref is not None:
                mark = Observation(now, {sym: ref}, aud.quote_source, stamp, aud.quote_usable,
                                   True, False, frame.orders_known, qualified_until_ms=now)
                found[sym] = history, mark
        except (ValueError, TypeError, KeyError, FeedError):
            continue
    return found


@dataclass(frozen=True)
class Evidence:
    tick: Tick
    history: History | None
    check: Observation | None
    market: Market | None
    rules: dict[str, Rules]
    reasons: list[str]
    marks: dict[str, tuple[History, Observation]] | None = None

    def held(self, s: str | None, rules: dict[str, Rules]) -> Market | None:
        if s and self.marks and s in self.marks:
            history, mark = self.marks[s]
            return snapshot(history, self.tick.at_ms, mark, {s: rules[s]}, TICK)[0]
        if s and self.history and self.check:
            return snapshot(self.history, self.tick.at_ms, self.check, {s: rules[s]}, TICK)[0]
        return None


def _top(s: str, b: Row) -> BookQuote:
    bid, bq = b["bids"][0]
    ask, aq = b["asks"][0]
    return BookQuote(s, b["update_id"], bid, bq, ask, aq, b["received_ms"])


def assess(raw: Row, start: int) -> Evidence:
    now = integer(raw["at_ms"])
    slot = (now-start)//INTERVAL
    rules = _filters(raw["rules"])
    try:
        f = Frame.model_validate(raw["frame"])
        if f.at_ms != now or not f.orders_known:
            raise ValueError("unverified decision clock")
        history = Instant(raw, now)
        check = reconcile_frame(f, history, _trades(raw, f), POLICY)
        market, reasons = snapshot(history, now, check, rules or RULES, TICK)
        if not rules:
            reasons.append("venue_filters_unavailable")
            market = None
        if market:
            btc, eth = (_top(s, market.books[s]) for s in SYMBOLS)
            tick = Tick(slot, now, btc, eth,
                        market.fx, market.source)
        else:
            tick = Tick(slot, now, None, None, None, None, tuple(reasons))
        return Evidence(tick, history, check, market, rules, reasons)
    except (FeedError, ValueError) as exc:
        reason = exc.reason if isinstance(exc, FeedError) else "unverified_provider_evidence"
        tick = Tick(slot, now, None, None, None, None, (reason,))
        return Evidence(tick, None, None, None, rules, [reason], _marks(raw, now))
