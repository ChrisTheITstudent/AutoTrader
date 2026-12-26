"""Synthetic archive boundaries, stale sources, altered evidence and event ordering."""

import hashlib
import json
from collections import Counter
from copy import deepcopy

import pytest

from app.influences import DEFAULT, Change, evaluate, verify
from app.influences.registry import encode
from app.market_data import archive
from scripts.influence_demo import START, example


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def chunk(events, start=0, end=16_000):
    meta = archive.header("BTCUSDT", START + start, START + end)
    body = archive.line(meta) + b"".join(
        archive.line(row) for row in sorted(events, key=lambda e: archive.event_key(e, meta))
    )
    return body + archive.line({"count": len(events), "sha256": digest(body)})


@pytest.fixture
def market():
    return list(archive.replay(example()[0][0]))


def read(chunks, *offsets):
    times = tuple(START + offset for offset in offsets)
    return json.loads(evaluate(chunks, times, source="synthetic"))


def lookup(report, key):
    return [row for row in report["rows"] if row["key"] == key]


def test_measurement_audit_has_exact_provenance_and_only_prior_data():
    segments, times = example()
    raw = evaluate(segments, times, source="synthetic")
    report = json.loads(raw)
    assert report["source"] == "synthetic"
    assert report["archives"] == [digest(x) for x in segments]
    assert report["registry"] == json.loads(DEFAULT.export())
    records = {digest(archive.line(e)): e for s in segments for e in archive.replay(s)}
    counts = Counter()
    for row in report["rows"]:
        counts[row["reason"] or "available"] += 1
        assert (row["value"] is None) == (row["reason"] is not None)
        for ref in row["refs"]:
            e = records[ref["sha256"]]
            assert ref["available_ms"] == e["available_ms"] < row["at_ms"]
            assert row["symbol"] == e["data"]["symbol"]
            assert ref["source"] == e["data"]["source"]
            assert ref["id"] == e["data"].get("trade_id", e["data"].get("update_id"))
    assert counts == {"available": 130, "missing": 28, "insufficient_history": 16, "stale": 50}
    assert len(report["coverage"]) == 28
    totals = Counter()
    for item in report["coverage"]:
        matching = [
            r for r in report["rows"] if (r["symbol"], r["key"], r["version"])
            == (item["symbol"], item["key"], item["version"])
        ]
        assert item["counts"] == Counter(r["reason"] or "available" for r in matching)
        totals.update(item["counts"])
    assert totals == counts
    verify(raw, digest(raw), *example(), source="synthetic")


def test_a_changed_future_does_not_rewrite_earlier_measurements(market):
    original = chunk(market)
    market[-1]["data"]["price"] = "999"
    changed = chunk(market)
    for t in (0, 20, 21, 50, 51, 339, 340, 341, 601, 999, 1000):
        assert read((original,), t)["rows"] == read((changed,), t)["rows"]
    assert lookup(read((changed,), 1001), "last_price")[0]["value"] == "999"
    times = (START + 1000,)
    raw = evaluate((original,), times, source="synthetic")
    with pytest.raises(ValueError, match="replay mismatch"):
        verify(raw, digest(raw), (changed,), times, source="synthetic")


def test_split_equivalence_does_not_authorise_substitution(market):
    whole = (chunk(market),)
    split = (chunk(market[:2], end=100), chunk(market[2:], start=100))
    times = (START + 51, START + 341, START + 1001)
    raw = evaluate(whole, times, source="synthetic")
    report = json.loads(raw)
    other = json.loads(evaluate(split, times, source="synthetic"))
    assert report["rows"] == other["rows"] and report["coverage"] == other["coverage"]
    with pytest.raises(ValueError, match="replay mismatch"):
        verify(raw, digest(raw), split, times, source="synthetic")
    for pieces in (split[::-1], (split[0], chunk(market[2:], start=101)), whole * 2):
        with pytest.raises(ValueError, match="non-contiguous"):
            evaluate(pieces, times, source="synthetic")


