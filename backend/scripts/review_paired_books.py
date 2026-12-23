"""Replay paired venue observations without publishing rates or changing qualification."""

import argparse
import json
from collections import Counter
from collections.abc import Iterator
from decimal import Decimal, localcontext
from fractions import Fraction
from pathlib import Path

from app.market_data.aud_quote import MAX_AGE
from app.market_data.aud_venues import BTCM, OKX, VenueTrade
from app.market_data.models import FeedError, decimal_text, integer
from scripts.paired_books import URLS, Row
from scripts.review_evidence import parse, require

Levels = list[tuple[Decimal, Decimal]]
SIZE = Decimal(25)
FEE = Fraction(1, 1000)


def levels(raw: object, width: int, bids: bool) -> Levels:
    if not isinstance(raw, list) or not 1 <= len(raw) <= 5:
        raise ValueError("Missing depth")
    result: Levels = []
    for item in raw:
        if not isinstance(item, list) or len(item) != width:
            raise ValueError("Malformed level")
        price = Decimal(decimal_text(item[0], positive=True))
        quantity = Decimal(decimal_text(item[1], positive=True))
        if result:
            previous = result[-1][0]
            require(price <= previous if bids else price >= previous)
        result.append((price, quantity))
    return result


def sweep(asks: Levels, bids: Levels, spend_aud: Decimal = SIZE) -> Fraction | None:
    """Gross proceeds selling the same quantity on the other book."""
    require(0 < spend_aud <= SIZE)
    remaining, units = Fraction(spend_aud), Fraction(0)
    for price, size in asks:
        spend = min(Fraction(price) * Fraction(size), remaining)
        units += spend / Fraction(price)
        remaining -= spend
        if not remaining:
            break
    if remaining:
        return None
    proceeds = Fraction(0)
    for price, size in bids:
        sold = min(units, Fraction(size))
        proceeds += sold * Fraction(price)
        units -= sold
        if not units:
            return proceeds
    return None


