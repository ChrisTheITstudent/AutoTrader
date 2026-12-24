"""Sequence-validated, bounded reconstruction of the known order-book region."""
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from app.market_data.micro_models import identifier
from app.market_data.models import SYMBOL_PATTERN, FeedError, decimal_text, integer

SNAPSHOT_LIMIT = 1000
TOP_LEVELS = 20
MAX_LEVELS = 2000
Level = tuple[str, str]


@dataclass(frozen=True, slots=True)
class DepthSnapshot:
    symbol: str
    last_id: int
    bids: tuple[Level, ...]
    asks: tuple[Level, ...]


@dataclass(frozen=True, slots=True)
class DepthDelta:
    symbol: str
    first_id: int
    last_id: int
    event_ms: int
    received_ms: int
    bids: tuple[Level, ...]
    asks: tuple[Level, ...]


def levels(raw: Any, limit: int, *, positive: bool) -> tuple[Level, ...]:
    if not isinstance(raw, list) or len(raw) > limit:
        raise FeedError("invalid_depth_levels")
    result: list[Level] = []
    seen: set[Decimal] = set()
    for row in raw:
        if not isinstance(row, list) or len(row) != 2:
            raise FeedError("invalid_depth_level")
        p, q = decimal_text(row[0], positive=True), decimal_text(row[1], positive=positive)
        price = Decimal(p)
        if price in seen:
            raise FeedError("duplicate_depth_price")
        seen.add(price)
        result.append((p, q))
    return tuple(result)


def parse_snapshot(symbol: str, raw: Any) -> DepthSnapshot:
    try:
        if not SYMBOL_PATTERN.fullmatch(symbol):
            raise FeedError("invalid_symbol")
        return DepthSnapshot(
            symbol, identifier(raw["lastUpdateId"]),
            levels(raw["bids"], SNAPSHOT_LIMIT, positive=True),
            levels(raw["asks"], SNAPSHOT_LIMIT, positive=True),
        )
    except (KeyError, TypeError, AttributeError) as exc:
        raise FeedError("invalid_depth_snapshot") from exc


def parse_delta(symbol: str, message: Any, received_ms: int) -> DepthDelta:
    try:
        row = message["data"]
        if (
            row["s"] != symbol or row["e"] != "depthUpdate"
            or message["stream"] != f"{symbol.lower()}@depth@100ms"
        ):
            raise FeedError("unexpected_depth_stream")
        first, last = identifier(row["U"]), identifier(row["u"])
        event = integer(row["E"])
        if first > last or event > received_ms + 5000:
            raise FeedError("invalid_depth_sequence")
        return DepthDelta(
            symbol, first, last, event, received_ms,
            levels(row["b"], MAX_LEVELS, positive=False),
            levels(row["a"], MAX_LEVELS, positive=False),
        )
    except (KeyError, TypeError, AttributeError) as exc:
        raise FeedError("invalid_depth_delta") from exc


class LocalBook:
    """Only the proven initial price region is maintained; never invent deeper levels."""

    def __init__(self, snapshot: DepthSnapshot) -> None:
        self.symbol = snapshot.symbol
        self.last_id = snapshot.last_id
        self.bids = {Decimal(p): (p, q) for p, q in snapshot.bids}
        self.asks = {Decimal(p): (p, q) for p, q in snapshot.asks}
        self._validate()
        # Even if fewer than requested were returned, conservatively retain the region.
        self.bid_floor = min(self.bids)
        self.ask_ceiling = max(self.asks)
        self.event_ms: int | None = None
        self.received_ms: int | None = None
        self.valid = True

    def _validate(self) -> None:
        if len(self.bids) < TOP_LEVELS or len(self.asks) < TOP_LEVELS:
            raise FeedError("depth_known_region_depleted")
        if len(self.bids) > MAX_LEVELS or len(self.asks) > MAX_LEVELS:
            raise FeedError("depth_memory_cap")
        if max(self.bids) >= min(self.asks):
            raise FeedError("crossed_depth_book")

    def invalidate(self) -> None:
        self.valid = False

    def apply(self, update: DepthDelta) -> bool:
        if not self.valid:
            raise FeedError("depth_requires_resync")
        if update.symbol != self.symbol:
            self.invalidate()
            raise FeedError("unexpected_depth_symbol")
        if update.last_id <= self.last_id:
            return False
        if update.first_id > self.last_id + 1:
            self.invalidate()
            raise FeedError("depth_sequence_gap")
        for side, entries, bid in (
            (self.bids, update.bids, True), (self.asks, update.asks, False),
        ):
            for price, quantity in entries:
                key = Decimal(price)
                if (bid and key < self.bid_floor) or (not bid and key > self.ask_ceiling):
                    continue
                if Decimal(quantity) == 0:
                    side.pop(key, None)
                else:
                    side[key] = (price, quantity)
        try:
            self._validate()
        except FeedError:
            self.invalidate()
            raise
        self.last_id = update.last_id
        self.event_ms = update.event_ms
        self.received_ms = update.received_ms
        return True

    def fresh(self, current_ms: int, stale_ms: int) -> bool:
        return (
            self.valid and self.event_ms is not None and self.received_ms is not None
            and -5000 <= current_ms - self.event_ms <= stale_ms
            and 0 <= current_ms - self.received_ms <= stale_ms
        )

    def observation(self, current_ms: int, stale_ms: int) -> dict[str, Any] | None:
        if not self.fresh(current_ms, stale_ms):
            return None
        return {
            "symbol": self.symbol, "update_id": self.last_id,
            "event_ms": self.event_ms, "received_ms": self.received_ms,
            "bids": [list(self.bids[p]) for p in sorted(self.bids, reverse=True)[:TOP_LEVELS]],
            "asks": [list(self.asks[p]) for p in sorted(self.asks)[:TOP_LEVELS]],
            "known_bid_levels": len(self.bids), "known_ask_levels": len(self.asks),
            "snapshot_limit_per_side": SNAPSHOT_LIMIT, "display_levels_per_side": TOP_LEVELS,
        }
