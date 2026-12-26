"""Scheduled samples, event completeness and recovery are different claims."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

from app.influences.fixture import START, Scenario
from app.influences.registry import DEFAULT, encode
from app.influences.sampling import compare, verify_comparison
from scripts import influence_sampling


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


@pytest.fixture(scope="module")
def interrupted():
    return compare(Scenario())


def measurement(run, key="vwap_3", symbol="BTCUSDT"):
    return next(r for r in run["results"] if r["key"] == key and r["symbol"] == symbol)


@pytest.mark.parametrize("gap", [0, 5, 14, 15, 16, 30])
def test_account_for_every_expected_event_at_all_five_intervals(gap, interrupted):
    raw = interrupted if gap == 30 else compare(Scenario(gap))
    data = json.loads(raw)
    assert data["format"] == "autotrader.influences.sampling.v1"
    assert data["source"] == "synthetic" and data["registry_sha256"] == digest(DEFAULT.export())
    assert len(data["inventory"]) == 4
    missing = set(range(30, 30 + gap))
    received = set(range(120)) - missing
    for item in data["inventory"]:
        assert item["expected"] == 120
        assert item["missing_ids"] == sorted(missing)
        assert item["received_ids"] == sorted(received)
    assert [r["interval_seconds"] for r in data["runs"]] == [1, 2, 3, 4, 5]
    assert sum(r["measurements"] for r in data["runs"]) == 7812
    for run in data["runs"]:
        step = run["interval_seconds"]
        seconds = range(0, 121, step)
        assert run["times_ms"] == [START + 1000 * i for i in seconds]
        assert run["measurements"] == 28 * len(seconds)
        assert len({(r["symbol"], r["key"], r["version"]) for r in run["results"]}) == 28
        for result in run["results"]:
            assert result["available"] + sum(result["withheld"].values()) == len(seconds)
            # Sorted concatenation also rejects duplicate IDs, even across classes.
            all_ids = result["used_ids"] + result["withheld_only_ids"] + result["unselected_ids"]
            assert sorted(all_ids) == sorted(received)

        # Last three received trades, including a reused window during a short gap.
        # Computing the last three seconds would discard legitimate observations.
        usable = set()
        rejected = set()
        for i in seconds:
            window = sorted(x for x in received if x < i)[-3:]
            if len(window) == 3 and i - window[0] <= 15 and window[-1] == window[0] + 2:
                usable.update(window)
            else:
                rejected.update(window)
        row = measurement(run)
        assert row["used_ids"] == sorted(usable)
        assert row["withheld_only_ids"] == sorted(rejected - usable)
        assert row["unselected_ids"] == sorted(received - usable - rejected)
        if gap == 0:
            assert row["recovery"] == {"status": "unaffected"}
            if step == 2:
                # At second 2 there is no third trade. At 4 the window is (1, 2, 3).
                assert row["withheld_only_ids"] == [0]
                assert row["used_ids"] == list(range(1, 120))
                assert row["unselected_ids"] == []
        if gap == 5 and step == 4:
            assert 28 in usable and len(usable) == 86
        if gap == 5 and step == 5:
            assert row["recovery"]["old_input_samples"] == 1
            assert row["recovery"]["first_withheld_ms"] is None
            assert row["recovery"]["first_usable_sample_ms"] == 40_000


def test_recovery_is_per_window_and_per_schedule(interrupted):
    runs = json.loads(interrupted)["runs"]
    for run, available, distinct, recovered in zip(
        runs, (98, 49, 34, 25, 20), (90, 88, 90, 68, 54), (63, 64, 63, 64, 65), strict=True,
    ):
        row = measurement(run)
        assert row["available"] == available and len(row["used_ids"]) == distinct
        record = row["recovery"]
        assert record["status"] == "recovered"
        assert record["first_returned_event_ms"] == 60_000
        assert record["first_available_ms"] == 60_010
        assert record["window_ready_ms"] == 62_011
        assert record["first_usable_sample_ms"] == recovered * 1000
        assert record["first_usable_ids"] == list(range(recovered - 3, recovered))
    recovery = measurement(runs[0])["recovery"]
    assert recovery["last_pre_gap_sample_ms"] == 30_000
    assert recovery["old_input_samples"] == 12
    assert recovery["first_withheld_ms"] == 43_000
    assert measurement(runs[0], "last_price")["recovery"]["first_usable_sample_ms"] == 61_000
    assert measurement(runs[0], "return_bps")["recovery"]["first_usable_sample_ms"] == 62_000
    assert measurement(runs[0], "mid_price")["recovery"]["window_ready_ms"] == 60_051


@pytest.mark.parametrize("gap", [87, 88, 89, 90])
def test_never_claim_recovery_without_a_complete_new_window(gap):
    data = json.loads(compare(Scenario(gap, "trade", "ETHUSDT")))
    for run in data["runs"]:
        for item in run["results"]:
            state = item["recovery"]
            if item["stream"] != "trade" or item["symbol"] != "ETHUSDT":
                assert state == {"status": "unaffected"}
                continue
            count = next(s.count for s in DEFAULT.catalogue if s.key == item["key"])
            if gap + count <= 90:
                assert state["status"] == "recovered"
                assert len(state["first_usable_ids"]) == count
                assert min(state["first_usable_ids"]) >= 30 + gap
            else:
                assert state["status"] == ("no_return" if gap == 90 else "incomplete_window")
                assert state["first_usable_sample_ms"] is state["window_ready_ms"] is None
                assert state["first_usable_ids"] == []


def test_missing_book_does_not_mask_continuous_trades():
    data = json.loads(compare(Scenario(30, "depth", "BTCUSDT")))
    run = data["runs"][0]
    assert len(measurement(run)["used_ids"]) == 120
    assert len(measurement(run, "mid_price", "ETHUSDT")["used_ids"]) == 120
    mid = measurement(run, "mid_price")
    assert mid["recovery"]["first_usable_ids"] == [60] and len(mid["used_ids"]) == 90


def test_independently_pinned_comparison_reopens_and_refuses_substitutions(tmp_path, interrupted):
    path = tmp_path / "sampling.json"
    path.write_bytes(interrupted)
    pin = digest(interrupted)
    verify_comparison(path.read_bytes(), pin, Scenario())
    with pytest.raises(ValueError, match="comparison mismatch"):
        verify_comparison(interrupted, pin, Scenario(29))
    document = json.loads(interrupted)
    measurement(document["runs"][1])["used_ids"].append(40)
    changed = encode(document)
    with pytest.raises(ValueError, match="evidence mismatch"):
        verify_comparison(changed, pin, Scenario())
    with pytest.raises(ValueError, match="comparison mismatch"):
        verify_comparison(changed, digest(changed), Scenario())
    for invalid in (None, "live", {}, True):
        with pytest.raises(ValueError):
            compare(invalid)


def test_reproduce_pinned_comparisons_without_a_feed_or_database():
    code = """
import runpy, sys
def offline(event, args):
    if event in ('socket.connect', 'socket.getaddrinfo', 'socket.sendto', 'sqlite3.connect'):
        raise AssertionError('external operation')
sys.addaudithook(offline)
runpy.run_module("scripts.influence_sampling", run_name="__main__")
assert not {"app.main", "app.risk", "app.paper"}.intersection(sys.modules)
"""
    out = subprocess.check_output(
        [sys.executable, "-B", "-c", code], cwd=Path(__file__).resolve().parents[1], timeout=60,
    )
    report = json.loads(out)
    assert report["verified"] and report["scope"] == "m5_synthetic_sampling"
    intact, gap = report["cases"]
    assert [s["trades_used"] for s in intact["schedules"]] == [120, 119, 120, 90, 72]
    assert [s["trades_used"] for s in gap["schedules"]] == [90, 88, 90, 68, 54]


def test_no_partial_success_on_mismatch(monkeypatch, capsys, interrupted):
    monkeypatch.setattr(influence_sampling, "compare", lambda _: interrupted)
    with pytest.raises(ValueError, match="unexpected synthetic"):
        influence_sampling.main()
    assert capsys.readouterr().out == ""
