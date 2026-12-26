"""Reviewed definitions and time-stamped offline lifecycle changes. No plugin loader."""

import hashlib
import json
from dataclasses import asdict, dataclass
from enum import StrEnum
from typing import Final


class Family(StrEnum):
    PRICE = "price"
    TECHNICALS = "technicals"
    BOOK = "order_book"
    VOLUME = "volume"
    FLOW = "trade_flow"
    LIQUIDITY = "liquidity"
    EXECUTION = "execution"
    REGIMES = "market_regimes"
    SEASONALITY = "seasonality"
    CORRELATIONS = "correlations"
    MACRO = "macroeconomics"
    NEWS = "news"
    SENTIMENT = "sentiment"
    EVENTS = "asset_events"
    CHAIN = "on_chain"
    PORTFOLIO = "portfolio"
    QUALITY = "data_quality"


@dataclass(frozen=True, slots=True)
class Definition:
    key: str
    family: Family
    stream: str
    count: int
    unit: str
    version: int = 1


# The identity covers formula, units, window, source and timing rules. Never
# silently repoint a released version to a different calculation.
_V1_CATALOGUE: Final = (
    Definition("mid_price", Family.PRICE, "depth", 1, "USDT"),
    Definition("spread_bps", Family.LIQUIDITY, "depth", 1, "bps"),
    Definition("book_imbalance", Family.BOOK, "depth", 1, "ratio"),
    Definition("bid_depth_5", Family.LIQUIDITY, "depth", 1, "base_asset"),
    Definition("book_delay_ms", Family.QUALITY, "depth", 1, "ms"),
    Definition("last_price", Family.PRICE, "trade", 1, "USDT"),
    Definition("return_bps", Family.TECHNICALS, "trade", 2, "bps"),
    Definition("volume_3", Family.VOLUME, "trade", 3, "base_asset"),
    Definition("flow_3", Family.FLOW, "trade", 3, "ratio"),
)
CATALOGUE: Final = (
    *_V1_CATALOGUE,
    Definition("ask_depth_5", Family.LIQUIDITY, "depth", 1, "base_asset"),
    Definition("depth_imbalance_5", Family.BOOK, "depth", 1, "ratio"),
    Definition("trade_delay_ms", Family.QUALITY, "trade", 1, "ms"),
    Definition("vwap_3", Family.PRICE, "trade", 3, "USDT"),
    Definition("range_bps_3", Family.TECHNICALS, "trade", 3, "bps"),
)
_FORMATS: Final = {f"autotrader.influences.registry.v{n}": n for n in (1, 2)}
MAX_AGE_MS: Final = 15_000
SYMBOLS: Final = ("BTCUSDT", "ETHUSDT")
MAX_TIME: Final = 4_102_444_800_000


def definition(key: str, version: int) -> Definition:
    if type(key) is str and type(version) is int:
        for item in CATALOGUE:
            if item.key == key and item.version == version:
                return item
    raise ValueError("unknown influence version")


def encode(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")


@dataclass(frozen=True, slots=True)
class Change:
    key: str
    version: int
    at_ms: int
    stage: str
    reason: str


@dataclass(frozen=True, slots=True)
class Registry:
    """An immutable history. Changes take effect at the specified experiment time."""

    history: tuple[Change, ...] = ()
    format_version: int = 2

    @property
    def catalogue(self) -> tuple[Definition, ...]:
        return _V1_CATALOGUE if self.format_version == 1 else CATALOGUE

    def __post_init__(self) -> None:
        if type(self.format_version) is not int or self.format_version not in (1, 2):
            raise ValueError("unknown influence registry format")
        if type(self.history) is not tuple or len(self.history) > 3 * len(self.catalogue):
            raise ValueError("invalid influence history")
        last: dict[Definition, Change] = {}
        previous = -1
        for change in self.history:
            if type(change) is not Change:
                raise ValueError("invalid influence change")
            spec = definition(change.key, change.version)
            if spec not in self.catalogue:
                raise ValueError("influence unavailable in this format")
            prior = last.get(spec)
            if (
                type(change.at_ms) is not int or not 0 <= change.at_ms <= MAX_TIME
                or change.at_ms < previous or (prior and change.at_ms == prior.at_ms)
            ):
                raise ValueError("invalid lifecycle time")
            if type(change.stage) is not str or type(change.reason) is not str:
                raise ValueError("invalid lifecycle fields")
            if prior is None:
                valid = change.stage == "discovered" and change.reason == "reviewed_formula"
            elif change.stage == "observing":
                valid = prior.stage == "discovered" and change.reason == "synthetic_trial"
            else:
                valid = (
                    prior.stage != "retired" and change.stage == "retired"
                    and change.reason in ("trial_ended", "quality_issue", "superseded")
                )
            if not valid:
                raise ValueError("unsupported influence transition")
            previous = change.at_ms
            last[spec] = change

    def append(self, change: Change) -> "Registry":
        return Registry((*self.history, change), self.format_version)

    def at(self, at_ms: int) -> dict[Definition, Change]:
        if type(at_ms) is not int or not 0 <= at_ms <= MAX_TIME:
            raise ValueError("invalid experiment time")
        return {
            definition(c.key, c.version): c for c in self.history if c.at_ms <= at_ms
        }

    def export(self) -> bytes:
        return encode({
            "format": f"autotrader.influences.registry.v{self.format_version}",
            "source": "synthetic",
            "symbols": SYMBOLS, "families": tuple(Family), "max_age_ms": MAX_AGE_MS,
            "cutoff": "strictly_before", "catalogue": [asdict(d) for d in self.catalogue],
            "history": [asdict(c) for c in self.history],
        })

    @classmethod
    def restore(cls, raw: bytes, expected_sha256: str) -> "Registry":
        """Check both the retained bytes and the currently installed definitions."""
        check_digest(raw, expected_sha256, 64 * 1024)
        try:
            data = json.loads(raw)
            version = _FORMATS[data["format"]]
            registry = cls(tuple(Change(**row) for row in data["history"]), version)
            if registry.export() != raw:
                raise ValueError
            return registry
        except (ValueError, TypeError, KeyError, RecursionError) as exc:
            raise ValueError("invalid influence registry") from exc


def check_digest(raw: bytes, expected: str, limit: int) -> None:
    if (
        type(raw) is not bytes or not 0 < len(raw) <= limit or type(expected) is not str
        or hashlib.sha256(raw).hexdigest() != expected
    ):
        raise ValueError("influence evidence mismatch")


def _baseline(version: int) -> Registry:
    # Simulation milliseconds 0 and 1 initialise a fixed, observational baseline.
    catalogue = Registry(format_version=version).catalogue
    return Registry(tuple(
        Change(item.key, item.version, at_ms, stage, reason)
        for at_ms, stage, reason in (
            (0, "discovered", "reviewed_formula"), (1, "observing", "synthetic_trial")
        )
        for item in catalogue
    ), version)


V1: Final = _baseline(1)
DEFAULT: Final = _baseline(2)
