"""Closed set of invented instruments and session windows. No provider mappings."""

from dataclasses import dataclass
from decimal import Decimal

FX_TICK = Decimal("0.0001")


@dataclass(frozen=True, slots=True)
class Instrument:
    id: str
    market: str
    label: str
    symbol: str
    venue: str
    quote: str
    tick: Decimal
    lot: Decimal
    step: Decimal
    minimum: Decimal


@dataclass(frozen=True, slots=True)
class Book:
    key: str
    source: str
    seq: int
    event_ms: int
    received_ms: int
    bid: Decimal
    ask: Decimal
    bid_qty: Decimal
    ask_qty: Decimal


# Lot = one fixed comparison quantity, not a request. Minimum is in the quote currency.
CATALOGUE = (
    Instrument(
        "coin-a",
        "crypto",
        "Crypto A",
        "COIN/USDT",
        "SIM-1",
        "USDT",
        Decimal("0.01"),
        Decimal("0.04"),
        Decimal("0.01"),
        Decimal("5"),
    ),
    Instrument(
        "coin-b",
        "crypto",
        "Crypto B",
        "COIN/AUD",
        "SIM-2",
        "AUD",
        Decimal("0.01"),
        Decimal("0.05"),
        Decimal("0.01"),
        Decimal("5"),
    ),
    Instrument(
        "us-share",
        "us_equities",
        "US share",
        "ARC",
        "SIM-US",
        "USD",
        Decimal("0.01"),
        Decimal("0.1"),
        Decimal("0.01"),
        Decimal("1"),
    ),
    Instrument(
        "au-share",
        "asx",
        "ASX share",
        "ARC",
        "SIM-AU",
        "AUD",
        Decimal("0.01"),
        Decimal("1"),
        Decimal("1"),
        Decimal("1"),
    ),
    Instrument(
        "fund",
        "etf",
        "ETF",
        "FUND",
        "SIM-AU",
        "AUD",
        Decimal("0.01"),
        Decimal("1"),
        Decimal("1"),
        Decimal("5"),
    ),
    Instrument(
        "currency",
        "forex",
        "Foreign exchange",
        "EUR/USD",
        "SIM-FX",
        "USD",
        Decimal("0.0001"),
        Decimal("5"),
        Decimal("1"),
        Decimal("1"),
    ),
    Instrument(
        "metal",
        "commodities",
        "Commodity",
        "METAL/USD",
        "SIM-M",
        "USD",
        Decimal("0.01"),
        Decimal("1"),
        Decimal("1"),
        Decimal("1"),
    ),
)
