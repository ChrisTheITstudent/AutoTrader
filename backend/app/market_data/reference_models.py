"""Venue-specific last-trade observations and conservative reference-price selection."""

from dataclasses import asdict, dataclass
from decimal import Decimal, localcontext
from typing import Any, Final, Literal

from app.market_data.micro_models import identifier
from app.market_data.models import FeedError, decimal_text, integer

PRIMARY: Final = "binance_spot"
SECONDARY: Final = "kraken_spot"
TERTIARY: Final = "okx_spot"
BACKUP_SOURCES = (SECONDARY, TERTIARY)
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
    source: Literal["binance_spot", "kraken_spot", "okx_spot"]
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
        elif self.source == TERTIARY:
            if self.venue_symbol != f"{mapping[0]}-USDT" or self.kind != "aggregate_trade":
                raise FeedError("invalid_secondary_provenance")
        else:
            raise FeedError("invalid_reference_source")
        identifier(self.trade_id)
        integer(self.trade_ms)
        integer(self.received_ms)
        decimal_text(self.price, positive=True)

    def same_trade(self, other: "PriceObservation") -> bool:
        # Validation fixes instrument metadata and event kind per venue and pair.
        return (
            self.source == other.source and self.symbol == other.symbol
            and self.trade_id == other.trade_id and self.trade_ms == other.trade_ms
            and Decimal(self.price) == Decimal(other.price)
        )

    def regresses(self, previous: "PriceObservation") -> bool:
        return (
            self.trade_id < previous.trade_id or self.trade_ms < previous.trade_ms
            or (self.trade_id == previous.trade_id and not self.same_trade(previous))
        )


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
    """Each backup must earn its own primary agreement; no execution authorisation."""

    def __init__(self, symbol: str, primary_stale_ms: int, max_deviation_bps: int) -> None:
        self.symbol = symbol
        self.primary_stale_ms = primary_stale_ms
        self.max_deviation_bps = Decimal(max_deviation_bps)
        self.agreements: dict[str, tuple[int, str]] = {}
        self.needs_recovery = False
        self.ever_primary = False
        self.recovery_since: int | None = None
        self.active_backup: str | None = None

    @property
    def last_agreement_ms(self) -> int | None:
        return max((item[0] for item in self.agreements.values()), default=None)

    def eligible(self, current: int, observation: PriceObservation | None) -> bool:
        return self.qualification(current, observation) == "qualified"

    def qualification(self, current: int, observation: PriceObservation | None) -> str:
        if observation is None or observation.symbol != self.symbol:
            return "no_observation"
        if not fresh(observation, current, self.primary_stale_ms):
            if current - observation.trade_ms > SECONDARY_STALE_MS:
                return "trade_stale"
            if current - observation.received_ms > SECONDARY_RECEIPT_MS:
                return "receipt_stale"
            return "clock_skew"
        anchor = self.agreements.get(observation.source)
        if anchor is None:
            return "awaiting_agreement"
        if not 0 <= current - anchor[0] <= AGREEMENT_TTL_MS:
            return "agreement_expired"
        if observation.trade_ms < anchor[0]:
            return "older_than_agreement"
        if deviation_bps(anchor[1], observation.price) > self.max_deviation_bps:
            return "deviation_limit"
        return "qualified"

    def observations(
        self, current: int, *items: PriceObservation | None
    ) -> list[PriceObservation]:
        return [
            item for item in items
            if item is not None and item.symbol == self.symbol
            and fresh(item, current, self.primary_stale_ms)
        ]

    def compare(self, observations: list[PriceObservation]) -> tuple[bool, str | None]:
        differences = [
            deviation_bps(a.price, b.price)
            for index, a in enumerate(observations)
            for b in observations[index + 1:]
            if a.source != b.source and abs(a.trade_ms - b.trade_ms) <= MAX_COMPARISON_SKEW_MS
        ]
        if not differences:
            return False, None
        diff = max(differences)
        with localcontext() as ctx:
            ctx.prec = 90
            shown = format(diff.quantize(Decimal("0.01")), "f")
        return diff > self.max_deviation_bps, shown

    def evaluate(
        self,
        current: int,
        primary: PriceObservation | None,
        secondary: PriceObservation | None,
        tertiary: PriceObservation | None = None,
    ) -> ReferenceDecision:
        if self.symbol not in PAIRS:
            return ReferenceDecision("unsupported", "no_verified_equivalent_pair", None, None, None)
        if primary and primary.source != PRIMARY:
            primary = None
        if secondary and secondary.source != SECONDARY:
            secondary = None
        if tertiary and tertiary.source != TERTIARY:
            tertiary = None
        observed = self.observations(current, primary, secondary, tertiary)
        primary = next((item for item in observed if item.source == PRIMARY), None)
        backups = [item for item in observed if item.source in BACKUP_SOURCES]
        disagreement, divergence = self.compare(observed)
        if disagreement:
            self.agreements.clear()
            self.needs_recovery = True
            self.recovery_since = None
            self.active_backup = None
            return ReferenceDecision(
                "disagreement", "cross_venue_deviation_limit", None, divergence, None
            )

        comparable = []
        if primary is not None:
            for backup in backups:
                if abs(primary.trade_ms - backup.trade_ms) <= MAX_COMPARISON_SKEW_MS:
                    comparable.append(backup)
                    agreement = min(current, primary.trade_ms, backup.trade_ms)
                    previous = self.agreements.get(backup.source)
                    if previous is None or agreement > previous[0]:
                        self.agreements[backup.source] = (agreement, primary.price)

        def result(state: str, reason: str, selected: PriceObservation | None) -> ReferenceDecision:
            return ReferenceDecision(state, reason, selected, divergence, self.last_agreement_ms)

        qualified = [item for item in backups if self.eligible(current, item)]
        # Keep the active backup if still qualified; otherwise choose freshest actual trade.
        candidate = next((item for item in qualified if item.source == self.active_backup), None)
        if candidate is None:
            candidate = max(qualified, key=lambda item: item.trade_ms, default=None)

        if primary is not None:
            if self.needs_recovery:
                if self.recovery_since is None:
                    self.recovery_since = current
                if current - self.recovery_since < RECOVERY_MS:
                    if candidate in comparable and candidate is not None:
                        self.active_backup = candidate.source
                        return result("fallback", "primary_recovery_hysteresis", candidate)
                    return result("recovering", "primary_recovery_hysteresis", None)
                self.needs_recovery = False
                self.recovery_since = None
            self.ever_primary = True
            self.active_backup = None
            return result("primary", "venues_agree" if comparable else "primary_only", primary)

        self.needs_recovery = self.needs_recovery or self.ever_primary
        self.recovery_since = None
        if candidate is not None:
            self.active_backup = candidate.source
            return result("fallback", "primary_unavailable_recent_agreement", candidate)
        self.active_backup = None
        if not backups:
            return result("unavailable", "no_fresh_price", None)
        return result("unavailable", "secondary_not_qualified", None)
