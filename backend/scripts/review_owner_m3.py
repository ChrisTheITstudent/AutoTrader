"""Recheck a current Windows M3 summary offline without importing private journals."""

import argparse
import json
import math
import re
from pathlib import Path

from scripts.acceptance import AUD_VENUES, assess
from scripts.owner_m3 import validate_paper
from scripts.review_drills import check_market_drills
from scripts.review_evidence import FIELDS, Row, counts, delta, parse, require, verify_quotes

# The archived #46 owner check predates the restore and first-loss fields.
LEGACY_OWNER_REVISION = "d48a23c8c6f386a4a5a23d178f4a3a3e30419adc"


def integer(value: object) -> int:
    if type(value) is not int or value < 0:
        raise ValueError("Invalid count")
    return value


def check_windows(journal: Row, market: Row, totals: Row) -> None:
    """Reconcile all checkpoint deltas and the separately timed AUD bins."""
    require(journal["system"] == market["system"])
    require(integer(journal["seconds"]) == market["requested_seconds"])
    require(integer(journal["polls"]) == totals["polls"])
    require(journal["reported_operational_pass"] is True)
    windows = journal["windows"]
    require(isinstance(windows, list) and len(windows) == 6)
    cumulative = dict.fromkeys((*FIELDS, "polls"), 0)
    elapsed_polls = elapsed_trade = elapsed_aud = updates = 0
    for i, (window, bucket) in enumerate(
        zip(windows, market["aud_five_minute_windows"], strict=True), 1
    ):
        require(integer(window["ending_minute"]) == 5 * i)
        values = {key: integer(window[key]) for key in cumulative}
        # The first update count includes warmup and is deliberately withheld.
        if i == 1:
            require(window["updates"] is None)
        observed = 0 if i == 1 else integer(window["updates"])
        updates += observed
        delta({**values, "updates": observed}, {})
        n = values["polls"]
        require(window["quote_above_95"] is (values["quote_usable"] * 100 > n * 95))
        require(window["trade_at_least_95"] is (values["aud_trade"] * 100 >= n * 95))
        for key, value in values.items():
            cumulative[key] += value
        elapsed_polls += bucket["polls"]
        elapsed_trade += bucket["trade"]
        elapsed_aud += bucket["trade"] + bucket["midpoint"]
        # A checkpoint includes the observation that opens the next elapsed bin.
        # At the end both partitions include exactly the same observations.
        extra = int(i < 6)
        require(cumulative["polls"] == elapsed_polls + extra)
        require(0 <= cumulative["aud_trade"] - elapsed_trade <= cumulative["aud"] - elapsed_aud)
        require(cumulative["aud"] - elapsed_aud <= extra)
    require(all(value == totals[key] for key, value in cumulative.items()))
    require(updates <= totals["updates"])


def check_flags(market: Row, windows: list[Row]) -> list[str]:
    gaps = market["aud_evidence"]
    conflicts = integer(market["aud_disagreement_polls"])
    require(conflicts == gaps["outcomes"].get("disagreement", 0))
    require(conflicts == sum(integer(n) for n in market["aud_conflict_counts"].values()))
    health = market["healthy_polls"]
    quotes = market["kraken_quote_evidence"]
    vetoes = quotes["fresh_but_vetoed"] + quotes["overlap"]["backup_only_vetoed"]
    # Conflicting trades can also occur while neither quote is fresh.
    require(vetoes <= conflicts <= market["polls"] - max(health["aud"], health["quote_usable"]))
    require(type(gaps["gap_open"]) is bool)
    absent = market["polls"] - market["healthy_polls"]["aud_trade"]
    age_counts = gaps["gap_age_counts"]
    require(set(age_counts) == (AUD_VENUES if absent else set()))
    require(all(sum(integer(n) for n in ages.values()) == absent for ages in age_counts.values()))
    require(int(bool(absent)) <= integer(gaps["trade_gap_count"]) <= absent)
    require(absent or not gaps["gap_open"])
    flags = []
    if conflicts:
        flags.append("aud_provider_disagreement")
    if gaps["gap_open"]:
        flags.append("aud_gap_open_at_end")
    if market["healthy_polls"]["aud_trade"] * 100 == 95 * market["polls"]:
        flags.append("aud_trade_at_minimum")
    if market["missed_slots"]:
        flags.append("market_missed_slots")
    if any(not w["aud_quote"] for w in windows):
        flags.append("kraken_aud_quote_absent_5m")
    return flags


