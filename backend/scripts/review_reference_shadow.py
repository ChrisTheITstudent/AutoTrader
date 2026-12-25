"""Offline comparison of sampled public trades. No fallback decisions or order simulation."""

import argparse
import json
from collections import Counter
from decimal import Decimal
from itertools import combinations
from pathlib import Path
from typing import Any

from app.market_data.models import FeedError, integer
from app.market_data.reference_models import (
    MAX_COMPARISON_SKEW_MS,
    SECONDARY_RECEIPT_MS,
    SECONDARY_STALE_MS,
    deviation_bps,
)
from scripts.reference_shadow import STEP_MS, SYMBOLS, VENUES, WARMUP_MS, Trade
from scripts.review_evidence import parse, require

Row = dict[str, Any]
Snapshot = dict[tuple[str, str], Trade]
MAX_BYTES = 4 * 1024 * 1024


def recent(trade: Trade, at: int) -> bool:
    limit = 15_000 if trade.venue == "binance" else SECONDARY_STALE_MS
    receipt = 15_000 if trade.venue == "binance" else SECONDARY_RECEIPT_MS
    return 0 <= at - trade.trade_ms <= limit and 0 <= at - trade.received_ms <= receipt


def score(rows: Snapshot, symbol: str, at: int, counts: Counter[str]) -> str:
    """Require contemporaneous primary support. Any observed fresh disagreement vetoes."""
    seen = {v: rows[v, symbol] for v in VENUES if (v, symbol) in rows}
    fresh = {v: row for v, row in seen.items() if recent(row, at)}
    counts.update(f"{v}_recent" for v in fresh)
    for a, b in combinations(fresh.values(), 2):
        lo, hi = sorted((a.price, b.price), key=Decimal)
        if deviation_bps(lo, hi) > 100:
            return "price_conflict"
    primary = fresh.get("binance")
    if not primary:
        return "primary_missing_or_old"
    if any(abs(a.trade_ms - b.trade_ms) > MAX_COMPARISON_SKEW_MS
           for a, b in combinations(fresh.values(), 2)):
        return "time_skew"
    if "gate" in fresh and "okx" in fresh:
        return "both_match"
    if "gate" in fresh:
        return "gate_only_match"
    if "okx" in fresh:
        return "okx_only_match"
    return "neither_recent"


def snapshot(items: list[Row], previous: Snapshot, wall: int, at: int) -> Snapshot:
    require(isinstance(items, list) and len(items) <= len(VENUES) * len(SYMBOLS))
    rows: Snapshot = {}
    for item in items:
        require(isinstance(item, dict))
        row = Trade(**item)
        key = row.venue, row.symbol
        require(key not in rows and wall <= row.received_ms <= at)
        old = previous.get(key)
        if old is not None and row != old:
            require(row.trade_id > old.trade_id and row.trade_ms >= old.trade_ms)
            require(row.received_ms >= old.received_ms)
        rows[key] = row
    require(previous.keys() <= rows.keys())
    return rows


def check_record(record: Row, stage: str) -> Row:
    require(set(record) == {"stage", "recorded_ns", "evidence"} and record["stage"] == stage)
    require(type(record["recorded_ns"]) is int and isinstance(record["evidence"], dict))
    return dict(record["evidence"])


def compare(records: list[Row]) -> Row:
    require(32 <= len(records) <= 902)
    head = check_record(records[0], "start")
    require(set(head) == {"version", "seconds", "wall_ms"})
    require(integer(head["version"]) in (1, 2))
    wall, seconds = integer(head["wall_ms"]), integer(head["seconds"])
    require(60 <= seconds <= 1800 and seconds % 2 == 0 and len(records) == seconds // 2 + 2)
    require(wall <= records[0]["recorded_ns"] // 1_000_000 < wall + WARMUP_MS)
    recent_counts: dict[str, Counter[str]] = {s: Counter() for s in SYMBOLS}
    matches: dict[str, Counter[str]] = {s: Counter() for s in SYMBOLS}
    longest = dict.fromkeys(SYMBOLS, 0)
    current = longest.copy()
    previous: Snapshot = {}
    last = wall
    for slot, record in enumerate(records[1:]):
        final = slot == seconds // 2
        sample = check_record(record, "complete" if final else "sample")
        keys = {"slots"} if final else {"slot", "trades"}
        require(set(sample) == keys | {"elapsed_ms", "at_ms"})
        require(integer(sample["slots" if final else "slot"]) == slot)
        elapsed, at = integer(sample["elapsed_ms"]), integer(sample["at_ms"])
        target = WARMUP_MS + slot * STEP_MS
        require(target <= elapsed < target + STEP_MS and abs(at - wall - elapsed) <= 500)
        require(at > last and records[slot]["recorded_ns"] <= at * 1_000_000 + 999_999)
        require(at <= record["recorded_ns"] // 1_000_000 <= at + (15_000 if final else STEP_MS))
        require(records[slot]["recorded_ns"] <= record["recorded_ns"])
        if final:
            break
        current_rows = snapshot(sample["trades"], previous, wall, at)
        if slot:
            for key, row in current_rows.items():
                if previous.get(key) != row:
                    require(row.received_ms >= last)
        previous = current_rows
        for symbol in SYMBOLS:
            result = score(previous, symbol, at, recent_counts[symbol])
            matches[symbol][result] += 1
            current[symbol] = current[symbol] + 1 if result == "gate_only_match" else 0
            longest[symbol] = max(longest[symbol], current[symbol])
        last = at
    require(len(previous) == len(SYMBOLS) * len(VENUES))
    return {
        "observation_only": True, "capture_version": head["version"],
        "seconds": seconds, "slots": seconds // 2,
        "recent_counts": recent_counts, "comparisons": matches, "longest_gate_only_slots": longest,
    }


def review(path: Path) -> Row:
    with path.open("rb") as file:
        raw = file.read(MAX_BYTES + 1)
    require(len(raw) <= MAX_BYTES and raw.endswith(b"\n") and raw.count(b"\n") <= 902)
    return compare([parse(line) for line in raw.splitlines()])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("journal", type=Path)
    try:
        print(json.dumps(review(parser.parse_args().journal), sort_keys=True, indent=2))
    except (OSError, FeedError, ValueError, KeyError, TypeError, RecursionError):
        raise SystemExit("Invalid or incomplete reference observation") from None