def metrics(
    rows: Row, last: tuple[int, int, int], impacts: list[Fraction] | None = None
) -> tuple[Counter[str], tuple[int, int, int]]:
    require(set(rows) == set(URLS))
    if any("error" in row for row in rows.values()):
        return Counter({"request_error": 1}), last
    now = max(integer(row["end"]) for row in rows.values())
    for row in rows.values():
        require(0 <= now - integer(row["start"]) <= MAX_AGE)
        require(row["end"] >= row["start"])
    left, right = rows["btc_book"], rows["okx_book"]
    btc, okx = left["data"], right["data"]
    identifier, stamp = btc["snapshot_id"], okx["event_ms"]
    require(type(identifier) is int and 0 < identifier < 2**63)
    require(isinstance(stamp, str) and stamp.isascii() and stamp.isdigit() and len(stamp) == 13)
    event = integer(int(stamp))
    require(event <= right["end"] and now - event <= MAX_AGE)
    if abs(left["end"] - right["end"]) > 5000:
        return Counter({"receipt_skew": 1}), last
    if identifier <= last[0] or event <= last[1]:
        return Counter({"repeated_or_regressed": 1}), last

    btc_event = last[2]
    timed = "event_ms" in btc
    if timed:
        btc_event = integer(btc["event_ms"])
        require(btc_event <= left["end"] and now - btc_event <= MAX_AGE)
        if btc_event <= last[2]:
            return Counter({"repeated_or_regressed": 1}), last
        if abs(btc_event - event) > 5000:
            return Counter({"event_skew": 1}), last
    counts: Counter[str] = Counter()
    counts["event_aligned" if timed else "receipt_only"] += 1
    books = []
    fresh: list[tuple[str, Decimal]] = []
    for name, raw, width in ((BTCM, btc, 3 if timed else 2), (OKX, okx, 4)):
        bids = levels(raw["bids"], width, True)
        asks = levels(raw["asks"], width, False)
        bid, ask = bids[0][0], asks[0][0]
        require(bid < ask)
        counts[name + "_wide"] += int((ask - bid) * 10000 > bid * 25)
        bid_value = sum(p * q for p, q in bids if p == bid)
        ask_value = sum(p * q for p, q in asks if p == ask)
        counts[name + "_thin"] += int(min(bid_value, ask_value) < SIZE)
        books.append((bids, asks))
        trade = VenueTrade(**rows[name]["data"])
        require(trade.source == name and trade.received_ms == rows[name]["end"])
        require(trade.trade_ms <= trade.received_ms)
        if trade.fresh(now):
            fresh.append((name, Decimal(trade.aud_per_usdt)))
            counts[name + "_fresh_trade"] += 1
    best_bid = max(book[0][0][0] for book in books)
    best_ask = min(book[1][0][0] for book in books)
    low = min(book[0][0][0] for book in books)
    high = max(book[1][0][0] for book in books)
    counts["both_narrow_and_sized"] += int(
        not any(counts[name + suffix] for name in (BTCM, OKX) for suffix in ("_thin", "_wide"))
    )
    counts["book_range_above_100bp"] += int((high - low) * 100 > low)
    for source, price in fresh:
        counts[source + "_inside_both"] += int(best_bid <= price <= best_ask)
    if len(fresh) == 2:
        counts["both_fresh"] += 1
        prices = [p for _, p in fresh]
        if (max(prices) - min(prices)) * 100 > min(prices):
            counts["trade_conflict"] += 1

    for buy, sell in ((0, 1), (1, 0)):
        offers, demand = books[buy][1], books[sell][0]
        if offers[0][0] >= demand[0][0]:
            continue
        counts["crossed"] += 1
        gross = sweep(offers, demand)
        if timed and impacts is not None and gross is not None:
            impacts.append(gross * (1 - FEE) - Fraction(SIZE) * (1 + FEE))
        if gross is None:
            counts["insufficient_depth"] += 1
        elif gross <= SIZE:
            counts["lost_to_depth"] += 1
        elif gross * (1 - FEE) <= Fraction(SIZE) * (1 + FEE):
            counts["lost_to_fees"] += 1
        else:
            counts["positive_after_assumed_fees"] += 1
    counts["compared"] += 1
    return counts, (identifier, event, btc_event)


def samples(path: Path) -> Iterator[Row]:
    expected = None
    count = 0
    with path.open("rb") as stream:
        while line := stream.readline(65537):
            require(len(line) <= 65536 and line.endswith(b"\n"))
            row = parse(line)
            if expected is None:
                expected = integer(row["samples"])
                require(1 <= expected <= 120)
            require(
                integer(row["samples"]) == expected and integer(row["index"]) == count < expected
            )
            yield row
            count += 1
    require(count > 0)


def review(path: Path) -> Row:
    impacts: list[Fraction] = []
    totals: Counter[str] = Counter()
    last = (0, 0, 0)
    with localcontext() as ctx:
        ctx.prec = 100
        for row in samples(path):
            expected = row["samples"]
            count = row["index"] + 1
            try:
                counts, last = metrics(row["readings"], last, impacts)
            except (ValueError, FeedError, KeyError, TypeError, ArithmeticError, IndexError):
                counts = Counter({"invalid": 1})
            totals.update(counts)

    def display(value: Fraction) -> str:
        return format(Decimal(value.numerator) / Decimal(value.denominator), ".8f")

    return {
        "observation_only": True,
        "all_samples_event_aligned": count == expected == totals["event_aligned"],
        "timed_crosses_with_depth": len(impacts),
        "hypothetical_min_aud": display(min(impacts)) if impacts else None,
        "hypothetical_max_aud": display(max(impacts)) if impacts else None,
        "samples": count,
        "complete": count == expected,
        "counts": dict(totals),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("journal", type=Path)
    result = review(parser.parse_args().journal)
    print(json.dumps(result, indent=2))
    raise SystemExit(
        0 if result["complete"] and result["counts"].get("compared") == result["samples"] else 2
    )
