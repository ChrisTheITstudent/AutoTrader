"""Deterministic, unconnected market feeds for exercising real provider decisions."""

import asyncio
from decimal import Decimal

from app.db import Base, make_engine
from app.market_data.archive import capture
from app.market_data.aud_quote import AudQuote, save_quote
from app.market_data.aud_reference import AudRate, AudReference, KrakenPublicAudSource, save_rate
from app.market_data.depth_feed import DepthFeed
from app.market_data.depth_models import TOP_LEVELS, DepthDelta, DepthSnapshot, LocalBook
from app.market_data.depth_storage import save_depth
from app.market_data.feed import MarketFeed
from app.market_data.kraken_reference import KrakenPublicPriceSource
from app.market_data.micro_feed import MicroFeed
from app.market_data.micro_models import AggregateTrade, BookQuote
from app.market_data.micro_storage import save_micro
from app.market_data.models import MINUTE_MS, Candle
from app.market_data.okx_reference import OkxPublicPriceSource
from app.market_data.reference_feed import RedundantReferenceFeed
from app.market_data.source import BinancePublicSource

T = 1_800_000_000_000
BTC = "BTCUSDT"
ETH = "ETHUSDT"
SYMBOLS = (BTC, ETH)


class Rig:
    """Only the primary feeds have synthetic data by default. No worker task is started."""

    def __init__(self, *, best_ask_qty: str = "1", fx_ask_qty: str = "100") -> None:
        self.best_ask_qty, self.fx_ask_qty = best_ask_qty, fx_ask_qty
        self.db = make_engine("sqlite://")
        Base.metadata.create_all(self.db)
        source = BinancePublicSource()
        self.candles = MarketFeed(self.db, source, SYMBOLS, True, 241, 15)
        self.micro = MicroFeed(self.db, source, SYMBOLS, True, 15, 24, 100_000)
        self.depth = DepthFeed(self.db, source, SYMBOLS, True, 15, 24, 10_000)
        self.reference = RedundantReferenceFeed(
            self.db, self.micro, KrakenPublicPriceSource(), SYMBOLS, True, 15, 100,
            OkxPublicPriceSource(),
        )
        self.aud = AudReference(
            self.db, KrakenPublicAudSource(), True, quote_enabled=True, venues_enabled=True,
            stream_enabled=True, book_enabled=True,
        )
        self._first: int | None = None
        self._last = -1
        self._sequence = 0

    def tick(
        self, t: int, *, ask: int = 100, backup_quote: bool = False,
        include_aud: bool = True, depth_available: bool = True,
    ) -> None:
        if t <= self._last:
            raise ValueError("provider ticks must be strictly increasing")
        if self._first is None:
            self._first = t
        self._last = t
        self._sequence += 1
        n = self._sequence
        self.candles.state = self.micro.state = "streaming"
        start = t - t % MINUTE_MS
        bids = tuple((str(Decimal(ask) - Decimal("0.01") - i), "1") for i in range(TOP_LEVELS))
        asks = tuple(
            (str(ask + i), self.best_ask_qty if i == 0 else "1") for i in range(TOP_LEVELS)
        )
        for worker in self.depth.workers:
            symbol = worker.symbol
            worker.state = "streaming"
            worker.book = LocalBook(DepthSnapshot(symbol, n - 1, bids, asks))
            worker.book.apply(DepthDelta(symbol, n, n, t, t, (), ()))
            book = worker.book.observation(t, worker.stale_ms)
            assert book is not None
            if depth_available:
                save_depth(self.db, book, t)
            else:
                worker.book = None
            price = str(ask)
            candle = Candle(
                symbol, start, start + MINUTE_MS - 1, price, price, price, price,
                "1", "100", 1, False,
            )
            self.candles.prices[symbol] = (candle, t, t)
            trade = AggregateTrade(symbol, n, t, price, "1", False, n, n, t, t, "websocket")
            quote = BookQuote(symbol, n, bids[0][0], "1", price, self.best_ask_qty, t)
            self.micro.latest_trades[symbol] = trade
            self.micro.quotes[symbol] = quote
            save_micro(self.db, [trade], [quote])

        if include_aud:
            self._conversion(t, n, backup_quote)
        asyncio.run(self.reference.step(t))

    def _conversion(self, t: int, n: int, backup_quote: bool) -> None:
        rate = AudRate(n, t, t, "1.4995")
        save_rate(self.db, rate)
        self.aud.rate = self.aud.highest = rate
        self.aud.state = "observing"
        fx = AudQuote(t, t, "1.499", "1.500", "100", self.fx_ask_qty)
        if backup_quote:
            self.aud.quotes.state = "reconnecting"
            self.aud.book.state = "observing"
            self.aud.book.quote = save_quote(self.db, fx, "independent_reserve")
        else:
            self.aud.quotes.state = "observing"
            self.aud.quotes.quote = save_quote(self.db, fx)

    def segments(self) -> list[bytes]:
        if self._first is None:
            raise ValueError("no recorded ticks")
        return [capture(self.db, symbol, self._first, self._last + 1) for symbol in SYMBOLS]

    def close(self) -> None:
        self.db.dispose()
