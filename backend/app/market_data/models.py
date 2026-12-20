import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

SOURCE = "binance_spot"
INTERVAL = "1m"
MINUTE_MS = 60_000
SYMBOL_PATTERN = re.compile(r"[A-Z0-9]{5,20}")
DECIMAL_PATTERN = re.compile(r"[0-9]{1,24}(\.[0-9]{1,18})?")


class FeedError(Exception):
    """Sanitised market-data failure; never logs response bodies."""

    def __init__(self, reason: str, retry_after: float = 0) -> None:
        self.reason = reason
        self.retry_after = retry_after
        super().__init__(reason)


def integer(value: Any) -> int:
    if type(value) is not int or value < 0 or value > 4_102_444_800_000:
        raise FeedError("invalid_integer")
    return value


def numeric_text(value: Any) -> str:
    """Render JSON decimals exactly, bounding size before expanding an exponent."""
    if isinstance(value, Decimal):
        if not value.is_finite() or not -18 <= value.adjusted() <= 23:
            raise FeedError("invalid_decimal")
        if len(value.as_tuple().digits) > 42:
            raise FeedError("invalid_decimal")
        return decimal_text(format(value,"f"), positive=True)
    return decimal_text(str(value), positive=True)


def decimal_text(value: Any, *, positive: bool = False) -> str:
    if not isinstance(value, str) or not DECIMAL_PATTERN.fullmatch(value):
        raise FeedError("invalid_decimal")
    if positive and Decimal(value) <= 0:
        raise FeedError("nonpositive_price")
    return value


@dataclass(frozen=True, slots=True)
class Candle:
    symbol: str
    open_ms: int
    close_ms: int
    open: str
    high: str
    low: str
    close: str
    volume: str
    quote_volume: str
    trades: int
    closed: bool

    def __post_init__(self) -> None:
        if not SYMBOL_PATTERN.fullmatch(self.symbol):
            raise FeedError("invalid_symbol")
        if self.open_ms % MINUTE_MS or self.close_ms != self.open_ms + MINUTE_MS - 1:
            raise FeedError("invalid_candle_interval")
        for price in (self.open, self.high, self.low, self.close):
            decimal_text(price, positive=True)
        decimal_text(self.volume)
        decimal_text(self.quote_volume)
        integer(self.trades)
        low, high = Decimal(self.low), Decimal(self.high)
        if low > min(Decimal(self.open), Decimal(self.close)) or high < max(
            Decimal(self.open), Decimal(self.close)
        ):
            raise FeedError("invalid_ohlc")


def rest_candle(symbol: str, row: Any, now_ms: int) -> Candle:
    if not isinstance(row, list) or len(row) < 9:
        raise FeedError("invalid_rest_candle")
    close_ms = integer(row[6])
    candle = Candle(
        symbol, integer(row[0]), close_ms, row[1], row[2], row[3], row[4],
        row[5], row[7], integer(row[8]), close_ms < now_ms,
    )
    if candle.open_ms > now_ms + 5_000:
        raise FeedError("future_candle")
    return candle


def stream_candle(message: Any, symbols: tuple[str, ...]) -> tuple[Candle, int]:
    try:
        data = message["data"]
        k = data["k"]
        symbol = data["s"]
        if (
            data["e"] != "kline" or symbol not in symbols or k["s"] != symbol
            or k["i"] != INTERVAL or message["stream"] != f"{symbol.lower()}@kline_1m"
            or type(k["x"]) is not bool
        ):
            raise FeedError("unexpected_stream_event")
        event_ms = integer(data["E"])
        candle = Candle(
            symbol, integer(k["t"]), integer(k["T"]), k["o"], k["h"], k["l"],
            k["c"], k["v"], k["q"], integer(k["n"]), k["x"],
        )
        if event_ms < candle.open_ms or (candle.closed and event_ms < candle.close_ms):
            raise FeedError("invalid_event_time")
        return candle, event_ms
    except (KeyError, TypeError, AttributeError) as exc:
        raise FeedError("invalid_stream_payload") from exc
