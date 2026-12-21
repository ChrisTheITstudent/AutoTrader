"""Read a single completed M2 journal and optionally cross-check its Windows report."""

import argparse
import json
import re
from pathlib import Path
from typing import Any

from scripts.acceptance import REQUIRED, assess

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


def review(rows: list[Row]) -> Row:
    require(rows[0]["stage"] == "start" and rows[-1]["stage"] == "final")
    start = rows[0]["evidence"]
    report = rows[-1]["evidence"]
    seconds = report["requested_seconds"]
    require(type(seconds) is int and seconds in (1800, 3600))
    require(start["requested_seconds"] == seconds and start["system"] == report["system"])
    require(seconds <= report["elapsed_seconds"] < seconds + 60)
    require(len(rows) == seconds // 60 + 1)
    require(type(report["operational_passed"]) is bool)
    previous: Row = {}
    checkpoint: Row = {}
    windows = []
    for minute, record in enumerate(rows[1:], 1):
        final = minute == seconds // 60
        require(record["stage"] == ("final" if final else "partial"))
        require(record["recorded_ns"] > rows[minute - 1]["recorded_ns"])
        row = record["evidence"]
        if not final:
            require(minute * 60000 <= row["elapsed_ms"] < (minute + 1) * 60000)
        current = counts(row, final)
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
