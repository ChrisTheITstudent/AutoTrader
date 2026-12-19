"""Normalised public aggregate trades and top-of-book observations."""
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from app.market_data.models import SYMBOL_PATTERN, FeedError, decimal_text, integer


def identifier(value: Any) -> int:
    if type(value) is not int or not 0 <= value <= 2**63 - 1:
        raise FeedError("invalid_identifier")
    return value


@dataclass(frozen=True, slots=True)
class AggregateTrade:
    symbol: str
    trade_id: int
    trade_ms: int
    price: str
    quantity: str
    buyer_maker: bool
    first_id: int
    last_id: int
    received_ms: int
    event_ms: int | None
    origin: str


@dataclass(frozen=True, slots=True)
class BookQuote:
    symbol: str
    update_id: int
    bid: str
    bid_quantity: str
    ask: str
    ask_quantity: str
    received_ms: int


def parse_trade(
    symbol: str, row: Any, received_ms: int, *, websocket: bool,
) -> AggregateTrade:
    try:
        if not SYMBOL_PATTERN.fullmatch(symbol) or type(row["m"]) is not bool:
            raise FeedError("invalid_trade")
        first, last = identifier(row["f"]), identifier(row["l"])
        traded = integer(row["T"])
        event = integer(row["E"]) if websocket else None
        if first > last or traded > received_ms + 5000:
            raise FeedError("invalid_trade_sequence")
        if event is not None and not traded <= event <= received_ms + 5000:
            raise FeedError("invalid_trade_event_time")
        return AggregateTrade(
            symbol, identifier(row["a"]), traded, decimal_text(row["p"], positive=True),
            decimal_text(row["q"], positive=True), row["m"], first, last,
            received_ms, event, "websocket" if websocket else "rest",
        )
    except (KeyError, TypeError, AttributeError) as exc:
        raise FeedError("invalid_trade_payload") from exc


def parse_micro(message: Any, symbols: tuple[str, ...], received_ms: int) -> (
    AggregateTrade | BookQuote
):
    try:
        row = message["data"]
        symbol = row["s"]
        if symbol not in symbols:
            raise FeedError("unexpected_symbol")
        stream = message["stream"]
        if stream == f"{symbol.lower()}@aggTrade" and row["e"] == "aggTrade":
            return parse_trade(symbol, row, received_ms, websocket=True)
        if stream != f"{symbol.lower()}@bookTicker":
            raise FeedError("unexpected_micro_stream")
        bid, ask = decimal_text(row["b"], positive=True), decimal_text(row["a"], positive=True)
        if Decimal(bid) > Decimal(ask):
            raise FeedError("crossed_book")
        return BookQuote(
            symbol, identifier(row["u"]), bid, decimal_text(row["B"]),
            ask, decimal_text(row["A"]), received_ms,
        )
    except (KeyError, TypeError, AttributeError) as exc:
        raise FeedError("invalid_micro_payload") from exc