def test_late_repair_restores_sequence_without_displacing_latest_price(market):
    market[2]["available_ms"] = START + 1200
    market[2]["data"].update(received_ms=START + 1200, event_ms=None, origin="rest")
    report = read((chunk(market),), 1199, 1200, 1201)
    assert [r["value"] for r in lookup(report, "last_price")] == ["101"] * 3
    assert [r["reason"] for r in lookup(report, "return_bps")] == ["trade_gap", "trade_gap", None]
    flow = lookup(report, "flow_3")
    assert [r["value"] for r in flow] == [None, None, "0.5"]
    assert [r["id"] for r in flow[2]["refs"]] == [1, 2, 3]


def test_no_trade_flow_when_underlying_trades_are_missing(market):
    market[-1]["data"].update(first_id=4, last_id=4)
    report = read((chunk(market),), 1001)
    for key in ("return_bps", "volume_3", "flow_3", "vwap_3", "range_bps_3"):
        assert lookup(report, key)[0]["reason"] == "trade_gap"
    assert lookup(report, "last_price")[0]["value"] == "101"


def test_late_receipt_does_not_refresh_an_expired_trade(market):
    market[-1]["available_ms"] = market[-1]["data"]["received_ms"] = START + 15_598
    report = read((chunk(market),), 15_599, 15_600, 15_601)
    prices = lookup(report, "last_price")
    assert [r["value"] for r in prices] == ["101", "101", None]
    assert prices[-1]["reason"] == "stale"


def test_bad_book_clock_cannot_fall_back_to_an_older_book(market):
    bad = deepcopy(market[1])
    bad["data"].update(update_id=2, event_ms=START + 80, received_ms=START + 79,
                       sampled_ms=START + 90)
    bad["available_ms"] = START + 90
    report = read((chunk(market + [bad]),), 89, 90, 91)
    assert [r["reason"] for r in lookup(report, "mid_price")] == [None, None, "invalid_clock"]


@pytest.mark.parametrize(
    "fault", ["depth_id", "depth_clock", "trade_clock", "overlap", "duplicate"]
)
def test_invalid_order_anywhere_in_input_fails_audit(market, fault):
    if fault.startswith("depth"):
        later = deepcopy(market[1])
        later["data"].update(update_id=2, received_ms=START + 1050, sampled_ms=START + 1100)
        if fault == "depth_id":
            later["data"]["update_id"] = 0
        else:
            later["data"]["event_ms"] = START - 1
        later["available_ms"] = START + 1100
        market.append(later)
    elif fault == "trade_clock":
        market[-1]["data"]["trade_ms"] = START - 1
    elif fault == "overlap":
        market[-1]["data"]["first_id"] = 2
    else:
        market[-1]["data"]["trade_id"] = 1
    pieces = (chunk(market[:2], end=100), chunk(market[2:], start=100))
    for t in (10, 1101):
        with pytest.raises(ValueError):
            read(pieces, t)


@pytest.mark.parametrize("fault", ["empty", "live", "times", "bool", "order", "before",
                                    "end", "window", "damaged", "limit", "bound"])
def test_reject_invalid_request(market, fault):
    segments, times = example()
    args = {
        "empty": ((), times), "live": (segments, times), "times": (segments, ()),
        "bool": (segments, (True,)), "order": (segments, times[::-1]),
        "before": (segments, (START - 1,)), "end": (segments, (times[-1] + 1,)),
        "window": ((chunk(market), segments[1]), times),
        "damaged": ((segments[0], segments[1][:-1]), times),
        "limit": (segments * 33, times),
        "bound": (segments, tuple(range(START, START + 3000))),
    }
    with pytest.raises(ValueError):
        evaluate(*args[fault], source="live" if fault == "live" else "synthetic")


@pytest.mark.parametrize("fault", ["coverage", "identity", "value", "reason", "version", "stage"])
def test_edited_reports_fail_even_with_a_recomputed_digest(fault):
    args = example()
    raw = evaluate(*args, source="synthetic")
    report = json.loads(raw)
    if fault == "coverage":
        report["coverage"][0]["counts"]["available"] = 999
    elif fault == "identity":
        next(r for r in report["rows"] if r["refs"])["refs"][0]["id"] += 1
    else:
        report["rows"][0][fault] = 2 if fault == "version" else "altered"
    edited = encode(report)
    for pin in (digest(raw), digest(edited)):
        with pytest.raises(ValueError):
            verify(edited, pin, *args, source="synthetic")


