"""Reconcile an M3 owner summary offline. Diagnostic only, never grants acceptance."""

import argparse
import json
import re
from pathlib import Path
from typing import Any

from scripts.acceptance import AUD_VENUES, coherent_aud_evidence
from scripts.review_evidence import parse, require

REASONS = {"event_old", "receipt_old", "both_old", "clock_skew", "within_age", "no_record"}


def count(value: Any) -> int:
    require(type(value) is int and value >= 0)
    return int(value)


def diagnose(owner: dict[str, Any], expected: str) -> dict[str, Any]:
    require(re.fullmatch("[0-9a-f]{40}", expected) is not None and owner["commit"] == expected)
    market = owner["market"]
    n = count(market["polls"])
    require(0 < n <= 900 and n + count(market["missed_slots"]) == 900)
    require(market["scheduled_polls"] == 900 and market["requested_seconds"] == 1800)
    health = market["healthy_polls"]
    trades = count(health["aud_trade"])
    quotes = count(health["quote_usable"])
    require(trades <= n and quotes <= n and coherent_aud_evidence(market))
    sources = market["aud_trade_source_polls"]
    require(set(sources) <= AUD_VENUES and sum(count(v) for v in sources.values()) == trades)
    require(count(health["quote_primary"]) + count(health["quote_backup"]) == quotes)
    # Checkpoint deltas and elapsed-time windows can assign boundary polls differently.
    for windows, key in (
        (market["aud_five_minute_windows"], "trade"),
        (owner["journal_review"]["windows"], "aud_trade"),
    ):
        require(len(windows) == 6)
        require(all(count(w[key]) <= count(w["polls"]) for w in windows))
        require(sum(w["polls"] for w in windows) == n and sum(w[key] for w in windows) == trades)
    require(sum(count(w["quote_usable"]) for w in owner["journal_review"]["windows"]) == quotes)
    data = market["aud_evidence"]
    misses = n - trades
    ages = data["gap_age_counts"]
    require(isinstance(ages, dict) and set(ages) == (AUD_VENUES if misses else set()))
    for rows in ages.values():
        require(isinstance(rows, dict) and set(rows) <= REASONS)
        require(sum(count(v) for v in rows.values()) == misses)
    conflicts = count(market["aud_disagreement_polls"])
    require(conflicts == data["outcomes"].get("disagreement", 0))
    require(conflicts == sum(count(v) for v in market["aud_conflict_counts"].values()))
    minimum = (95 * n + 99) // 100
    return {
        "polls": n,
        "trade_polls": trades,
        "minimum_trade_polls": minimum,
        "trade_shortfall": max(0, minimum - trades),
        "quote_shortfall": max(0, 95 * n // 100 + 1 - quotes),
        "misses": misses,
        "conflicts": conflicts,
        "every_miss_all_observing_event_old": bool(
            misses
            and data["outcomes"].get("all_observing_none_fresh") == misses
            and all(count(data["observing_polls"][v]) == n for v in AUD_VENUES)
            and all(rows.get("event_old") == misses for rows in ages.values())
        ),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("commit")
    args = parser.parse_args()
    try:
        print(json.dumps(diagnose(parse(args.report.read_bytes()), args.commit), indent=2))
    except (OSError, KeyError, ValueError, TypeError, ArithmeticError):
        parser.error("Incomplete, inconsistent or mismatched owner summary")
