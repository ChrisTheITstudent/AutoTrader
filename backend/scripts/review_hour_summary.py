"""Check the internal consistency of a claimed developer-hour pass, offline only."""

import argparse
import json
import re
from pathlib import Path

from app.market_data.reference_models import BACKUP_SOURCES
from scripts.acceptance import AUD_VENUES, SYMBOLS
from scripts.extended_review import POLLS, SECONDS
from scripts.reference_drill import OUTAGE_MS, PERIOD_MS
from scripts.review_evidence import Row, parse, require
from scripts.review_owner_m3 import integer

PERIODS = SECONDS * 1000 // PERIOD_MS
SAMPLES = POLLS // PERIODS
MIN_QUOTES = POLLS * 95 // 100 + 1
# At least 59 full minutes, three other primary feeds, a reference,
# both AUD quote sources and a trade event from each backup AUD venue.
MIN_EVENTS = SECONDS // 60 - 1 + 3 + 1 + 2 + len(AUD_VENUES - {"kraken_spot"})


def fields(data: Row, names: str) -> None:
    require(isinstance(data, dict) and data.keys() == set(names.split()))


def references(data: Row) -> Row:
    fields(data, "symbols any_symbol_without_backup_polls")
    symbols = data["symbols"]
    require(isinstance(symbols, dict) and symbols.keys() == SYMBOLS)
    missing = []
    for row in symbols.values():
        fields(row, "no_backup_polls both_eligible_polls only_eligible_polls "
               "drill_fallback_polls drill_unavailable_polls failed_periods")
        require(row["failed_periods"] == [] and integer(row["drill_unavailable_polls"]) == 0)
        neither, both = integer(row["no_backup_polls"]), integer(row["both_eligible_polls"])
        missing.append(neither)
        for key in ("only_eligible_polls", "drill_fallback_polls"):
            fields(row[key], " ".join(BACKUP_SOURCES))
        single = sum(integer(v) for v in row["only_eligible_polls"].values())
        require(neither + both + single == POLLS)
        # The simulated policy has its own agreement history. Its choices
        # need not match the service's per-venue eligibility counters.
        routes = sum(integer(v) for v in row["drill_fallback_polls"].values())
        require(PERIODS * 3 <= routes <= PERIODS * (OUTAGE_MS // 2000))
    union = integer(data["any_symbol_without_backup_polls"])
    require(max(missing) <= union <= sum(missing))
    require((POLLS - union) * 100 >= 95 * POLLS)
    return data


def windows(rows: list[Row], quotes: int, trades: int, aligned: int) -> Row:
    require(isinstance(rows, list) and len(rows) == PERIODS)
    q, t = [], []
    for period, row in enumerate(rows, 1):
        fields(row, "period usable_quotes aligned_trades")
        require(integer(row["period"]) == period)
        q.append(integer(row["usable_quotes"]))
        t.append(integer(row["aligned_trades"]))
    require(max(q + t) <= SAMPLES and sum(q) == quotes and sum(t) == trades)
    # In each period, trades in excess of usable quotes must fall in
    # a joint absence. A fresh-quote veto excludes an aligned trade.
    minimum = sum(max(0, b - a) for a, b in zip(q, t, strict=True))
    maximum = sum(min(SAMPLES - a, b) for a, b in zip(q, t, strict=True))
    require(minimum <= aligned <= maximum)
    return {
        "weak_quote_periods": [i for i, n in enumerate(q, 1) if n * 100 <= SAMPLES * 95],
        "weak_trade_periods": [i for i, n in enumerate(t, 1) if n * 100 < SAMPLES * 95],
        "lowest_quotes_in_five_minutes": min(q),
        "lowest_trades_in_five_minutes": min(t),
    }


def aud_checks(e: Row, aud: Row) -> Row:
    fields(aud, "usable_both_fresh usable_only_fresh quote_margin_polls fresh_quote_vetoes "
           "neither_fresh aligned_trade_during_absence longest_joint_gap_polls "
           "trailing_joint_gap_polls trade_gap_open five_minute_windows")
    quotes, trades = integer(e["quote_usable"]), integer(e["aud_trade"])
    require(MIN_QUOTES <= quotes <= POLLS and 95 * POLLS <= 100 * trades <= 100 * POLLS)
    margin = integer(aud["quote_margin_polls"])
    require(margin == quotes - MIN_QUOTES)
    primary, backup = integer(e["quote_primary"]), integer(e["quote_backup"])
    require(primary + backup == quotes)
    only = aud["usable_only_fresh"]
    fields(only, "kraken_spot independent_reserve")
    require(primary == integer(only["kraken_spot"]) + integer(aud["usable_both_fresh"]))
    # The recorded fault test needs a target after three supported polls.
    require(aud["usable_both_fresh"] >= 3)
    require(backup == integer(only["independent_reserve"]))
    vetoed, absent = integer(aud["fresh_quote_vetoes"]), integer(aud["neither_fresh"])
    require(quotes + vetoed + absent == POLLS)
    require(primary <= integer(e["kraken_fresh"]) <= primary + vetoed)
    conflicts = integer(e["disagreements"])
    require(vetoed <= conflicts <= POLLS - max(quotes, trades))
    aligned = integer(aud["aligned_trade_during_absence"])
    require(aligned <= min(trades, absent) and conflicts - vetoed <= absent - aligned)
    longest = integer(aud["longest_joint_gap_polls"])
    trailing = integer(aud["trailing_joint_gap_polls"])
    require(trailing <= longest <= absent and bool(longest) == bool(absent))
    if trailing < longest:
        require(trailing + longest <= absent)
    rows = aud["five_minute_windows"]
    result = windows(rows, quotes, trades, aligned)
    # With the quote gate met, even the longest gap is shorter than a period.
    missing = [SAMPLES - row["usable_quotes"] for row in rows]
    require(longest <= max(sum(missing[i:i+2]) for i in range(PERIODS - 1)))
    require(trailing + rows[-1]["usable_quotes"] <= SAMPLES)
    require(type(aud["trade_gap_open"]) is bool)
    require(rows[-1]["aligned_trades"] < SAMPLES if aud["trade_gap_open"]
            else rows[-1]["aligned_trades"] > 0)
    flags = e["review_flags"]
    require(isinstance(flags, list) and len(flags) == len(set(flags)))
    expected = {
        "aud_provider_disagreement": conflicts > 0,
        "aud_gap_open_at_end": aud["trade_gap_open"],
        "aud_trade_at_minimum": trades * 100 == 95 * POLLS,
    }
    # Kraken's individual minute checkpoints are private and cannot be reconstructed.
    require(set(flags) <= set(expected) | {"kraken_aud_quote_absent_5m"})
    require(all((name in flags) == present for name, present in expected.items()))
    if "kraken_aud_quote_absent_5m" in flags:
        require(POLLS - e["kraken_fresh"] >= SAMPLES - 1)
    else:
        require(e["kraken_fresh"] >= PERIODS)
    return result | {
        "usable_quotes": quotes, "aligned_trades": trades, "quote_margin_polls": margin,
        "backup_quotes": backup, "joint_quote_misses": absent, "trailing_joint_misses": trailing,
        "disagreements": conflicts, "review_flags": flags,
    }


def review(summary: Row, expected: str) -> Row:
    """A consistent claim is still subject to evidence and owner review."""
    try:
        fields(summary, "commit stage passed exit_code evidence")
        require(re.fullmatch("[0-9a-f]{40}", expected) is not None)
        require(summary["commit"] == expected)
        require(summary["stage"] == "complete" and summary["passed"] is True)
        e = summary["evidence"]
        fields(e, "passed failures review_flags exit_code async_error_lines seconds scheduled "
               "polls missed_slots drills failed_drills kraken_fresh quote_usable quote_primary "
               "quote_backup aud_trade disagreements archive_events exposure fault_checks_passed")
        require(e["passed"] is True and e["failures"] == [] and e["fault_checks_passed"] is True)
        require(integer(summary["exit_code"]) == integer(e["exit_code"]) == 0)
        require(integer(e["seconds"]) == SECONDS)
        require(integer(e["scheduled"]) == integer(e["polls"]) == POLLS)
        require(integer(e["drills"]) == PERIODS * len(SYMBOLS))
        for key in ("failed_drills", "missed_slots", "async_error_lines"):
            require(integer(e[key]) == 0)
        exposure = e["exposure"]
        fields(exposure, "reference aud missing_aud_venue_events")
        events = e["archive_events"]
        require(isinstance(events, dict) and events.keys() == SYMBOLS)
        require(all(integer(n) >= MIN_EVENTS for n in events.values()))
        require(exposure["missing_aud_venue_events"] == {s: [] for s in SYMBOLS})
        return {
            "status": "consistent_claim",
            "reference": references(exposure["reference"]),
            **aud_checks(e, exposure["aud"]),
        }
    except (KeyError, TypeError, ValueError, AttributeError, ArithmeticError, RecursionError):
        raise ValueError("Cannot corroborate a completed hour from this summary") from None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("summary", type=Path)
    parser.add_argument("commit")
    args = parser.parse_args()
    try:
        require(args.summary.is_file())
        with args.summary.open("rb") as stream:
            data = stream.read(65537)
        require(len(data) <= 65536)
        result = review(parse(data), args.commit)
    except (ValueError, OSError, OverflowError, RecursionError):
        print("Unable to confirm a reported pass. Keep the original files for local review.")
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
