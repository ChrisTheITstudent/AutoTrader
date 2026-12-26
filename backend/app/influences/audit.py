"""Independent window and completeness checks for the fixed synthetic sampling trial."""

import hashlib
from bisect import bisect_left
from operator import itemgetter
from typing import Any

from app.influences import fixture
from app.influences.fixture import SECONDS, START, Scenario
from app.influences.metrics import measure
from app.influences.registry import CATALOGUE, MAX_AGE_MS, SYMBOLS, Definition, encode
from app.influences.replay import MAX_ROWS
from app.market_data import archive
from app.market_data.models import SOURCE

Row = dict[str, Any]
Observation = tuple[int, Row, Row]  # Availability, archive event and expected reference.


def _streams(scenario: Scenario, symbol: str, raw: bytes) -> dict[str, list[Observation]]:
    streams: dict[str, list[Observation]] = {"trade": [], "depth": []}
    planned = (
        (i, kind, delay) for i in range(SECONDS) for kind, delay in (("trade", 10), ("depth", 50))
        if not scenario.omitted(symbol, kind, i)
    )
    for (i, kind, delay), event in zip(planned, archive.replay(raw), strict=True):
        data = event["data"]
        at = START + 1000 * i
        available = at + delay
        if (
            event["kind"] != kind or event["available_ms"] != available
            or data["symbol"] != symbol or data["event_ms"] != at
            or data["trade_id" if kind == "trade" else "update_id"] != i
        ):
            raise ValueError("unexpected synthetic event")
        ref = {
            "source": SOURCE, "kind": kind, "id": i, "event_ms": at, "available_ms": available,
            "sha256": hashlib.sha256(archive.line(event)).hexdigest(),
        }
        streams[kind].append((available, event, ref))
    return streams


def _expected(spec: Definition, symbol: str, at: int, stream: list[Observation]) -> Row:
    # Search independently for each sample. An event at exactly the cutoff is excluded.
    end = bisect_left(stream, at, key=itemgetter(0))
    window = stream[max(0, end - spec.count):end]
    refs = [ref for _, _, ref in window]
    reason = None
    value = None
    if not refs:
        reason = "missing"
    elif at - refs[0]["event_ms"] > MAX_AGE_MS:
        reason = "stale"
    elif len(refs) < spec.count:
        reason = "insufficient_history"
    elif refs[-1]["id"] - refs[0]["id"] != spec.count - 1:
        reason = "trade_gap"
    else:
        # Only the arithmetic is shared with the replay path.
        events = tuple(event for _, event, _ in window)
        value = measure(spec.key, events, at, version=spec.version)
    return {
        "symbol": symbol, "at_ms": at, "key": spec.key, "version": spec.version,
        "stage": "observing", "unit": spec.unit, "refs": refs, "reason": reason, "value": value,
    }


def audit(
    scenario: Scenario, segments: tuple[bytes, ...], times: tuple[int, ...], rows: list[Row],
) -> None:
    """Require every scheduled v2 row in canonical order, including withheld readings."""
    if (
        type(segments) is not tuple or any(type(s) is not bytes for s in segments)
        or segments != fixture.segments(scenario)
    ):
        raise ValueError("synthetic archive mismatch")
    if (
        type(times) is not tuple or not times
        or len(times) * len(CATALOGUE) * len(SYMBOLS) > MAX_ROWS
        or any(type(t) is not int or not START <= t <= START + SECONDS * 1000 for t in times)
        or tuple(sorted(set(times))) != times
    ):
        raise ValueError("invalid audit schedule")
    if type(rows) is not list or len(rows) != len(times) * len(CATALOGUE) * len(SYMBOLS):
        raise ValueError("incomplete synthetic report")
    received = iter(rows)
    for symbol, raw in zip(SYMBOLS, segments, strict=True):
        streams = _streams(scenario, symbol, raw)
        for at in times:
            for spec in CATALOGUE:
                expected = _expected(spec, symbol, at, streams[spec.stream])
                actual = next(received)
                # JSON encoding also distinguishes booleans and floats from integer IDs.
                if actual != expected or encode(actual) != encode(expected):
                    raise ValueError("synthetic measurement mismatch")
