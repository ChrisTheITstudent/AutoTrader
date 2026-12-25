"""Audit recorded reference drills offline. Counts describe sampled exposure only."""

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

from app.market_data.reference_models import (
    BACKUP_SOURCES,
    PAIRS,
    RECOVERY_MS,
    SECONDARY_RECEIPT_MS,
    SECONDARY_STALE_MS,
)
from scripts.reference_drill import OUTAGE_MS, PERIOD_MS
from scripts.review_evidence import parse, require

Row = dict[str, Any]
STALE = {"trade_stale", "receipt_stale", "clock_skew"}
OMITTED = STALE | {
    "disabled", "starting", "verifying", "stopped", "reconnecting", "source_unavailable",
    "no_observation",
}
FRESH = {"awaiting_agreement", "agreement_expired", "older_than_agreement", "deviation_limit"}
SERVICE = OMITTED | FRESH | {"venue_disagreement", "evaluation_expired"}
LOSSES = {"cross_venue_deviation_limit", "no_fresh_price", "secondary_not_qualified"}
DETAILS = {"restore_ms", "recovered_ms", "first_unavailable"}
FIELDS = {
    "polls", "eligible_polls", "ineligible_reasons", "no_backup_polls", "both_eligible_polls",
    "fallback_polls", "unavailable_polls", "armed_ms", "primary_recovery_ms", "passed",
}
HEALTH = ("kraken_ready", "okx_ready", "secondary_ready")


def count(n: Any) -> int:
    if type(n) is not int or n < 0:
        raise ValueError("Invalid drill count or time")
    return n


def tally(values: Row, keys: set[str]) -> int:
    require(isinstance(values, dict) and values.keys() <= keys)
    require(all(count(n) > 0 for n in values.values()))
    return sum(values.values())


