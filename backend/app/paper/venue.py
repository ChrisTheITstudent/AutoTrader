"""Pinned Binance Spot limit-order filter subset, used only in offline replay."""

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal

from app.market_data.models import FeedError, decimal_text
from app.market_data.reference_models import PAIRS


def positive(value: str) -> Decimal:
    return Decimal(decimal_text(value, positive=True))


@dataclass(frozen=True)
class Rules:
    symbol: str
    min_price: Decimal
    max_price: Decimal
    tick: Decimal
    min_qty: Decimal
    max_qty: Decimal
    step: Decimal
    minimum: Decimal
    maximum: Decimal | None

    @classmethod
    def parse(cls, row: dict[str, Any]) -> "Rules":
        symbol = row["symbol"]
        if (
            symbol not in PAIRS
            or row["status"] != "TRADING"
            or row["isSpotTradingAllowed"] is not True
            or row["baseAsset"] != PAIRS[symbol][0]
            or row["quoteAsset"] != "USDT"
            or not isinstance(row["orderTypes"], list)
            or "LIMIT" not in row["orderTypes"]
        ):
            raise ValueError("unsupported Binance spot instrument")
        filters = {item["filterType"]: item for item in row["filters"]}
        if len(filters) != len(row["filters"]):
            raise ValueError("duplicate filter")
        price, lot = filters["PRICE_FILTER"], filters["LOT_SIZE"]
        minimum = max(
            positive(filters[k]["minNotional"])
            for k in ("NOTIONAL", "MIN_NOTIONAL")
            if k in filters
        )
        maximum = positive(filters["NOTIONAL"]["maxNotional"]) if "NOTIONAL" in filters else None
        result = cls(
            symbol,
            positive(price["minPrice"]),
            positive(price["maxPrice"]),
            positive(price["tickSize"]),
            positive(lot["minQty"]),
            positive(lot["maxQty"]),
            positive(lot["stepSize"]),
            minimum,
            maximum,
        )
        if (
            result.min_price > result.max_price
            or result.min_qty > result.max_qty
            or (maximum is not None and maximum < minimum)
        ):
            raise ValueError("inconsistent filter bounds")
        return result

    def check(self, qty: Decimal, price: Decimal) -> None:
        if not self.min_price <= price <= self.max_price or price % self.tick:
            raise FeedError("venue_price_filter")
        if not self.min_qty <= qty <= self.max_qty or qty % self.step:
            raise FeedError("venue_lot_size")
        if qty * price < self.minimum or (self.maximum is not None and qty * price > self.maximum):
            raise FeedError("venue_notional")


@dataclass(frozen=True)
class Limit:
    price: str
    policy: Literal["IOC", "FOK", "REST"]
    cancel_ms: int | None = None

    def __post_init__(self) -> None:
        positive(self.price)
        if self.policy not in ("IOC", "FOK", "REST") or (
            self.cancel_ms is not None and (type(self.cancel_ms) is not int or self.cancel_ms < 0)
        ):
            raise ValueError("invalid limit instructions")