def check_archives(market: Row) -> None:
    measured = integer(market["archive_sampling_end_ms"])
    start = max(integer(market["capture_start_ms"]), measured - 3_600_000)
    end = measured + integer(market["archive_drain_ms"])
    require(end // 60_000 == measured // 60_000)
    minutes = measured // 60_000 - (start + 59_999) // 60_000
    for symbol, archive in market["archive_replay"].items():
        require(archive["symbol"] == symbol)
        require(archive["start_ms"] == start and archive["end_ms"] == end)
        require(archive["expected_full_minutes"] == minutes)
        sources = archive["counts"]
        require(sum(integer(n) for n in sources.values()) == integer(archive["events"]))
        require(all(sources.get("binance_spot/" + k, 0) for k in ("trade", "depth", "quote")))
        require(sources.get("binance_spot/candle", 0) >= minutes)
        require(any(n and k.endswith("/reference") for k, n in sources.items()))


def review(owner: Row, expected: str) -> Row:
    """Check the claimed pass. A consistent summary cannot prove original file provenance."""
    require(re.fullmatch("[a-f0-9]{40}", expected) is not None and owner["commit"] == expected)
    require(owner["passed"] is True and owner["failures"] == [])
    for key in ("paper_controls_exit", "owner_runner_exit"):
        require(integer(owner[key]) == 0)
    for field in ("exits", "async_error_lines", "peak_working_set_bytes"):
        values = owner[field]
        require(isinstance(values, dict) and set(values) == {"paper", "market"})
        for value in values.values():
            require((integer(value) > 0) == (field == "peak_working_set_bytes"))

    paper, market = owner["paper"], owner["market"]
    result = paper["result"]
    balance = result["balance"]
    position = balance["positions"]["BTCUSDT"]
    require(all(type(result[k]) is int for k in ("decisions", "filled", "rejected")))
    require(all(type(paper[k]) is int for k in ("pause_after", "rollback_at")))
    require(type(paper["max_start_lag_s"]) in (int, float))
    require(all(isinstance(balance[k], str) for k in ("cash_aud", "fees_aud", "realized_aud")))
    require(all(isinstance(position[k], str) for k in ("basis_aud", "quantity")))
    require(not validate_paper(paper))
    drills = check_market_drills(market, require_details=expected != LEGACY_OWNER_REVISION)
    require(not drills["failed_drills"])
    require(not assess(market, require_timing=True))
    for value in (paper["cpu_s"], market["cpu_process_seconds"]):
        require(type(value) in (int, float) and math.isfinite(value) and value > 0)
    require(integer(paper["ledger_bytes"]) > 0)
    require(integer(market["peak_temporary_sqlite_bytes"]) > 0)
    check_archives(market)

    totals = counts(market, True)
    require("overlap" in market["kraken_quote_evidence"])
    verify_quotes(market, totals, True)
    journal = owner["journal_review"]
    check_windows(journal, market, totals)
    flags = check_flags(market, journal["windows"])
    require(flags == owner["review_flags"])

    return {
        "summary_consistent": True,
        "raw_files_replayed": False,
        "detailed_drills": drills["detailed"],
        "review_flags": flags,
        "scheduled": market["scheduled_polls"],
        "observed": totals["polls"],
        "missed": market["missed_slots"],
        "usable_quotes": totals["quote_usable"],
        "kraken_fresh": totals["aud_quote"],
        "kraken_selected": totals["quote_primary"],
        "backup_selected": totals["quote_backup"],
        "aligned_trades": totals["aud_trade"],
        "weak_trade_bins": [
            {"ending_minute": 5 * i, "trades": b["trade"], "polls": b["polls"]}
            for i, b in enumerate(market["aud_five_minute_windows"], 1)
            if 100 * b["trade"] < 95 * b["polls"]
        ],
        "weak_quote_checkpoints": [
            w["ending_minute"] for w in journal["windows"] if not w["quote_above_95"]
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("summary", type=Path)
    parser.add_argument("--commit", required=True)
    args = parser.parse_args()
    try:
        with args.summary.open("rb") as stream:
            data = stream.read(2_000_001)
        require(len(data) <= 2_000_000)
        summary = review(parse(data), args.commit)
    except (
        OSError,
        ValueError,
        ArithmeticError,
        AttributeError,
        IndexError,
        KeyError,
        TypeError,
        RecursionError,
    ):
        print("Could not confirm a pass. Check the expected revision and original owner files.")
        return 1
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
