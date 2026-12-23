"""Offline, forward-only correlation of two isolated public observation journals."""

import argparse
import json
from bisect import bisect_left
from collections import Counter
from collections.abc import Iterator
from decimal import Decimal, localcontext
from fractions import Fraction
from pathlib import Path

from app.market_data.aud_quote import MAX_AGE
from app.market_data.aud_venues import BTCM, OKX, VenueTrade
from app.market_data.models import FeedError, integer
from scripts.liquidity_shadow import compare, records
from scripts.paired_books import Row
from scripts.review_evidence import require
from scripts.review_paired_books import levels, metrics, samples, sweep

SIZES = (5, 10, 25)
FEES = (0, 5, 10, 20, 40)


def match(aud: Row, readings: Row) -> str:
    """Check native identity, economics and expiry again at the poll clock."""
    now = integer(aud["observed_ms"])
    if aud["basis"] != "disagreement":
        return "no_veto"
    venues = {row["source"]: row for row in aud["venues"]}
    require(len(venues) == len(aud["venues"]))
    prices = {}
    for name in (BTCM, OKX):
        source = venues[name]
        if source["fresh"] is not True:
            return "other_veto"
        active = VenueTrade(**source["trade"])
        paired = VenueTrade(**readings[name]["data"])
        require(active.source == paired.source == name)
        if not all(t.fresh(now) and t.trade_ms <= now for t in (active, paired)):
            return "expired"
        if active.native_id != paired.native_id:
            return "different_trade"
        require(active.trade_ms == paired.trade_ms)
        require(Decimal(active.quantity) == Decimal(paired.quantity))
        require(Decimal(active.aud_per_usdt) == Decimal(paired.aud_per_usdt))
        prices[name] = Decimal(active.aud_per_usdt)
    low, high = sorted(prices, key=prices.__getitem__)
    if aud["conflict_key"] != f"low={low}/trade,high={high}/trade":
        return "other_veto"
    require((prices[high] - prices[low]) * 100 > prices[low])
    for name, value in prices.items():
        require(Decimal(aud["conflict_detail"]["prices"][name + "/trade"]) == value)
    return "verified_pair_veto"


def stress(readings: Row, totals: dict[int, Counter[str]]) -> None:
    """Count positive net differences separately. Never add repeated paper opportunities."""
    btc, okx = readings["btc_book"]["data"], readings["okx_book"]["data"]
    for buy, sell, width, other in ((btc, okx, 3, 4), (okx, btc, 4, 3)):
        asks = levels(buy["asks"], width, False)
        bids = levels(sell["bids"], other, True)
        if asks[0][0] >= bids[0][0]:
            continue
        for size in SIZES:
            gross = sweep(asks, bids, Decimal(size))
            if gross is None:
                totals[size]["insufficient_depth"] += 1
                continue
            totals[size]["crosses_with_depth"] += 1
            for bp in FEES:
                fee = Fraction(bp, 10000)
                totals[size][f"positive_{bp}bp"] += int(gross * (1 - fee) > size * (1 + fee))


def join(polls: list[Row], paired: Path) -> Row:
    times = [integer(p["observed_ms"]) for p in polls]
    require(bool(times) and all(a < b for a, b in zip(times, times[1:], strict=False)))
    previous = (0, 0, 0)
    used: set[int] = set()
    pairs: set[tuple[str, str]] = set()
    outcomes: Counter[str] = Counter()
    all_costs: dict[int, Counter[str]] = {n: Counter() for n in SIZES}
    veto_costs: dict[int, Counter[str]] = {n: Counter() for n in SIZES}
    veto_books: Counter[str] = Counter()
    with localcontext() as ctx:
        ctx.prec = 100
        for sample in samples(paired):
            complete = sample["index"] + 1 == sample["samples"]
            rows = sample["readings"]
            try:
                quality, previous = metrics(rows, previous)
            except (KeyError, TypeError, ValueError, ArithmeticError, FeedError, IndexError):
                outcomes["invalid"] += 1
                continue
            if not quality["event_aligned"]:
                outcomes["unaligned"] += 1
                continue
            ready = max(r["end"] for r in rows.values())
            index = bisect_left(times, ready)
            if index == len(times) or times[index] - ready > 3000:
                outcomes["no_timely_poll"] += 1
                continue
            require(index not in used)
            if any(times[index] - previous[i] > MAX_AGE for i in (1, 2)):
                outcomes["expired_book"] += 1
                continue
            used.add(index)
            label = match(polls[index], rows)
            outcomes[label] += 1
            stress(rows, all_costs)
            if label == "verified_pair_veto":
                pairs.add((rows[BTCM]["data"]["native_id"], rows[OKX]["data"]["native_id"]))
                veto_books.update(quality)
                stress(rows, veto_costs)
    return {
        "paired_complete": complete,
        "observations": outcomes.total(),
        "joined": len(used),
        "outcomes": dict(outcomes),
        "distinct_veto_pairs": len(pairs),
        "veto_books": dict(veto_books),
        "all_joined_scenarios": all_costs,
        "verified_veto_scenarios": veto_costs,
    }


def audit(shadow: Path, paired: Path) -> Row:
    polls: list[Row] = []

    def collect() -> Iterator[Row]:
        for row in records(shadow):
            if row["stage"] == "poll":
                polls.append(row["evidence"]["aud"])
            yield row

    result = compare(collect())
    require(result["complete"] and result["polls"] == result["scheduled"])
    return {
        "observation_only": True,
        "market_passed": result["market_passed"],
        "market_polls": result["polls"],
        "veto_polls": result["baseline_misses"].get("disagreement", 0),
        **join(polls, paired),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("shadow", type=Path)
    parser.add_argument("paired", type=Path)
    args = parser.parse_args()
    report = audit(args.shadow, args.paired)
    print(json.dumps(report, indent=2))
    raise SystemExit(0 if report["paired_complete"] and report["joined"] else 2)
