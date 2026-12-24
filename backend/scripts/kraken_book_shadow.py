"""Isolated USDT/AUD observations from Kraken WebSocket v2 book depth 10."""

from decimal import Decimal
from typing import Any
from zlib import crc32

from app.market_data.aud_quote import MAX_AGE, PAIR, AudQuote, WideQuote
from app.market_data.aud_venues import stamp
from app.market_data.models import FeedError, integer, numeric_text

Levels = dict[Decimal, Decimal]


def _number(value: Any, *, deletion: bool = False) -> Decimal:
    if type(value) not in (Decimal, int):
        raise FeedError("book_number")
    if deletion and Decimal(value).is_zero() and not Decimal(value).is_signed():
        return Decimal(0)
    return Decimal(numeric_text(value))


def _side(old: Levels, rows: Any, *, bids: bool) -> Levels:
    if not isinstance(rows, list) or (not old and len(rows) > 10):
        raise FeedError("book_levels")
    levels = old.copy()
    for row in rows:
        price = _number(row["price"])
        qty = _number(row["qty"], deletion=bool(old))
        if not old and price in levels:
            raise FeedError("book_duplicate_level")
        # Replace the key too, preserving the last message's decimal scale.
        levels.pop(price, None)
        if qty:
            levels[price] = qty
    if not levels:
        raise FeedError("book_empty_side")
    return dict(sorted(levels.items(), reverse=bids)[:10])


def _checksum(asks: Levels, bids: Levels) -> int:
    # https://docs.kraken.com/exchange/guides/websockets/book-checksum-v2
    digits = "".join(
        format(value, "f").replace(".", "").lstrip("0")
        for side in (asks, bids)
        for level in side.items()
        for value in level
    )
    return crc32(digits.encode("ascii"))


class Book:
    """One ordered subscription. Only process data frames decoded with parse_float=Decimal."""

    def __init__(self) -> None:
        self._reset()

    def _reset(self) -> None:
        self._bids: Levels = {}
        self._asks: Levels = {}
        self._received = -1
        self._event = -1
        self.quote: AudQuote | None = None
        self.wide = False

    def apply(self, msg: dict[str, Any], received_ms: int) -> AudQuote | None:
        """Invalidate the whole book on error. Callers must recheck quote.fresh at poll time."""
        try:
            self._advance(msg, integer(received_ms))
        except (FeedError, KeyError, ValueError, TypeError, ArithmeticError, OSError) as exc:
            self._reset()
            if isinstance(exc, FeedError):
                raise
            raise FeedError("invalid_book") from exc
        return self.quote

    def _advance(self, msg: dict[str, Any], received: int) -> None:
        snapshot = not self._bids
        if not isinstance(msg["data"], list):
            raise FeedError("book_data")
        (row,) = msg["data"]
        if (
            msg["channel"] != "book"
            or msg["type"] != ("snapshot" if snapshot else "update")
            or row["symbol"] != PAIR
            or not (row.get("asks") or row.get("bids"))
        ):
            raise FeedError("unexpected_book")
        # Some opening snapshots have no timestamp. Seed depth without a quote.
        event = -1 if snapshot and "timestamp" not in row else integer(stamp(row["timestamp"]))
        if received < self._received or event < self._event or event > received + 5000:
            raise FeedError("book_time")
        asks = _side(self._asks, row.get("asks", []), bids=False)
        bids = _side(self._bids, row.get("bids", []), bids=True)
        if integer(row["checksum"]) != _checksum(asks, bids):
            raise FeedError("book_checksum")
        (bid, bq), (ask, aq) = next(iter(bids.items())), next(iter(asks.items()))
        if bid >= ask:
            raise FeedError("book_crossed")
        changed = snapshot or (
            (bid, bq) != next(iter(self._bids.items()))
            or (ask, aq) != next(iter(self._asks.items()))
        )
        self._asks, self._bids = asks, bids
        self._event, self._received = event, received
        if not changed:
            if self.quote and not self.quote.fresh(received):
                self.quote = None
            return
        self.quote, self.wide = None, False
        if event == -1 or received - event > MAX_AGE:
            return
        try:
            self.quote = AudQuote(
                event, received, *(format(value, "f") for value in (bid, ask, bq, aq))
            )
        except WideQuote:
            self.wide = True
