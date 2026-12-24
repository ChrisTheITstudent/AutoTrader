"""Read a single completed M2 journal and optionally cross-check its Windows report."""

import argparse
import json
import re
from pathlib import Path
from typing import Any

from scripts.acceptance import REQUIRED, assess
from scripts.sampling_evidence import verify_checkpoint, verify_schedule

Row = dict[str, Any]
FIELDS = (
    "quote_primary",
    "quote_backup",
    "quote_usable",
    *REQUIRED,
    "aud_quote",
    "book_fresh",
)


def require(condition: bool) -> None:
    if not condition:
        raise ValueError("Inconsistent evidence")


def unique(pairs: list[tuple[str, Any]]) -> Row:
    row = dict(pairs)
    require(len(row) == len(pairs))
    return row


def parse(line: bytes) -> Row:
    row = json.loads(line, object_pairs_hook=unique)
    require(isinstance(row, dict))
    json.dumps(row, allow_nan=False)
    return dict(row)


def counts(row: Row, final: bool) -> Row:
    values = {key: row["healthy_polls"][key] for key in FIELDS}
    values["polls"] = row["aud_evidence"]["polls"]
    if final:
        require(type(row["polls"]) is int and row["polls"] == values["polls"])
    values["updates"] = row["kraken_detection" if final else "detection"]["updates"]
    require(all(type(v) is int and v >= 0 for v in values.values()))
    # Stream counts are a rolling buffer. Never interpret saturation as a quiet interval.
    require(values["updates"] < 4096)
    return values


def delta(current: Row, previous: Row) -> Row:
    diff = {key: v - previous.get(key, 0) for key, v in current.items()}
    n = diff["polls"]
    require(n > 0 and diff["updates"] >= 0 and all(0 <= diff[k] <= n for k in FIELDS))
    require(diff["quote_primary"] + diff["quote_backup"] == diff["quote_usable"])
    require(diff["quote_primary"] <= diff["aud_quote"])
    require(diff["quote_backup"] <= min(diff["book_fresh"], n - diff["aud_quote"]))
    return diff


def verify_overlap(evidence: Row, current: Row) -> None:
    """Partition every unavailable quote into absence or a veto, exactly once."""
    data = evidence["overlap"]
    returns = data["first_return"]
    require(isinstance(returns, dict))
    require(set(returns) <= {"kraken_spot", "independent_reserve", "vetoed"})
    for key in (
        "backup_only_vetoed", "neither_fresh", "trade_aligned_during_absence",
        "backup_read_timeout_during_absence", "sequences", "longest_polls",
        "trailing_polls", "interrupted",
    ):
        require(type(data[key]) is int and data[key] >= 0)
    require(all(type(n) is int and n > 0 for n in returns.values()))
    absent = data["neither_fresh"]
    vetoes = data["backup_only_vetoed"] + evidence["fresh_but_vetoed"]
    require(current["polls"] == current["quote_usable"] + vetoes + absent)
    require(data["backup_only_vetoed"] + current["quote_backup"] <= current["book_fresh"])
    require(absent <= current["polls"] - current["book_fresh"])
    require(data["trade_aligned_during_absence"] <= min(absent, current["aud_trade"]))
    require(data["backup_read_timeout_during_absence"] <= absent)
    require(data["trailing_polls"] <= data["longest_polls"] <= absent)
    require(bool(absent) == bool(data["longest_polls"]) == bool(data["sequences"]))
    closed = sum(returns.values()) + data["interrupted"]
    require(closed + int(data["trailing_polls"] > 0) == data["sequences"] <= absent)


def verify_quotes(row: Row, current: Row, final: bool) -> None:
    """Cross-check instrumentation against the separate poll and retry counts."""
    evidence = row["kraken_quote_evidence"]
    meta = row["final_quality_counters"] if final else row
    diag = meta["quote_diagnostics"]
    retry = meta["quote_recovery"]["retries"]
    causes = diag["retry_causes"]
    misses = evidence["misses_by_state"]
    require(isinstance(misses, dict) and isinstance(causes, dict))
    require(all(type(n) is int and n >= 0 for n in (*misses.values(), *causes.values(), retry)))
    for key in (
        "polls", "instrumented_polls", "fresh", "fresh_but_vetoed", "backup_selected",
        "gap_sequences", "longest_gap_polls", "trailing_gap_polls",
        "misses_with_fresh_sampled_out_frame",
    ):
        require(type(evidence[key]) is int and evidence[key] >= 0)
    missing = sum(misses.values())
    require(evidence["trailing_gap_polls"] <= evidence["longest_gap_polls"] <= missing)
    require(evidence["gap_sequences"] <= missing)
    require(bool(missing) == bool(evidence["gap_sequences"]) == bool(evidence["longest_gap_polls"]))
    require(sum(causes.values()) == retry)
    require(evidence["polls"] == evidence["instrumented_polls"] == current["polls"])
    require(evidence["fresh"] == current["aud_quote"] == current["polls"] - sum(misses.values()))
    require(evidence["fresh_but_vetoed"] == current["aud_quote"] - current["quote_primary"])
    require(evidence["backup_selected"] == current["quote_backup"])
    require(0 <= evidence["misses_with_fresh_sampled_out_frame"] <= sum(misses.values()))
    if "overlap" in evidence:
        verify_overlap(evidence, current)


