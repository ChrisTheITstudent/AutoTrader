"""Join recorded qualification decisions to the exact available archive observations."""

from dataclasses import dataclass
from decimal import Decimal

from app.market_data.micro_models import identifier
from app.market_data.models import SOURCE, FeedError, integer
from app.market_data.reference_models import BACKUP_SOURCES
from app.paper.history import TTL, History
from app.paper.venue import Rules
from app.risk.pricing import Market


@dataclass(frozen=True, slots=True)
class Reference:
    update_id: int
    selected_source: str | None
    primary_fresh: bool
    disagreement: bool
    eligible_backups: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Observation:
    """Trusted recorded results of existing checks, never inferred from a recent quote."""

    at_ms: int
    references: dict[str, Reference]
    quote_source: str | None
    quote_event_ms: int | None
    quote_usable: bool
    trade_aligned: bool
    disagreement: bool
    orders_known: bool
    # Earliest expiry across the recorded checks, inclusive. Never infer
    # provider validity at midnight from fresh prices alone.
    qualified_until_ms: int | None = None

    def aligned_for(self, rules: dict[str, Rules]) -> bool:
        """Legacy observations provide only a portfolio-wide result."""
        return self.trade_aligned is True

    def __post_init__(self) -> None:
        integer(self.at_ms)
        if self.qualified_until_ms is not None and integer(self.qualified_until_ms) < self.at_ms:
            raise ValueError("expired recorded evidence")
        if self.quote_event_ms is not None:
            integer(self.quote_event_ms)
        if self.quote_source not in (None, "kraken_spot", "independent_reserve"):
            raise ValueError("invalid recorded conversion source")
        for item in self.references.values():
            identifier(item.update_id)
            if (
                item.selected_source not in (None, SOURCE, *BACKUP_SOURCES)
                or not set(item.eligible_backups) <= set(BACKUP_SOURCES)
                or len(set(item.eligible_backups)) != len(item.eligible_backups)
            ):
                raise ValueError("invalid recorded reference source")


def snapshot(
    history: History, now: int, evidence: Observation | None, rules: dict[str, Rules],
    fx_tick: Decimal,
) -> tuple[Market | None, list[str]]:
    """Reject missing, mismatched or vetoed observations. No alternate quote search."""
    if evidence is None or evidence.at_ms != now:
        return None, ["missing_evidence"]
    reasons: list[str] = []
    if evidence.orders_known is not True:
        reasons.append("unknown_orders")
    if evidence.disagreement is not False:
        reasons.append("aud_disagreement")
    if evidence.quote_usable is not True or not evidence.aligned_for(rules):
        reasons.append("unqualified_conversion")
    books = {}
    for symbol in sorted(rules):
        ref = evidence.references.get(symbol)
        if ref is None:
            reasons.append(f"{symbol}:missing_reference")
            continue
        if ref.primary_fresh is not True or ref.selected_source != SOURCE:
            reasons.append(f"{symbol}:primary_unavailable")
        if ref.disagreement is not False:
            reasons.append(f"{symbol}:reference_disagreement")
        try:
            book = history.known(symbol, now)
            if book["update_id"] != ref.update_id:
                raise FeedError("depth_mismatch")
            if not book["event_ms"] <= book["received_ms"] <= book["sampled_ms"] <= now:
                raise FeedError("invalid_book_time")
            if any(
                Decimal(price) % rules[symbol].tick
                for side in ("bids", "asks") for price, _ in book[side]
            ):
                raise FeedError("invalid_depth_tick")
            books[symbol] = book
        except FeedError as exc:
            reasons.append(f"{symbol}:{exc.reason}")
    try:
        source, fx = history.fx(now)
        if source != evidence.quote_source or fx.event_ms != evidence.quote_event_ms:
            raise FeedError("conversion_mismatch")
        market = Market(books, fx, source, fx_tick)
    except FeedError as exc:
        return None, [*reasons, exc.reason]
    return (None if reasons else market), reasons


def fresh_at(market: Market, at_ms: int) -> bool:
    """Recheck the last pre-midnight snapshot without looking into the next day."""
    return market.fx.fresh(at_ms) and all(
        0 <= at_ms - book["event_ms"] <= TTL for book in market.books.values()
    )