def test_future_retirement_cannot_be_substituted_in_original_report():
    args = example()
    raw = evaluate(*args, source="synthetic")
    later = DEFAULT.append(Change("mid_price", 1, START + 17_000, "retired", "trial_ended"))
    assert json.loads(evaluate(*args, source="synthetic", registry=later))["rows"] == (
        json.loads(raw)["rows"]
    )
    with pytest.raises(ValueError, match="replay mismatch"):
        verify(raw, digest(raw), *args, source="synthetic", registry=later)


def test_hourly_counts_separate_inactive_samples_and_missing_inputs(market):
    from app.influences import Registry

    # START is an exact UTC hour. Move the archive boundary back by 100 ms.
    args = (chunk(market, start=-100),)
    reg = Registry((
        Change("last_price", 1, START - 10, "discovered", "reviewed_formula"),
        Change("last_price", 1, START - 2, "observing", "synthetic_trial"),
        Change("last_price", 1, START + 1001, "retired", "quality_issue"),
    ))
    times = tuple(START + x for x in (-50, -3, -2, -1, 0, 1, 20, 21, 1000, 1001, 1002))
    report = evaluate(args, times, source="synthetic", registry=reg)
    first, second = json.loads(report)["hourly_coverage"]
    assert first == {
        "hour_start_ms": START - 3_600_000, "first_sample_ms": START - 3,
        "last_sample_ms": START - 1, "symbol": "BTCUSDT", "key": "last_price", "version": 1,
        "distinct_input_sets": 0, "repeated_samples": 0,
        "inactive": {"discovered": 1}, "observing": 2, "available": 0, "withheld": {"missing": 2},
    }
    assert second == {
        "hour_start_ms": START, "first_sample_ms": START, "last_sample_ms": START + 1002,
        "symbol": "BTCUSDT", "key": "last_price", "version": 1, "inactive": {"retired": 2},
        "distinct_input_sets": 2, "repeated_samples": 0,
        "observing": 5, "available": 2, "withheld": {"missing": 3},
    }
    shorter = evaluate(args, times[:4], source="synthetic", registry=reg)
    assert json.loads(shorter)["hourly_coverage"] == [first]
    edited = json.loads(report)
    edited["hourly_coverage"][1]["available"] += 1
    changed = encode(edited)
    with pytest.raises(ValueError, match="replay mismatch"):
        verify(changed, digest(changed), args, times, source="synthetic", registry=reg)


def test_hourly_counts_reconcile_by_symbol_and_formula():
    report = json.loads(evaluate(*example(), source="synthetic"))
    assert len(report["hourly_coverage"]) == 28
    for hour in report["hourly_coverage"]:
        samples = [
            r for r in report["rows"] if (r["symbol"], r["key"]) == (hour["symbol"], hour["key"])
        ]
        assert hour["observing"] == len(samples) == 8
        assert hour["available"] == sum(r["value"] is not None for r in samples)
        assert hour["withheld"] == Counter(r["reason"] for r in samples if r["reason"])
        assert hour["inactive"] == {}


def test_dense_sampling_does_not_create_new_evidence():
    segments, _ = example()
    for offsets in (range(1001, 15001, 100), (1001, 8001, 15000)):
        report = read(segments, *offsets)
        for hour in report["hourly_coverage"]:
            assert hour["available"] == len(offsets)
            assert hour["distinct_input_sets"] == 1
            assert hour["repeated_samples"] == len(offsets) - 1


def test_same_price_with_different_trade_ids_is_a_new_observation(market):
    for trade in (market[0], market[2], market[3]):
        trade["data"]["price"] = "100"
    report = read((chunk(market),), 0, 21, 340, 341, 1000, 1001, 15600, 15601)
    price = next(h for h in report["hourly_coverage"] if h["key"] == "last_price")
    assert price["available"] == 6 and price["distinct_input_sets"] == 3
    assert price["repeated_samples"] == 3
    assert price["withheld"] == {"missing": 1, "stale": 1}