def review(rows: list[Row]) -> Row:
    require(rows[0]["stage"] == "start" and rows[-1]["stage"] == "final")
    start = rows[0]["evidence"]
    report = rows[-1]["evidence"]
    seconds = report["requested_seconds"]
    require(type(seconds) is int and seconds in (1800, 3600))
    require(start["requested_seconds"] == seconds and start["system"] == report["system"])
    require(type(report["elapsed_seconds"]) in (int, float))
    require(seconds <= report["elapsed_seconds"] < seconds + 60)
    verify_schedule(report)
    require(len(rows) == seconds // 60 + 1)
    require(type(report["operational_passed"]) is bool)
    previous: Row = {}
    skipped = 0
    checkpoint: Row = {}
    windows = []
    for minute, record in enumerate(rows[1:], 1):
        final = minute == seconds // 60
        require(record["stage"] == ("final" if final else "partial"))
        require(record["recorded_ns"] > rows[minute - 1]["recorded_ns"])
        row = record["evidence"]
        current = counts(row, final)
        if not final:
            require(type(row["elapsed_ms"]) is int)
            require(minute * 60000 <= row["elapsed_ms"] < (minute + 1) * 60000)
            skipped = verify_checkpoint(row, report, current["polls"], skipped)
        require(("kraken_quote_evidence" in row) == ("kraken_quote_evidence" in report))
        if "kraken_quote_evidence" in row:
            require(("overlap" in row["kraken_quote_evidence"]) ==
                    ("overlap" in report["kraken_quote_evidence"]))
            verify_quotes(row, current, final)
        delta(current, previous)
        previous = current
        if minute % 5 == 0:
            window = delta(current, checkpoint)
            checkpoint = current
            n = window["polls"]
            if minute == 5:
                # Detection starts at warmup but health polling starts after it.
                window["updates"] = None
            windows.append(
                {
                    "ending_minute": minute,
                    **window,
                    "quote_above_95": window["quote_usable"] * 100 > 95 * n,
                    "trade_at_least_95": window["aud_trade"] * 100 >= 95 * n,
                }
            )
    if report["operational_passed"]:
        n = previous["polls"]
        require(95 * seconds <= n * 200 <= 100 * seconds)
        require(previous["quote_usable"] * 100 > 95 * n)
        require(all(previous[k] * 100 >= 95 * n for k in REQUIRED))
        require(
            all(
                report[k] is True
                for k in (
                    "passed",
                    "drills_passed",
                    "trade_only_aud_gate_passed",
                    "quote_gate_passed",
                    "sampling_coverage_passed",
                    "archive_quality_passed",
                    "warmup_passed",
                )
            )
        )
    require(
        all(
            report[k] is False
            for k in ("paper_execution_enabled", "live_execution_enabled", "learning_enabled")
        )
    )
    return {
        "system": report["system"],
        "seconds": seconds,
        "polls": report["polls"],
        "reported_operational_pass": report["operational_passed"] is True,
        "windows": windows,
    }


def owner_failures(owner: Row, report: Row, commit: str) -> list[str]:
    require(re.fullmatch("[0-9a-f]{40}", commit) is not None and owner["commit"] == commit)
    require(json.dumps(owner["evidence"], sort_keys=True) == json.dumps(report, sort_keys=True))
    failures = assess(report)
    if owner["owner_check_passed"] is not True or owner["failures"] != []:
        failures.append("owner_runner")
    return failures


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("journal", type=Path)
    parser.add_argument("--owner", type=Path)
    parser.add_argument("--commit")
    args = parser.parse_args()
    if (args.owner is None) != (args.commit is None):
        parser.error("Provide both --owner and --commit")
    try:
        require(args.journal.stat().st_size <= 8_000_000)
        rows = [parse(line) for line in args.journal.read_bytes().splitlines()]
        summary = review(rows)
        if args.owner is not None:
            require(args.owner.stat().st_size <= 2_000_000)
            failures = owner_failures(
                parse(args.owner.read_bytes()), rows[-1]["evidence"], args.commit
            )
            summary["owner_failures"] = failures
        print(json.dumps(summary, indent=2))
        return int(not summary["reported_operational_pass"] or bool(summary.get("owner_failures")))
    except (ValueError, TypeError, IndexError, KeyError, OSError, OverflowError, RecursionError):
        print("Review incomplete. Check the journal, report and expected commit.")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
