"""Offline measurements only. Complete-run provenance is separate from per-time rows."""

import hashlib
import json
from collections import Counter
from collections.abc import Iterator
from itertools import pairwise
from typing import Any

from app.influences.metrics import measure
from app.influences.registry import (
    DEFAULT,
    MAX_AGE_MS,
    MAX_TIME,
    SYMBOLS,
    Change,
    Definition,
    Registry,
    check_digest,
    definition,
    encode,
)
from app.market_data import archive
from app.market_data.models import SOURCE

Row = dict[str, Any]
HOUR_MS = 3_600_000
MAX_SEGMENTS = 64
MAX_ROWS = 25_000
MAX_REPORT = 32 * 1024 * 1024
_ID = {"depth": "update_id", "trade": "trade_id"}


def _group(
    segments: tuple[bytes, ...], times: tuple[int, ...], catalogue_size: int,
) -> dict[str, list[bytes]]:
    if (
        type(segments) is not tuple or not 0 < len(segments) <= MAX_SEGMENTS
        or any(type(s) is not bytes for s in segments)
        or sum(map(len, segments)) > archive.MAX_BYTES
    ):
        raise ValueError("invalid influence archives")
    if (
        type(times) is not tuple or not 0 < len(times) <= MAX_ROWS // catalogue_size
        or any(type(t) is not int or not 0 <= t <= MAX_TIME for t in times)
        or any(t >= u for t, u in zip(times, times[1:], strict=False))
    ):
        raise ValueError("invalid influence schedule")
    grouped: dict[str, list[bytes]] = {}
    windows: dict[str, tuple[int, int]] = {}
    count = 0
    for raw in segments:
        meta = archive.inspect(raw)
        symbol = meta["symbol"]
        start, end = meta["start_ms"], meta["end_ms"]
        count += meta["events"]
        if symbol not in SYMBOLS or count > archive.MAX_EVENTS:
            raise ValueError("unsupported influence input")
        first, expected = windows.get(symbol, (start, start))
        if start != expected:
            raise ValueError("non-contiguous influence inputs")
        windows[symbol] = first, end
        grouped.setdefault(symbol, []).append(raw)
    if len(set(windows.values())) != 1 or len(grouped) * len(times) * catalogue_size > MAX_ROWS:
        raise ValueError("incompatible influence windows")
    start, end = next(iter(windows.values()))
    if not start <= times[0] <= times[-1] < end:
        raise ValueError("sample outside archive")
    return grouped


def _events(chunks: list[bytes]) -> Iterator[Row]:
    # _group validated every complete immutable segment before the first calculation.
    last_book: tuple[int, int] | None = None
    trades: list[tuple[int, int, int, int]] = []
    for raw in chunks:
        for line in raw.splitlines()[1:-1]:
            event = json.loads(line)
            kind = event["kind"]
            if kind not in _ID:
                continue
            row = event["data"]
            if kind == "depth":
                book = row["update_id"], row["event_ms"]
                if last_book and (book[0] <= last_book[0] or book[1] < last_book[1]):
                    raise ValueError("regressing depth sequence")
                last_book = book
            else:
                trades.append((row["trade_id"], row["trade_ms"], row["first_id"], row["last_id"]))
            yield event

    # IDs can arrive out of order. Check consistency in exchange order, without
    # making the sorted future visible to any measurement. Gaps are handled per window.
    for left, right in pairwise(sorted(trades)):
        if left[0] == right[0] or left[1] > right[1] or left[3] >= right[2]:
            raise ValueError("conflicting trade sequence")


def _reference(event: Row) -> Row:
    data, kind = event["data"], event["kind"]
    return {
        "source": data["source"], "kind": kind, "id": data[_ID[kind]],
        "event_ms": data["trade_ms" if kind == "trade" else "event_ms"],
        "available_ms": event["available_ms"],
        "sha256": hashlib.sha256(archive.line(event)).hexdigest(),
    }


def _row(spec: Definition, state: Change, symbol: str, at_ms: int, window: list[Row]) -> Row:
    events = tuple(window[-spec.count:]) if state.stage == "observing" else ()
    refs = [_reference(e) for e in events]
    reason: str | None = None
    value: str | None = None
    if state.stage != "observing":
        reason = state.stage
    elif not events:
        reason = "missing"
    elif any(at_ms - r["event_ms"] > MAX_AGE_MS for r in refs):
        reason = "stale"
    elif len(events) != spec.count:
        reason = "insufficient_history"
    else:
        try:
            value = measure(spec.key, events, at_ms, version=spec.version)
        except ValueError as exc:
            if str(exc) not in ("invalid_clock", "trade_gap", "insufficient_depth", "invalid_data"):
                raise
            reason = str(exc)
    return {
        "symbol": symbol, "at_ms": at_ms, "key": spec.key, "version": spec.version,
        "stage": state.stage, "unit": spec.unit, "value": value, "reason": reason, "refs": refs,
    }


def _sample(
    symbol: str, chunks: list[bytes], times: tuple[int, ...], registry: Registry,
) -> Iterator[Row]:
    events = _events(chunks)
    pending = next(events, None)
    windows: dict[str, list[Row]] = {"depth": [], "trade": []}
    for at_ms in times:
        # Without within-millisecond publication order, even equality is too early.
        while pending is not None and pending["available_ms"] < at_ms:
            kind = pending["kind"]
            window = windows[kind]
            if kind == "depth":
                window[:] = [pending]
            else:
                # A late repair can complete a gap but cannot replace a newer price.
                window.append(pending)
                window.sort(key=lambda e: e["data"]["trade_id"])
                del window[:-3]
            pending = next(events, None)
        for spec, state in registry.at(at_ms).items():
            yield _row(spec, state, symbol, at_ms, windows[spec.stream])
    # Also audit the unobserved suffix and run the final cross-segment checks.
    for _ in events:
        pass


