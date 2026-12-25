"""Inspect a stopped developer hour offline. No acceptance verdict or resumption."""

import argparse
import json
import re
from collections.abc import Iterator
from pathlib import Path

from app.market_data.models import FeedError
from scripts import review_evidence
from scripts.aud_evidence import AudEvidence
from scripts.extended_review import POLLS, SECONDS, _digest
from scripts.liquidity_shadow import compare, records
from scripts.quote_evidence import QuoteEvidence
from scripts.review_evidence import Row, counts, delta, parse, require, verify_quotes
from scripts.review_owner_m3 import integer
from scripts.review_quote_gaps import read
from scripts.sampling_evidence import verify_checkpoint


def _inspect(folder: Path) -> Row:
    (market,) = folder.glob("soak-*.jsonl")
    (shadow,) = (folder / "shadow").glob("soak-*.jsonl")
    exit_file = folder / "market.exit"
    limits = {market: 8_000_000, shadow: (POLLS + 2) * 65536}
    if exit_file.exists():
        limits[exit_file] = 12
    before = {p: _digest(p, n) for p, n in limits.items()}
    if exit_file in limits:
        require(re.fullmatch(rb"-?[1-9][0-9]{0,9}", exit_file.read_bytes()) is not None)

    raw = market.read_bytes()
    require(raw.endswith(b"\n") and 1 <= raw.count(b"\n") <= 61)
    rows = [parse(line) for line in raw.splitlines()]
    start = rows[0]
    require(start["stage"] == "start")
    require(integer(start["evidence"]["requested_seconds"]) == SECONDS)
    final = rows[-1]["stage"] == "final"
    if final:
        # A stop can occur between the two final writes.
        review_evidence.review(rows)
    points: dict[int, Row] = {}
    previous: Row = {}
    checkpoint = None
    missed = 0
    stamp = integer(start["recorded_ns"])
    for minute, row in enumerate(rows[1:], 1):
        require(integer(row["recorded_ns"]) > stamp)
        stamp = row["recorded_ns"]
        last = final and minute == 60
        data = row["evidence"]
        current = counts(data, last)
        delta(current, previous)
        verify_quotes(data, current, last)
        previous = current
        n = current["polls"]
        points[n] = row
        if not last:
            require(row["stage"] == "partial" and minute < 60)
            require(integer(data["elapsed_ms"]) // 60000 == minute)
            missed = verify_checkpoint(data, {"missed_slots": POLLS - n}, n, missed)
            checkpoint = {
                "minute": minute, "polls": n, "missed_slots": missed,
                "quote_usable": current["quote_usable"], "aud_trade": current["aud_trade"],
            }

    def observe() -> Iterator[Row]:
        quotes, trades = QuoteEvidence(), AudEvidence()
        sample = None
        aligned = usable = 0
        last_stamp = integer(start["recorded_ns"])
        for i, record in enumerate(records(shadow)):
            # Only the header and up to 1,800 polls belong to an unfinished shadow.
            require(i <= POLLS)
            when = integer(record["recorded_ns"])
            require(when >= last_stamp if i == 0 else when > last_stamp)
            last_stamp = when
            if i == 0:
                require(integer(record["evidence"]["seconds"]) == SECONDS)
            else:
                # A shadow final implies both finals, outside this tool's scope.
                require(record["stage"] == "poll")
                entry = record["evidence"]
                aud, slot = entry["aud"], integer(entry["slot"])
                require(integer(aud["observed_ms"]) <= when // 1_000_000)
                sample = read(slot, aud, sample)
                quotes.sample(aud, slot)
                trades.sample(aud, entry["trade"], aud["observed_ms"])
                aligned += int(entry["trade"])
                usable += int(aud["quote_usable"])
                if point := points.pop(i, None):
                    data = point["evidence"]
                    require(when <= point["recorded_ns"] and slot + 1 == i + data["missed_slots"])
                    last_stamp = point["recorded_ns"]
                    require(quotes.report() == data["kraken_quote_evidence"])
                    require(usable == data["healthy_polls"]["quote_usable"])
                    require(aligned == data["healthy_polls"]["aud_trade"])
                    # The collector times gaps after reading the separate reference feed.
                    expected = dict(data["aud_evidence"])
                    actual = trades.report()
                    integer(expected.pop("longest_observed_gap_span_ms"))
                    del actual["longest_observed_gap_span_ms"]
                    require(actual == expected)
            yield record

    observed = compare(observe())
    require(observed["scheduled"] == POLLS and not points)
    require(not final or observed["polls"] == previous["polls"])
    require(exit_file.exists() == (exit_file in limits))
    require(all(_digest(p, n) == before[p] for p, n in limits.items()))
    return {
        "status": "incomplete", "last_checkpoint": checkpoint, "shadow_polls": observed["polls"],
        "market_final": final, "shadow_final": False, "exit_recorded": exit_file in limits,
    }


def review(folder: Path) -> Row:
    try:
        return _inspect(folder)
    except (OSError, ValueError, FeedError, KeyError, TypeError, AttributeError, IndexError,
            ArithmeticError, RecursionError):
        raise ValueError("Expected one interrupted hour with consistent journals") from None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    try:
        result = review(parser.parse_args().folder)
    except ValueError:
        print("Cannot reconcile an interrupted hour. Keep private files for review.")
        return 2
    print(json.dumps(result, indent=2))
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
