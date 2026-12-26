"""Make M2 archives and matching M4 publications from the same invented ticks."""

import re
from dataclasses import dataclass
from decimal import Context, Decimal, localcontext
from itertools import pairwise
from typing import Never

from sqlalchemy import Engine

from app.db import Base, make_engine
from app.influences.registry import MAX_TIME, SYMBOLS
from app.market_data.archive import MAX_WINDOW, capture
from app.market_data.aud_quote import AudQuote, save_quote
from app.market_data.aud_reference import FX_SOURCE, AudRate, AudReference, save_rate
from app.market_data.depth_feed import DepthFeed
from app.market_data.depth_models import TOP_LEVELS, DepthDelta, DepthSnapshot, LocalBook
from app.market_data.depth_storage import save_depth
from app.market_data.feed import MarketFeed
from app.market_data.micro_feed import MicroFeed
from app.market_data.micro_models import AggregateTrade, BookQuote
from app.market_data.micro_storage import save_micro
from app.market_data.models import MINUTE_MS, Candle
from app.market_data.reference_feed import RedundantReferenceFeed
from app.risk.publications import PublicationRecorder
from app.risk.recording import Feeds


@dataclass(frozen=True, slots=True)
class Tick:
    """One simultaneous publication. Prices are asks, with a one-cent spread."""

    at_ms: int
    btc: str = "100.00"
    eth: str = "100.00"
    ask_qty: str = "1"
    orders_known: bool = True
    depth: bool = True

    def __post_init__(self) -> None:
        if (
            type(self.at_ms) is not int or not 0 <= self.at_ms < MAX_TIME
            or type(self.orders_known) is not bool or type(self.depth) is not bool
        ):
            raise ValueError("invalid synthetic tick")
        for price in (self.btc, self.eth):
            # Keep all 20 levels within the synthetic venue's price limits.
            if (
                type(price) is not str or not re.fullmatch(r"[0-9]{1,6}(\.[0-9]{1,2})?", price)
                or not TOP_LEVELS <= Decimal(price) <= 1_000_000 - TOP_LEVELS
            ):
                raise ValueError("invalid synthetic ask")
        if (
            type(self.ask_qty) is not str
            or not re.fullmatch(r"[0-9]{1,3}(\.[0-9]{1,8})?", self.ask_qty)
            or Decimal(self.ask_qty) <= 0
        ):
            raise ValueError("invalid synthetic quantity")


class _Offline:
    """Every transport operation fails, even if a feed is accidentally started."""

    def _refuse(self, *args: object, **kwargs: object) -> Never:
        raise RuntimeError("offline simulation only")

    discover = history = history_range = stream = fetch = _refuse
    depth_snapshot = depth_stream = micro_stream = aggregate_history = _refuse


def _sample(feeds: Feeds, micro: MicroFeed, rec: PublicationRecorder, tick: Tick, n: int) -> None:
    t = tick.at_ms
    start = t - t % MINUTE_MS
    prices = {"BTCUSDT": tick.btc, "ETHUSDT": tick.eth}
    for worker in feeds.depth.workers:
        symbol = worker.symbol
        price = prices[symbol]
        ask = Decimal(price)
        bid = ask - Decimal("0.01")
        worker.state, worker.book = "streaming", None
        if tick.depth:
            bids = tuple((str(bid - i), "1") for i in range(TOP_LEVELS))
            asks = tuple((str(ask + i), tick.ask_qty if not i else "1") for i in range(TOP_LEVELS))
            worker.book = LocalBook(DepthSnapshot(symbol, n - 1, bids, asks))
            worker.book.apply(DepthDelta(symbol, n, n, t, t, (), ()))
            observation = worker.book.observation(t, worker.stale_ms)
            if observation is None:
                raise ValueError("missing synthetic depth")
            save_depth(micro.engine, observation, t)
        candle = Candle(
            symbol, start, start + MINUTE_MS - 1, price, price, price, price,
            "1", price, 1, False,
        )
        feeds.candles.prices[symbol] = (candle, t, t)
        trade = AggregateTrade(symbol, n, t, price, "1", False, n, n, t, t, "websocket")
        quote = BookQuote(symbol, n, str(bid), "1", price, tick.ask_qty, t)
        micro.latest_trades[symbol], micro.quotes[symbol] = trade, quote
        save_micro(micro.engine, [trade], [quote])

    # Use the real reference policy synchronously. No backup has an observation.
    ref = feeds.reference
    primaries = ref.primary_observations(t)
    for symbol, policy in ref.policies.items():
        ref.decisions[symbol] = policy.evaluate(t, primaries.get(symbol), None, None)
        ref.evaluated_ms[symbol] = t

    aud = feeds.aud
    rate = AudRate(n, t, t, "1.4995")
    save_rate(micro.engine, rate)
    aud.rate = aud.highest = rate
    aud.state = "observing"
    rec.trade(t, rate, "rest")
    conversion = AudQuote(t, t, "1.499", "1.500", "100", "100")
    arrival = rec.arrival(FX_SOURCE, conversion)
    aud.quotes.quote = save_quote(micro.engine, conversion)
    aud.quotes.state = "observing"
    rec.publish(t, arrival)
    rec.sample(t, orders_known=tick.orders_known)


def _record(db: Engine, ticks: tuple[Tick, ...]) -> bytes:
    source = _Offline()
    micro = MicroFeed(db, source, SYMBOLS, True, 15, 24, 100_000)
    feeds = Feeds(
        MarketFeed(db, source, SYMBOLS, True, 241, 15),
        RedundantReferenceFeed(db, micro, source, SYMBOLS, True, 15, 100, source),
        AudReference(db, source, True, quote_enabled=True, venues_enabled=True,
                     stream_enabled=True, book_enabled=True),
        DepthFeed(db, source, SYMBOLS, True, 15, 24, 10_000),
    )
    feeds.candles.state = micro.state = "streaming"
    rec = PublicationRecorder(feeds)
    for n, tick in enumerate(ticks, 1):
        _sample(feeds, micro, rec, tick, n)
    return rec.export()


def build(ticks: tuple[Tick, ...]) -> tuple[tuple[bytes, ...], bytes]:
    """Create one disposable, chronological experiment. Never pad an empty hour."""
    if (
        type(ticks) is not tuple or not 1 <= len(ticks) <= 256
        or any(type(t) is not Tick for t in ticks)
        or any(b.at_ms <= a.at_ms for a, b in pairwise(ticks))
        or ticks[-1].at_ms - ticks[0].at_ms > 86_401_000
    ):
        raise ValueError("invalid synthetic timeline")
    db = make_engine("sqlite://")
    try:
        Base.metadata.create_all(db)
        with localcontext(Context(prec=160)):
            raw = _record(db, ticks)
            end = ticks[-1].at_ms + 1
            segments = tuple(
                capture(db, symbol, start, min(start + MAX_WINDOW, end))
                for symbol in SYMBOLS
                for start in range(ticks[0].at_ms, end, MAX_WINDOW)
            )
            return segments, raw
    finally:
        db.dispose()