def snapshot(row: Row, end: int) -> None:
    first = row["first_unavailable"]
    if not row["unavailable_polls"]:
        require(first is None)
        return
    require(isinstance(first, dict) and set(first) == {"reason", "since_loss_ms", "venues"})
    armed = row["armed_ms"]
    loss = armed + count(first["since_loss_ms"])
    last = min(armed + OUTAGE_MS, end) - 1
    require(armed // 2000 < loss // 2000 and loss <= last)
    require(sum(row["unavailable_polls"].values()) <= 1 + last // 2000 - loss // 2000)
    reason = first["reason"]
    require(reason in row["unavailable_polls"])
    venues = first["venues"]
    require(isinstance(venues, dict) and set(venues) == set(BACKUP_SOURCES))
    fresh = qualified = 0
    service_ready = []
    for source, venue in venues.items():
        require(set(venue) == {
            "service", "drill_before_decision", "trade_age_ms", "receipt_age_ms",
        })
        service, before = venue["service"], venue["drill_before_decision"]
        trade, receipt = venue["trade_age_ms"], venue["receipt_age_ms"]
        require(before in STALE | FRESH | {"no_observation", "qualified"})
        # The service omits stale and disconnected observations from the
        # simulated inputs. A service-fresh trade can still expire in transit.
        if service in OMITTED:
            require(before == "no_observation")
        if service == "qualified":
            require(source in row["eligible_polls"] and before != "no_observation")
            service_ready.append(source)
        else:
            require(f"{source}/{service}" in row["ineligible_reasons"])
        if trade is None or receipt is None:
            require(trade is receipt is None and before == "no_observation")
            require(service not in FRESH | STALE | {"qualified", "source_unavailable"})
            continue
        require(type(trade) is int and type(receipt) is int)
        require(service != "no_observation")
        if service == "trade_stale":
            require(trade > SECONDARY_STALE_MS)
        if service == "receipt_stale":
            require(receipt > SECONDARY_RECEIPT_MS)
        if before == "no_observation":
            continue
        if trade > SECONDARY_STALE_MS:
            require(before == "trade_stale")
        elif receipt > SECONDARY_RECEIPT_MS:
            require(before == "receipt_stale")
        elif trade < -5000 or receipt < 0:
            require(before == "clock_skew")
        else:
            require(before in FRESH | {"qualified"})
            fresh += 1
            qualified += int(before == "qualified")
    # Service and exercise use separate agreement histories.
    if not service_ready:
        require(row["no_backup_polls"] > 0)
    elif len(service_ready) == 2:
        require(row["both_eligible_polls"] > 0)
    else:
        require(row["eligible_polls"][service_ready[0]] > row["both_eligible_polls"])
    if reason == "cross_venue_deviation_limit":
        require(fresh == 2)
    else:
        require(not qualified and (reason == "no_fresh_price") == (fresh == 0))


def exercise(row: Row, start: int, end: int, detailed: bool) -> int:
    routes = tally(row["fallback_polls"], set(BACKUP_SOURCES))
    failures = tally(row["unavailable_polls"], LOSSES)
    hidden = routes + failures
    armed, recovery = row["armed_ms"], row["primary_recovery_ms"]
    restored = row.get("restore_ms")
    recovered = row.get("recovered_ms")
    if armed is None:
        require(not hidden and recovery is None and restored is None)
    else:
        require(start <= count(armed) < end and bool(row["eligible_polls"]))
        # The two-second scheduler skips missed slots and never backfills.
        last = min(end, armed + OUTAGE_MS) - 1
        require(hidden <= last // 2000 - armed // 2000)
        needed = 1 + hidden + int(restored is not None or recovery is not None)
        require(needed + int(bool(recovery)) <= row["polls"])
        if recovery is not None:
            require(armed + OUTAGE_MS + count(recovery) < end)
            require(not hidden or recovery > 0)
        if restored is not None:
            require(armed + OUTAGE_MS <= count(restored) < end)
        # Place all remaining samples before arming or from restoration onwards.
        # Older reports can only bound the earliest possible restoration.
        resume = restored if detailed else armed + OUTAGE_MS
        before = 1 + (armed - start) // 2000
        after = 0 if resume is None else max(1, PERIOD_MS // 2000 - (resume - start) // 2000)
        require(row["polls"] <= before + hidden + after)
    if detailed:
        require((recovered is None) == (recovery is None))
        if recovered is not None:
            require(restored is not None and count(recovered) == restored + recovery < end)
        snapshot(row, end)
    recovered_in_time = recovery is not None and RECOVERY_MS <= recovery <= 30_000
    passed = routes >= 3 and not failures and recovered_in_time
    require(row["passed"] is passed)
    return hidden


def exposure(row: Row, totals: Row) -> list[int]:
    n = count(row["polls"])
    ready, reasons = row["eligible_polls"], row["ineligible_reasons"]
    tally(ready, set(BACKUP_SOURCES))
    tally(reasons, {s + "/" + r for s in BACKUP_SOURCES for r in SERVICE})
    values = [ready.get(s, 0) for s in BACKUP_SOURCES]
    for venue, available in zip(BACKUP_SOURCES, values, strict=True):
        require(available + sum(v for k, v in reasons.items() if k.startswith(venue + "/")) == n)
        # Each drill has its own agreements, but can only use service-fresh inputs.
        omitted = sum(reasons.get(f"{venue}/{reason}", 0) for reason in OMITTED)
        require(row["fallback_polls"].get(venue, 0) <= n - omitted)
    both, neither = count(row["both_eligible_polls"]), count(row["no_backup_polls"])
    require(both <= min(values) and sum(values) - both + neither == n)
    for key in ("eligible_polls", "ineligible_reasons", "fallback_polls", "unavailable_polls"):
        totals.setdefault(key, Counter()).update(row[key])
    for key in ("both_eligible_polls", "no_backup_polls"):
        totals[key] = totals.get(key, 0) + row[key]
    return [*values, n - neither, both]


def _review(data: Row) -> Row:
    market = data.get("market", data)
    seconds, polls = count(market["requested_seconds"]), count(market["polls"])
    require(seconds in (1800, 3600) and 0 < polls <= seconds // 2)
    scheduled = count(market["scheduled_polls"])
    require(scheduled == polls + count(market["missed_slots"]) == seconds // 2)
    elapsed = market["elapsed_seconds"]
    require(type(elapsed) in (float, int) and seconds <= elapsed < seconds + 60)
    periods = market["reference_drills"]
    require(isinstance(periods, list) and len(periods) * PERIOD_MS == seconds * 1000)
    detailed = "first_unavailable" in periods[0]["BTCUSDT"]
    fields = FIELDS | DETAILS if detailed else FIELDS
    failures = []
    symbols: dict[str, Row] = {s: {} for s in PAIRS}
    lower, upper = [0] * 4, [0] * 4
    sampled = cross = 0
    for i, period in enumerate(periods, 1):
        require(isinstance(period, dict) and period.keys() == PAIRS.keys())
        n = count(period["BTCUSDT"]["polls"])
        sampled += n
        require(n <= PERIOD_MS // 2000 and sampled <= i * PERIOD_MS // 2000)
        # Only the last collection can overrun the test. Elapsed seconds are
        # rounded to hundredths, so allow up to five additional milliseconds.
        end = i * PERIOD_MS if i < len(periods) else int(elapsed * 1000) + 6
        coverage = []
        outages: dict[int, tuple[int | None, int]] = {}
        for symbol, row in period.items():
            require(isinstance(row, dict) and set(row) == fields)
            require(count(row["polls"]) == n)
            hidden = exercise(row, (i - 1) * PERIOD_MS, end, detailed)
            # Both symbols share the same sample clock. Identically armed
            # outages see the same hidden slots and restoration. A symbol
            # can take longer to recover after the primary returns.
            armed = row["armed_ms"]
            if armed is not None:
                window = (row.get("restore_ms"), hidden)
                require(outages.setdefault(armed, window) == window)
            coverage.append(exposure(row, symbols[symbol]))
            if not row["passed"]:
                failures.append({"period": i, "symbol": symbol, **{
                    k: row[k] for k in (
                        "armed_ms", "fallback_polls", "unavailable_polls", "primary_recovery_ms",
                        "restore_ms", "recovered_ms", "first_unavailable",
                    ) if k in row
                }})
        # Per-period marginals bound simultaneous eligibility across the two symbols.
        a, b = coverage
        for j, (x, y) in enumerate(zip(a, b, strict=True)):
            lower[j] += max(0, x + y - n)
            upper[j] += min(x, y)
        cross += sum(min(a[j] - a[3], b[1 - j] - b[3]) for j in (0, 1))
    require(sampled == polls and market["drills_passed"] is (not failures))
    if "operational_passed" in market:
        require(type(market["operational_passed"]) is bool)
        require(not failures or not market["operational_passed"])
    health = market["healthy_polls"]
    require(isinstance(health, dict) and all(count(n) <= polls for n in health.values()))
    ready = [count(health[key]) for key in HEALTH]
    for j, value in enumerate(ready):
        require(lower[j] <= value <= upper[j])
        if "healthy_poll_percent" in market:
            pct = market["healthy_poll_percent"][HEALTH[j]]
            require(type(pct) in (float, int) and pct == round(value / polls * 100, 2))
    k, o, any_ready = ready
    require(max(k, o) <= any_ready)
    # Either venue can cover both symbols, or each symbol uses a different venue.
    require(max(lower[3], k + o - any_ready) <= min(upper[3], k, o, k + o + cross - any_ready))
    return {
        "seconds": seconds, "polls": polls, "periods": len(periods), "detailed": detailed,
        "both_symbols_ready": dict(zip(HEALTH, ready, strict=True)),
        "any_symbol_without_backup_polls": polls - any_ready,
        "symbols": symbols, "failed_drills": failures,
        "note": "Service eligibility and simulated outages are distinct. Periods start at 1.",
    }


def review(data: Row) -> Row:
    try:
        require(isinstance(data, dict))
        return _review(data)
    except (AttributeError, IndexError, KeyError, TypeError, OverflowError) as exc:
        raise ValueError("Invalid reference drill report") from exc


def check_market_drills(market: Row, *, require_details: bool = True) -> Row:
    """Check the same market object as the owner gates, never a nested replacement."""
    require("market" not in market)
    result = review(market)
    require(not require_details or result["detailed"] is True)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    try:
        require(args.report.stat().st_size <= 4_000_000)
        summary = review(parse(args.report.read_bytes()))
        print(json.dumps(summary, indent=2))
        return int(bool(summary["failed_drills"]))
    except (ValueError, OSError, OverflowError, RecursionError):
        print("Review incomplete. Check the market report or owner summary.")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
