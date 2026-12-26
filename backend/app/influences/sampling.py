"""Compare fixed schedules over the same invented tape. No scheduler or trading hooks."""

import hashlib
import json
from collections import Counter
from dataclasses import asdict
from typing import Any

from app.influences.audit import audit
from app.influences.fixture import GAP_AT, SECONDS, START, Scenario, segments
from app.influences.registry import (
    CATALOGUE,
    DEFAULT,
    SYMBOLS,
    Definition,
    check_digest,
    encode,
)
from app.influences.replay import evaluate
from app.market_data import archive

Row = dict[str, Any]
# Keys are (symbol, stream). Values map original event IDs to availability offsets.
Clocks = dict[tuple[str, str], dict[int, int]]
_MAX_BYTES = 1024 * 1024
_FORMAT = "autotrader.influences.sampling.v1"


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _inventory(tape: tuple[bytes, ...]) -> tuple[Clocks, list[Row]]:
    clocks: Clocks = {}
    for raw in tape:
        for event in archive.replay(raw):
            stream = event["kind"]
            data = event["data"]
            identifier = data["trade_id" if stream == "trade" else "update_id"]
            clock = clocks.setdefault((data["symbol"], stream), {})
            if identifier in clock:
                raise ValueError("duplicate synthetic source event")
            clock[identifier] = event["available_ms"] - START

    inventory = []
    for (symbol, stream), clock in sorted(clocks.items()):
        inventory.append({
            "symbol": symbol, "stream": stream, "expected": SECONDS,
            "missing_ids": sorted(set(range(SECONDS)) - clock.keys()),
            "received_ids": sorted(clock),
        })
    return clocks, inventory


def _recovery(
    samples: list[Row], spec: Definition, clock: dict[int, int], scenario: Scenario,
) -> Row:
    """Separate continued use of old inputs from recovery on a complete, new window."""
    if GAP_AT in clock:
        return {"status": "unaffected"}
    resume = GAP_AT + scenario.gap_seconds
    returned = sorted(i for i in clock if i >= resume)
    # Strict availability. Even the sample at the exact receipt time is too early.
    ready = clock[returned[spec.count - 1]] + 1 if len(returned) >= spec.count else None
    after = [r for r in samples if r["at_ms"] > START + GAP_AT * 1000]
    held = [r for r in after if r["value"] is not None and r["refs"][-1]["id"] < GAP_AT]
    withheld = [r for r in after if r["value"] is None]
    fresh = [
        r for r in after if r["value"] is not None and r["refs"][0]["id"] >= resume
    ]
    recovered = fresh[0]["at_ms"] - START if fresh else None
    expected = next((
        r["at_ms"] - START for r in after
        if ready is not None and r["at_ms"] - START >= ready
    ), None)
    if recovered != expected:
        raise ValueError("inconsistent synthetic recovery")
    if not returned:
        status = "no_return"
    elif ready is None:
        status = "incomplete_window"
    elif recovered is None:
        status = "no_sample"
    else:
        status = "recovered"
    return {
        "status": status,
        "last_pre_gap_sample_ms": max(
            r["at_ms"] - START for r in samples if r["at_ms"] <= START + GAP_AT * 1000
        ),
        "old_input_samples": len(held),
        "first_withheld_ms": withheld[0]["at_ms"] - START if withheld else None,
        "first_returned_event_ms": returned[0] * 1000 if returned else None,
        "first_available_ms": clock[returned[0]] if returned else None,
        "window_ready_ms": ready,
        "first_usable_sample_ms": recovered,
        "first_usable_ids": [ref["id"] for ref in fresh[0]["refs"]] if fresh else [],
    }


def _account(
    samples: list[Row], spec: Definition, clock: dict[int, int], scenario: Scenario,
) -> Row:
    used: set[int] = set()
    withheld: set[int] = set()
    reasons: Counter[str] = Counter()
    for row in samples:
        target = used if row["value"] is not None else withheld
        target.update(ref["id"] for ref in row["refs"])
        if row["reason"] is not None:
            reasons[row["reason"]] += 1
    if not (used | withheld) <= clock.keys():
        raise ValueError("unknown synthetic source event")
    return {
        "symbol": samples[0]["symbol"], "stream": spec.stream,
        "key": spec.key, "version": spec.version,
        "available": len(samples) - reasons.total(), "withheld": reasons,
        "used_ids": sorted(used), "withheld_only_ids": sorted(withheld - used),
        "unselected_ids": sorted(clock.keys() - used - withheld),
        "recovery": _recovery(samples, spec, clock, scenario),
    }


def compare(scenario: Scenario) -> bytes:
    """Build a deterministic comparison. The only input is a bounded outage description."""
    tape = segments(scenario)
    clocks, inventory = _inventory(tape)
    baseline: list[Row] = []
    runs = []
    for interval in range(1, 6):
        times = tuple(START + i * 1000 for i in range(0, SECONDS + 1, interval))
        raw = evaluate(tape, times, source="synthetic")
        rows: list[Row] = json.loads(raw)["rows"]
        audit(scenario, tape, times, rows)
        if interval == 1:
            baseline = rows
        else:
            selected = set(times)
            if rows != [r for r in baseline if r["at_ms"] in selected]:
                raise ValueError("measurements differ at common sample times")
        groups: dict[tuple[str, str, int], list[Row]] = {}
        for row in rows:
            key = row["symbol"], row["key"], row["version"]
            groups.setdefault(key, []).append(row)
        results = [
            _account(groups[symbol, spec.key, spec.version], spec,
                     clocks[symbol, spec.stream], scenario)
            for symbol in SYMBOLS for spec in CATALOGUE
        ]
        runs.append({
            "interval_seconds": interval, "times_ms": times, "measurements": len(rows),
            "report_sha256": _sha(raw), "results": results,
        })
    comparison = encode({
        "format": _FORMAT, "source": "synthetic", "start_ms": START,
        "scenario": asdict(scenario), "gap_start_second": GAP_AT,
        "registry_sha256": _sha(DEFAULT.export()), "archives": [_sha(s) for s in tape],
        "inventory": inventory, "runs": runs,
    })
    if len(comparison) > _MAX_BYTES:
        raise ValueError("sampling comparison too large")
    return comparison


def verify_comparison(raw: bytes, expected_sha256: str, scenario: Scenario) -> None:
    """Use the separately retained digest and original scenario, never a reported plan."""
    check_digest(raw, expected_sha256, _MAX_BYTES)
    if raw != compare(scenario):
        raise ValueError("sampling comparison mismatch")
