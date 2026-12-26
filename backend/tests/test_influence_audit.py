"""Challenge the sampling audit with intact archives and edited evidence."""

import hashlib
import json
from copy import deepcopy

import pytest

from app.influences import evaluate
from app.influences.audit import audit
from app.influences.fixture import START, Scenario, segments
from app.market_data import archive


def readings(tape, times):
    return json.loads(evaluate(tape, times, source="synthetic"))["rows"]


@pytest.fixture(scope="module")
def sample():
    plan = Scenario(5, "trade", "BTCUSDT")
    tape = segments(plan)
    times = tuple(START + n for n in (0, 10, 11, 50, 51, 3000, 36_000, 38_000, 120_000))
    return plan, tape, times, readings(tape, times)


def test_fixed_tape_uses_receipts_and_marks_gaps_only_on_affected_stream(sample):
    plan, tape, times, rows = sample
    audit(plan, tape, times, rows)
    prices = [r for r in rows if r["symbol"] == "BTCUSDT" and r["key"] == "last_price"]
    books = [r for r in rows if r["symbol"] == "BTCUSDT" and r["key"] == "mid_price"]
    assert [r["reason"] for r in prices[:3]] == ["missing", "missing", None]
    assert [r["reason"] for r in books[3:5]] == ["missing", None]
    gap = {r["symbol"]: r["reason"] for r in rows
           if r["at_ms"] == START + 36_000 and r["key"] == "vwap_3"}
    assert gap == {"BTCUSDT": "trade_gap", "ETHUSDT": None}


def test_exact_expiry_by_oldest_required_event_during_terminal_outage():
    scenario = Scenario(90)
    tape = segments(scenario)
    times = tuple(START + n for n in (42_000, 42_001, 44_000, 44_001, 120_000))
    rows = readings(tape, times)
    audit(scenario, tape, times, rows)
    for key, n in (("vwap_3", 1), ("last_price", 3), ("mid_price", 3)):
        reasons = [r["reason"] for r in rows if r["symbol"] == "BTCUSDT" and r["key"] == key]
        assert reasons == [None] * n + ["stale"] * (5 - n)


@pytest.mark.parametrize("fault", [
    "deleted", "extra", "duplicate", "swapped", "digest", "id", "time", "value",
    "unit", "stage", "reason", "version", "future_input",
])
def test_audit_rejects_missing_replaced_or_mislabelled_rows(sample, fault):
    plan, tape, times, original = sample
    rows = deepcopy(original)
    price = next(r for r in rows if r["key"] == "last_price" and r["value"] is not None)
    if fault == "deleted":
        rows.pop()
    elif fault == "extra":
        rows.append(rows[-1])
    elif fault == "duplicate":
        rows[-1] = rows[-2]
    elif fault == "swapped":
        rows[:2] = rows[1::-1]
    elif fault == "digest":
        price["refs"][0]["sha256"] = "0" * 64
    elif fault == "id":
        price["refs"][0]["id"] = False  # Numeric equality alone would accept False as ID 0.
    elif fault == "time":
        price["refs"][0]["available_ms"] += 1
    elif fault == "future_input":
        early = next(r for r in rows if r["key"] == "last_price" and r["at_ms"] == START + 10)
        early.update(price, at_ms=START + 10)
    elif fault == "reason":
        next(r for r in rows if r["reason"] == "trade_gap")["reason"] = "stale"
    else:
        price[fault] = {"stage": "active", "unit": "AUD", "version": 1.0, "value": "999"}[fault]
    with pytest.raises(ValueError):
        audit(plan, tape, times, rows)


@pytest.mark.parametrize("fault", ["missing_suffix", "extra_during_gap", "edit_price"])
def test_matching_replay_cannot_hide_a_changed_source_tape(sample, fault):
    plan, tape, times, _ = sample
    if fault == "extra_during_gap":
        changed = segments(Scenario(0))
    else:
        lines = tape[0].splitlines(keepends=True)[:-1]
        if fault == "missing_suffix":
            lines.pop()
        else:
            event = json.loads(lines[1])
            event["data"]["price"] = "300"
            lines[1] = archive.line(event)
        data = b"".join(lines)
        footer = archive.line({"count": len(lines) - 1, "sha256": hashlib.sha256(data).hexdigest()})
        changed = (data + footer, tape[1])
    rows = readings(changed, times[:-1])
    with pytest.raises(ValueError, match="archive mismatch"):
        audit(plan, changed, times[:-1], rows)


def test_reject_reordered_or_duplicate_schedules_even_with_matching_rows(sample):
    plan, tape, times, _ = sample
    for schedule in ((), times[::-1], (START,) * 2, (START - 1,), (START + 120_001,)):
        with pytest.raises(ValueError, match="schedule"):
            audit(plan, tape, schedule, [])