def _inputs(row: Row) -> tuple[str, ...]:
    return tuple(ref["sha256"] for ref in row["refs"])


def _hourly(rows: list[Row]) -> list[Row]:
    """Count requested samples only. Inactive stages are outside observed coverage."""
    hours: dict[tuple[int, str, str, int], Row] = {}
    inputs: dict[tuple[int, str, str, int], set[tuple[str, ...]]] = {}
    for row in rows:
        t = row["at_ms"]
        start = t - t % HOUR_MS
        key = start, row["symbol"], row["key"], row["version"]
        if key not in hours:
            inputs[key] = set()
            hours[key] = {
                "hour_start_ms": start, "symbol": row["symbol"], "key": row["key"],
                "version": row["version"], "first_sample_ms": t, "observing": 0,
                "available": 0, "withheld": Counter(), "inactive": Counter(),
            }
        hour = hours[key]
        hour["last_sample_ms"] = t
        if row["stage"] != "observing":
            hour["inactive"][row["stage"]] += 1
            continue
        hour["observing"] += 1
        if row["value"] is None:
            hour["withheld"][row["reason"]] += 1
        else:
            hour["available"] += 1
            # Two equal prices can come from different trades. Count evidence,
            # not distinct output values or the number of calls to the sampler.
            inputs[key].add(_inputs(row))
    for key, hour in hours.items():
        hour["distinct_input_sets"] = len(inputs[key])
        hour["repeated_samples"] = hour["available"] - len(inputs[key])
    return [hours[key] for key in sorted(hours)]


def _evidence(samples: list[Row]) -> tuple[dict[str, int], set[str]]:
    """Count overlap between distinct windows once, regardless of sampling frequency."""
    hours: dict[tuple[str, ...], set[int]] = {}
    available = 0
    for row in samples:
        if row["value"] is not None:
            available += 1
            hours.setdefault(_inputs(row), set()).add(row["at_ms"] // HOUR_MS)

    # Count membership in windows, not individual readings. This also counts
    # an earlier window that shares inputs only with a later one.
    uses = Counter(event for window in hours for event in window)
    return {
        "available": available,
        "distinct_input_sets": len(hours),
        "repeated_samples": available - len(hours),
        "distinct_events": len(uses),
        "shared_events": sum(n > 1 for n in uses.values()),
        "overlapping_input_sets": sum(any(uses[e] > 1 for e in window) for window in hours),
        "cross_hour_input_sets": sum(len(buckets) > 1 for buckets in hours.values()),
    }, set(uses)


def _summaries(rows: list[Row], version: int) -> Row:
    """Whole-run information is never available to an individual measurement."""
    groups: dict[tuple[str, str, int], list[Row]] = {}
    for row in rows:
        key = row["symbol"], row["key"], row["version"]
        groups.setdefault(key, []).append(row)
    coverage: list[Row] = []
    usage: dict[tuple[str, str], Counter[str]] = {}
    for (symbol, name, revision), samples in sorted(groups.items()):
        entry: Row = {
            "symbol": symbol, "key": name, "version": revision,
            "counts": Counter(r["reason"] or "available" for r in samples),
        }
        if version == 2:
            entry["evidence"], events = _evidence(samples)
            if events:
                stream = definition(name, revision).stream
                # One vote per formula version, even if an event occurs in many windows.
                usage.setdefault((symbol, stream), Counter()).update(events)
        coverage.append(entry)
    result: Row = {"coverage": coverage, "hourly_coverage": _hourly(rows)}
    if version == 2:
        result["source_usage"] = [
            {
                "symbol": symbol, "stream": stream, "distinct_events": len(counts),
                "multi_formula_events": sum(n > 1 for n in counts.values()),
            }
            for (symbol, stream), counts in sorted(usage.items())
        ]
    return result


def evaluate(
    segments: tuple[bytes, ...], times: tuple[int, ...], *, source: str,
    registry: Registry = DEFAULT,
) -> bytes:
    """Use only explicitly declared synthetic inputs. No permissions or weights are produced."""
    if type(source) is not str or source != "synthetic" or type(registry) is not Registry:
        raise ValueError("expected synthetic influence replay")
    grouped = _group(segments, times, len(registry.catalogue))
    rows: list[Row] = []
    for symbol in sorted(grouped):
        rows.extend(_sample(symbol, grouped[symbol], times, registry))
    if not rows:
        raise ValueError("no registered influences at requested times")
    report = encode({
        "format": f"autotrader.influences.report.v{registry.format_version}",
        "source": source, "market_source": SOURCE,
        "registry": json.loads(registry.export()), "times": times,
        "archives": [hashlib.sha256(s).hexdigest() for s in segments],
        "rows": rows, **_summaries(rows, registry.format_version),
    })
    if len(report) > MAX_REPORT:
        raise ValueError("influence report too large")
    return report


def verify(
    report: bytes, expected_sha256: str, segments: tuple[bytes, ...], times: tuple[int, ...],
    *, source: str, registry: Registry = DEFAULT,
) -> None:
    """Rebuild from the original inputs and compare every byte with the pinned report."""
    check_digest(report, expected_sha256, MAX_REPORT)
    if evaluate(segments, times, source=source, registry=registry) != report:
        raise ValueError("influence replay mismatch")
