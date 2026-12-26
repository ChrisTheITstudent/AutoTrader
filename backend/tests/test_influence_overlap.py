"""Count the underlying synthetic events, even across archive and hour boundaries."""

import hashlib
import json

import pytest

from app.influences import Change, Registry, evaluate, verify
from app.influences.registry import encode
from app.market_data import archive
from scripts.influence_demo import START, example


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def segment(start, stop, trades):
    header = archive.header("BTCUSDT", START + start, START + stop)
    body = archive.line(header)
    for i, time, receipt in trades:
        # Trade 2 is a delayed repair. Identical prices and sizes hide changes in inputs.
        row = {
            "symbol": "BTCUSDT", "source": "binance_spot", "trade_id": i,
            "first_id": i, "last_id": i, "price": "100", "quantity": "1", "buyer_maker": False,
            "trade_ms": START + time, "received_ms": START + receipt,
            "event_ms": None if i == 2 else START + time,
            "origin": "rest" if i == 2 else "websocket",
        }
        body += archive.line({"kind": "trade", "data": row, "available_ms": START + receipt})
    return body + archive.line({"count": len(trades), "sha256": digest(body)})


TAPE = (
    segment(-100, 0, [(1, -100, -90), (3, -60, -50), (2, -80, -3)]),
    segment(0, 20_000, [(4, 1, 3), (5, 4, 5), (6, 6, 7), (7, 8, 9), (8, 10, 11), (9, 12, 13)]),
)


def trial(*keys):
    return Registry(tuple(
        Change(key, 1, START + at, stage, reason)
        for at, stage, reason in (
            (-100, "discovered", "reviewed_formula"), (-90, "observing", "synthetic_trial")
        )
        for key in keys
    ))


def replay(registry, *times):
    schedule = tuple(START + t for t in times)
    return json.loads(evaluate(TAPE, schedule, source="synthetic", registry=registry))


def test_late_repair_and_overlapping_windows_across_the_hour():
    registry = trial("return_bps", "volume_3", "flow_3", "vwap_3", "range_bps_3")
    report = replay(registry, -10, -3, -2, -1, 0, 1, 3, 4, 5)
    returns = [r for r in report["rows"] if r["key"] == "return_bps"]
    assert [r["reason"] for r in returns] == ["trade_gap"] * 2 + [None] * 7
    assert [r["value"] for r in returns[2:]] == ["0"] * 7
    for item in report["coverage"]:
        if item["key"] == "return_bps":
            continue
        rows = [r for r in report["rows"] if r["key"] == item["key"] and r["value"] is not None]
        windows = [tuple(ref["id"] for ref in r["refs"]) for r in rows]
        assert windows == [(1, 2, 3)] * 5 + [(2, 3, 4)] * 2
        assert item["evidence"] == {
            "available": 7, "distinct_input_sets": 2, "repeated_samples": 5,
            "distinct_events": 4, "shared_events": 2, "overlapping_input_sets": 2,
            "cross_hour_input_sets": 1,
        }
        hours = [h for h in report["hourly_coverage"] if h["key"] == item["key"]]
        assert [h["distinct_input_sets"] for h in hours] == [1, 2]
        assert [h["repeated_samples"] for h in hours] == [1, 3]


def test_shared_events_count_once_even_when_used_in_three_windows():
    # 123, 234, 345, 789, 789. Trade 3 belongs to three distinct windows.
    report = replay(trial("volume_3"), -2, 4, 6, 14, 15)
    assert report["coverage"][0]["evidence"] == {
        "available": 5, "distinct_input_sets": 4, "repeated_samples": 1,
        "distinct_events": 8, "shared_events": 3, "overlapping_input_sets": 3,
        "cross_hour_input_sets": 0,
    }
    assert report["source_usage"] == [{
        "symbol": "BTCUSDT", "stream": "trade", "distinct_events": 8, "multi_formula_events": 0,
    }]


def test_same_window_on_both_sides_of_boundary_is_only_one_set():
    report = replay(trial("volume_3"), -2, -1, 0, 1)
    assert report["coverage"][0]["evidence"] == {
        "available": 4, "distinct_input_sets": 1, "repeated_samples": 3,
        "distinct_events": 3, "shared_events": 0, "overlapping_input_sets": 0,
        "cross_hour_input_sets": 1,
    }


def test_inactive_and_withheld_rows_with_references_contribute_no_evidence():
    registry = trial("return_bps").append(Change("return_bps", 1, START, "retired", "trial_ended"))
    report = replay(registry, -95, -4, -3, 0, 1)
    item = report["coverage"][0]
    assert item["counts"] == {"discovered": 1, "trade_gap": 2, "retired": 2}
    assert len(report["rows"][1]["refs"]) == 2
    assert set(item["evidence"].values()) == {0}
    assert report["source_usage"] == []


def test_only_successful_formulas_share_events():
    # The gap blocks the return for 1 and 3. Only trade 5 contributes to both formulas.
    report = replay(trial("last_price", "return_bps"), -4, -3, 6, 7, 16_000)
    assert report["source_usage"] == [{
        "symbol": "BTCUSDT", "stream": "trade", "distinct_events": 3, "multi_formula_events": 1,
    }]


def test_symbols_and_streams_with_identical_ids_stay_separate():
    segments, _ = example()
    times = (START + 1001, START + 1002)
    registry = trial("mid_price", "volume_3", "last_price")
    report = json.loads(evaluate(segments, times, source="synthetic", registry=registry))
    usage = report["source_usage"]
    assert len(usage) == 4
    assert {
        (u["symbol"], u["stream"]): (u["distinct_events"], u["multi_formula_events"])
        for u in usage
    } == {
        ("BTCUSDT", "depth"): (1, 0), ("ETHUSDT", "depth"): (1, 0),
        ("BTCUSDT", "trade"): (3, 1), ("ETHUSDT", "trade"): (3, 1),
    }


@pytest.mark.parametrize("section", ["evidence", "source_usage"])
def test_replay_rejects_altered_overlap_totals_under_a_new_digest(section):
    args = TAPE, (START - 1, START, START + 4)
    report = json.loads(evaluate(*args, source="synthetic"))
    if section == "evidence":
        volume = next(item for item in report["coverage"] if item["key"] == "volume_3")
        volume["evidence"]["shared_events"] = 0
    else:
        report["source_usage"][0]["multi_formula_events"] = 0
    edited = encode(report)
    with pytest.raises(ValueError, match="replay mismatch"):
        verify(edited, digest(edited), *args, source="synthetic")
