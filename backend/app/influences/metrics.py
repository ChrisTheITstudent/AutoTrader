"""Pure observations over selected, archive-validated depth and aggregate trades."""

from decimal import ROUND_HALF_EVEN, Context, Decimal, localcontext
from itertools import pairwise
from typing import Any

from app.influences.registry import definition
from app.market_data.models import FeedError, decimal_text, integer

_RATIO_UNIT = Decimal("0.000000000001")
_PRICE_UNIT = Decimal("0.000000000000000001")
Row = dict[str, Any]


def _positive(text: str) -> Decimal:
    return Decimal(decimal_text(text, positive=True))


def _size_5(levels: list[list[str]]) -> Decimal:
    if len(levels) < 5:
        raise ValueError("insufficient_depth")
    return sum((_positive(qty) for _, qty in levels[:5]), Decimal(0))


def _depth(key: str, book: Row) -> Decimal:
    if key == "book_delay_ms":
        return Decimal(book["sampled_ms"] - book["event_ms"])
    bids = book["bids"]
    if key == "bid_depth_5":
        return _size_5(bids)
    asks = book["asks"]
    if key == "ask_depth_5":
        return _size_5(asks)
    bid, size_bid = map(_positive, bids[0])
    ask, size_ask = map(_positive, asks[0])
    if bid >= ask:
        raise ValueError("invalid_data")
    if key in ("book_imbalance", "depth_imbalance_5"):
        if key == "depth_imbalance_5":
            size_bid, size_ask = _size_5(bids), _size_5(asks)
        return ((size_bid - size_ask) / (size_bid + size_ask)).quantize(_RATIO_UNIT)
    mid = (bid + ask) / 2
    if key == "mid_price":
        return mid
    if key == "spread_bps":
        return ((ask - bid) * 10_000 / mid).quantize(_RATIO_UNIT)
    raise ValueError("unknown_metric")


def _trades(key: str, rows: list[Row]) -> Decimal:
    # A delayed REST repair may arrive last. Use exchange sequence for ordering.
    for previous, current in pairwise(rows):
        if current["trade_ms"] < previous["trade_ms"]:
            raise ValueError("invalid_clock")
        if (
            current["trade_id"] != previous["trade_id"] + 1
            or current["first_id"] != previous["last_id"] + 1
        ):
            raise ValueError("trade_gap")
    if key == "last_price":
        return _positive(rows[-1]["price"])
    if key == "trade_delay_ms":
        return Decimal(rows[-1]["received_ms"] - rows[-1]["trade_ms"])
    if key == "return_bps":
        previous_price, price = (_positive(row["price"]) for row in rows)
        return ((price - previous_price) * 10_000 / previous_price).quantize(_RATIO_UNIT)
    if key == "range_bps_3":
        prices = [_positive(row["price"]) for row in rows]
        return ((max(prices) - min(prices)) * 10_000 / prices[0]).quantize(_RATIO_UNIT)
    if key == "vwap_3":
        turnover = total = Decimal(0)
        for row in rows:
            quantity = _positive(row["quantity"])
            turnover += _positive(row["price"]) * quantity
            total += quantity
        return (turnover / total).quantize(_PRICE_UNIT)

    if key not in ("volume_3", "flow_3"):
        raise ValueError("unknown_metric")
    volume = net = Decimal(0)
    for row in rows:
        quantity = _positive(row["quantity"])
        volume += quantity
        # A resting buyer means the taker sold this quantity.
        net += -quantity if row["buyer_maker"] else quantity
    return volume if key == "volume_3" else (net / volume).quantize(_RATIO_UNIT)


def _clock(kind: str, row: Row, available: int, at_ms: int) -> None:
    receipt = integer(row["received_ms"])
    if kind == "depth":
        valid = integer(row["event_ms"]) <= receipt <= integer(row["sampled_ms"]) == available
    else:
        trade = integer(row["trade_ms"])
        event = trade if row["event_ms"] is None else integer(row["event_ms"])
        valid = trade <= event <= receipt == available
    if not valid or available >= integer(at_ms):
        raise ValueError("invalid_clock")


def measure(
    key: str, events: tuple[dict[str, Any], ...], at_ms: int, *, version: int = 1,
) -> str:
    """Return a canonical plain decimal. The registry checks age before dispatch."""
    try:
        spec = definition(key, version)
    except ValueError as exc:
        raise ValueError("unknown_metric") from exc
    kind, count = spec.stream, spec.count
    if len(events) != count:
        raise ValueError("invalid_window")

    try:
        rows: list[Row] = []
        for event in events:
            row = event["data"]
            if event["kind"] != kind or rows and (
                row["symbol"] != rows[0]["symbol"] or row["source"] != rows[0]["source"]
            ):
                raise ValueError("invalid_window")
            available = integer(event["available_ms"])
            _clock(kind, row, available, at_ms)
            rows.append(row)

        # M2 permits 24 integral and 18 fractional digits. Leave ample precision
        # for extreme price ratios before the single rounding step.
        with localcontext(Context(prec=128, rounding=ROUND_HALF_EVEN)):
            value = _depth(key, rows[0]) if kind == "depth" else _trades(key, rows)
            return format(value.normalize(), "f") if value else "0"
    except (FeedError, KeyError, IndexError, TypeError, ArithmeticError) as exc:
        raise ValueError("invalid_data") from exc
