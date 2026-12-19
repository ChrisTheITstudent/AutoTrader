"""Venue-specific last-trade observations and conservative reference-price selection."""

from dataclasses import asdict, dataclass
from decimal import Decimal, localcontext
from typing import Any, Final, Literal

from app.market_data.micro_models import identifier
from app.market_data.models import FeedError, decimal_text, integer

PRIMARY: Final = "binance_spot"
SECONDARY: Final = "kraken_spot"
# Explicit equivalence mapping, not suffix-based guessing; Kraken's native aliases are retained.
PAIRS = {
    "BTCUSDT": ("BTC", "XBTUSDT", "XBT/USDT", "XXBT"),
    "ETHUSDT": ("ETH", "ETHUSDT", "ETH/USDT", "XETH"),
}
SECONDARY_STALE_MS = 30_000
SECONDARY_RECEIPT_MS = 15_000
MAX_COMPARISON_SKEW_MS = 15_000
AGREEMENT_TTL_MS = 120_000
RECOVERY_MS = 5_000


@dataclass(frozen=True, slots=True)
class PriceObservation:
    source: Literal["binance_spot", "kraken_spot"]
    symbol: str
    venue_symbol: str
    base_asset: str
    quote_asset: str
    kind: Literal["aggregate_trade", "trade"]
    trade_id: int
    trade_ms: int
    received_ms: int
    price: str

    def __post_init__(self) -> None:
        mapping = PAIRS.get(self.symbol)
        if mapping is None or self.base_asset != mapping[0] or self.quote_asset != "USDT":
            raise FeedError("unsupported_reference_instrument")
        if self.source == PRIMARY:
            if self.venue_symbol != self.symbol or self.kind != "aggregate_trade":
                raise FeedError("invalid_primary_provenance")
        elif self.source == SECONDARY:
            if self.venue_symbol != mapping[1] or self.kind != "trade":
                raise FeedError("invalid_secondary_provenance")
        else:
            raise FeedError("invalid_reference_source")
        identifier(self.trade_id)
        integer(self.trade_ms)
        integer(self.received_ms)
        decimal_text(self.price, positive=True)


def fresh(observation: PriceObservation | None, current: int, primary_stale_ms: int) -> bool:
    if observation is None:
        return False
    trade_limit = primary_stale_ms if observation.source == PRIMARY else SECONDARY_STALE_MS
    receipt_limit = primary_stale_ms if observation.source == PRIMARY else SECONDARY_RECEIPT_MS
    return (
        -5000 <= current - observation.trade_ms <= trade_limit
        and 0 <= current - observation.received_ms <= receipt_limit
    )


def deviation_bps(primary: str, secondary: str) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = 90
        return abs(Decimal(secondary) - Decimal(primary)) / Decimal(primary) * 10_000


@dataclass(frozen=True, slots=True)
class ReferenceDecision:
    state: str
    reason: str
    selected: PriceObservation | None
    divergence_bps: str | None
    last_agreement_ms: int | None

    def public(self) -> dict[str, Any]:
        return asdict(self)


class ReferencePolicy:
    """A reference-price-only circuit breaker; never authorises execution."""

    def __init__(self, symbol: str, primary_stale_ms: int, max_deviation_bps: int) -> None:
        self.symbol = symbol
        self.primary_stale_ms = primary_stale_ms
        self.max_deviation_bps = Decimal(max_deviation_bps)
        self.last_agreement_ms: int | None = None
        self.anchor_price: str | None = None
        self.needs_recovery = False
        self.ever_primary = False
        self.recovery_since: int | None = None

    def evaluate(
        self,
        current: int,
        primary: PriceObservation | None,
        secondary: PriceObservation | None,
    ) -> ReferenceDecision:
        if self.symbol not in PAIRS:
            return ReferenceDecision("unsupported", "no_verified_equivalent_pair", None, None, None)
        if primary and (primary.source != PRIMARY or primary.symbol != self.symbol):
            primary = None
        if secondary and (secondary.source != SECONDARY or secondary.symbol != self.symbol):
            secondary = None
        p_ok = fresh(primary, current, self.primary_stale_ms)
        s_ok = fresh(secondary, current, self.primary_stale_ms)
        divergence = None
        comparable = False
        if p_ok and s_ok and primary is not None and secondary is not None:
            comparable = abs(primary.trade_ms - secondary.trade_ms) <= MAX_COMPARISON_SKEW_MS
            if comparable:
                diff = deviation_bps(primary.price, secondary.price)
                with localcontext() as ctx:
                    ctx.prec = 90
                    divergence = format(diff.quantize(Decimal("0.01")), "f")
                if diff > self.max_deviation_bps:
                    self.last_agreement_ms = None
                    self.anchor_price = None
                    self.needs_recovery = True
                    self.recovery_since = None
                    return ReferenceDecision(
                        "disagreement", "cross_venue_deviation_limit", None, divergence, None
                    )
                agreement = min(current, primary.trade_ms, secondary.trade_ms)
                if self.last_agreement_ms is None or agreement > self.last_agreement_ms:
                    self.last_agreement_ms = agreement
                    self.anchor_price = primary.price

        def result(state: str, reason: str, selected: PriceObservation | None) -> ReferenceDecision:
            return ReferenceDecision(state, reason, selected, divergence, self.last_agreement_ms)

        qualified = bool(
            s_ok
            and secondary
            and self.last_agreement_ms is not None
            and 0 <= current - self.last_agreement_ms <= AGREEMENT_TTL_MS
            and secondary.trade_ms >= self.last_agreement_ms
            and self.anchor_price
            and deviation_bps(self.anchor_price, secondary.price) <= self.max_deviation_bps
        )

        if p_ok and primary is not None:
            if self.needs_recovery:
                if self.recovery_since is None:
                    self.recovery_since = current
                if current - self.recovery_since < RECOVERY_MS:
                    if qualified and comparable:
                        return result("fallback", "primary_recovery_hysteresis", secondary)
                    return result("recovering", "primary_recovery_hysteresis", None)
                self.needs_recovery = False
                self.recovery_since = None
            self.ever_primary = True
            return result("primary", "venues_agree" if comparable else "primary_only", primary)

        self.needs_recovery = self.needs_recovery or self.ever_primary
        self.recovery_since = None
        if qualified:
            return result("fallback", "primary_unavailable_recent_agreement", secondary)
        if not s_ok:
            return result("unavailable", "no_fresh_price", None)
        return result("unavailable", "secondary_not_qualified", None)
