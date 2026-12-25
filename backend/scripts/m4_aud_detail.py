"""Count selected AUD trade differences without changing inputs or replay decisions."""

from decimal import Decimal
from typing import Any

from app.market_data.aud_reference import FX_PAIR, FX_SOURCE, AudRate
from app.market_data.aud_venues import MAX_RECEIPT_AGE_MS, VENUES, VenueTrade
from app.market_data.micro_models import identifier
from app.market_data.models import FeedError, decimal_text, integer
from app.risk.reconcile import Key, Row
from app.risk.recording import Frame

_OUTCOMES = ("exact", "receipt_only", "trade_mismatch")
_DETAIL = (
    "absent_key", "trade_time_changed", "rate_value_changed", "rate_text_only",
    "quantity_changed", "trade_and_receipt", "rate_text_and_receipt",
    "recorded_receipt_later", "recorded_receipt_earlier", "archived_receipt_expired",
)


def _key(source: str, data: Row, *, archived: bool) -> Key:
    if source == FX_SOURCE:
        fields = data.copy()
        if archived and (fields.pop("source") != source or fields.pop("pair") != FX_PAIR):
            raise ValueError
        rate = AudRate(**fields)
        if integer(rate.trade_ms) > integer(rate.received_ms) + 5000:
            raise ValueError
        decimal_text(rate.aud_per_usdt, positive=True)
        return source, FX_PAIR, identifier(rate.trade_id)
    venue = VenueTrade(**data)
    if source not in VENUES or venue.source != source:
        raise ValueError
    return source, FX_PAIR, venue.native_id


def _compare(now: int, data: Row, row: Row, counts: dict[str, int]) -> str:
    # Numeric equality explains a spelling difference. It cannot grant an exact match.
    rate_changed = data["aud_per_usdt"] != row["aud_per_usdt"]
    spelling = rate_changed and Decimal(data["aud_per_usdt"]) == Decimal(row["aud_per_usdt"])
    stamp = data["trade_ms"] != row["trade_ms"]
    quantity = data.get("quantity") != row.get("quantity")
    received, archived = data["received_ms"], row["received_ms"]
    receipt = received != archived
    changed = rate_changed or stamp or quantity
    counts["trade_time_changed"] += int(stamp)
    counts["rate_value_changed"] += int(rate_changed and not spelling)
    counts["rate_text_only"] += int(spelling)
    counts["quantity_changed"] += int(quantity)
    counts["trade_and_receipt"] += int(changed and receipt)
    counts["rate_text_and_receipt"] += int(spelling and receipt)
    counts["recorded_receipt_later"] += int(received > archived)
    counts["recorded_receipt_earlier"] += int(received < archived)
    counts["archived_receipt_expired"] += int(
        0 <= now - received <= MAX_RECEIPT_AGE_MS < now - archived
    )
    if changed:
        return "trade_mismatch"
    return "receipt_only" if receipt else "exact"


def trade_details(frames: list[Frame], trades: dict[Key, Row]) -> dict[str, Any]:
    """Classify each frame once. Detail counts overlap, including rate text and receipt."""
    counts = dict.fromkeys((*_OUTCOMES, "unselected", *_DETAIL), 0)
    by_source: dict[str, dict[str, int]] = {}
    distinct: set[Key] = set()
    mismatched: set[Key] = set()
    previous = -1
    try:
        if not frames or not isinstance(trades, dict):
            raise ValueError
        for frame in frames:
            now = integer(frame.at_ms)
            if now <= previous:
                raise ValueError
            previous = now
            aud = frame.aud
            source, data = aud.trade_source, aud.trade
            if aud.basis != "last_trade":
                if (
                    aud.basis not in ("quote_midpoint", "unavailable", "disagreement")
                    or source is not None or data is not None or aud.trade_aligned
                    or aud.quote_usable != (aud.basis == "quote_midpoint")
                ):
                    raise ValueError
                counts["unselected"] += 1
                continue
            if source is None or data is None:
                raise ValueError
            key = _key(source, data, archived=False)
            if key not in trades:
                counts["absent_key"] += 1
                category = "trade_mismatch"
            else:
                row = trades[key]
                if _key(source, row, archived=True) != key:
                    raise ValueError
                category = _compare(now, data, row, counts)
            counts[category] += 1
            venue = by_source.setdefault(source, dict.fromkeys((*_OUTCOMES, "distinct_trades"), 0))
            venue[category] += 1
            if key not in distinct:
                distinct.add(key)
                venue["distinct_trades"] += 1
            if category != "exact":
                mismatched.add(key)
    except (TypeError, ValueError, KeyError, AttributeError, FeedError):
        raise ValueError("invalid AUD evidence") from None
    return {
        **counts, "distinct_trades": len(distinct),
        "distinct_mismatched_trades": len(mismatched), "by_source": by_source,
    }
