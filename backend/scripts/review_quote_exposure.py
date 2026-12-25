"""Measure dependence on each AUD quote venue in a complete, uninterrupted shadow file."""

import argparse
import json
from pathlib import Path
from typing import Any

from app.market_data.aud_venues import IR
from app.market_data.models import FeedError
from scripts.liquidity_shadow import PRIMARY
from scripts.review_evidence import require
from scripts.review_quote_gaps import Sample
from scripts.review_quote_gaps import review as review_gaps

Row = dict[str, Any]
WIDTHS = (15, 30, 150, 450)


def exposure(slots: list[int], n: int, margin: int) -> Row:
    """Withhold only sole-source observations. Never replace a lost or vetoed quote."""
    # Each candidate spans the first and last loss needed to cross the gate.
    # Consecutive entries are ordered selected slots, not necessarily adjacent polls.
    breach = None
    if 0 <= margin < len(slots):
        width, start = min(
            (slots[i + margin] - slots[i] + 1, slots[i]) for i in range(len(slots) - margin)
        )
        breach = {"first_slot": start, "slots": width, "lost": margin + 1}

    only = set(slots)
    prefix = [0]
    for slot in range(n):
        prefix.append(prefix[-1] + int(slot in only))
    windows = []
    for size in WIDTHS:
        if size > n:
            continue
        loss, start = max(
            ((prefix[i + size] - prefix[i], i) for i in range(n - size + 1)),
            key=lambda pair: pair[0],
        )
        windows.append({"slots": size, "first_slot": start, "lost": loss})
    return {"sole_fresh": len(slots), "shortest_breach": breach, "worst_windows": windows}


def review(path: Path) -> Row:
    slots: dict[str, list[int]] = {PRIMARY: [], IR: []}
    usable = both = 0

    def observe(sample: Sample, row: Row) -> None:
        nonlocal usable, both
        aud = row["evidence"]["aud"]
        # review_gaps already checked the reported flags, source and veto.
        if not aud["quote_usable"]:
            return
        usable += 1
        if aud["quote_fresh"] and aud["book"]["fresh"]:
            both += 1
        else:
            slots[aud["quote_source"]].append(sample.slot)

    baseline = review_gaps(path, on_poll=observe)
    n = baseline["scheduled"]
    require(not baseline["missing_slots"])
    require(both + sum(map(len, slots.values())) == usable)
    # The gate is strictly above 95 percent, even for exact multiples of 20.
    minimum = 95 * n // 100 + 1
    margin = usable - minimum
    require(not baseline["market_passed"] or margin >= 0)
    return {
        "observation_only": True,
        "market_passed": baseline["market_passed"],
        "scheduled": n,
        "usable": usable,
        "usable_both_fresh": both,
        "minimum_usable": minimum,
        "quote_gate_passed": margin >= 0,
        "margin_polls": margin,
        "sources": {venue: exposure(indices, n, margin) for venue, indices in slots.items()},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("shadow_journal", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(review(args.shadow_journal), indent=2))
    except (OSError, KeyError, TypeError, ValueError, ArithmeticError, FeedError, RecursionError):
        parser.error("Need one complete, consistent shadow file without missing observations")
