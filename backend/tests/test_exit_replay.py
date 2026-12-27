"""Causality, independent risk, execution and synthetic comparison contracts."""

import json
from dataclasses import replace
from decimal import Decimal as D
from pathlib import Path

import pytest

from app.backtest.design import BASE, STRESS
from app.backtest.replay import prepare
from app.exits.experiment import decide, project, summary
from app.exits.learner import Model
from app.exits.paths import CUTOFF, REVIEWS, window
from app.exits.replay import _outcome, _trial, episode
from app.exits.rules import POLICIES, Reading, forecast, review
from scripts import exit_comparison

MODEL = Model(CUTOFF, 7, ((1, 2),) * 9)
STUDY = Path(__file__).resolve().parents[2] / "frontend" / "src" / "exits.json"


def test_trailing_and_reversal_can_disagree_in_both_directions() -> None:
    # Hand-constructed diagnostics outside the scored evaluation.
    low = Reading(5500, D(".02"), D(".04"), D("-.02"), D(".06"), D("-.01"))
    assert review("Reversal", low, MODEL)["action"] == "Sell"
    assert review("Trailing", low, MODEL)["action"] == "Hold"
    slow = Reading(7500, D(".07"), D(".10"), D("-.01"), D("-.02"), D("-.01"))
    assert review("Reversal", slow, MODEL)["action"] == "Hold"
    assert review("Trailing", slow, MODEL)["action"] == "Sell"
    small = replace(low, peak=D(".05"), mark=D(".03"))
    assert D(review("Trailing", small, MODEL)["floor"]) == D(".03")
    assert review("Hybrid", small, MODEL)["reason"] == "Trailing floor reached"


def test_profit_target_hold_cost_and_last_review_boundaries() -> None:
    rising = Reading(5500, D(".13"), D(".13"), D(".10"), D(".01"), D(".025"))
    assert D(review("Adaptive target", rising, MODEL)["target"]) == D(".13")
    assert review("Adaptive target", rising, MODEL)["action"] == "Sell"
    assert review("Hybrid", rising, MODEL)["action"] == "Hold"
    assert review("Hybrid", replace(rising, extra=D(".0249")), MODEL)["action"] == "Sell"
    assert D(review("Hybrid", replace(rising, move=D(".22")), MODEL)["target"]) == D(".18")
    assert review("Net edge", replace(rising, extra=D("0")), MODEL)["action"] == "Sell"
    assert forecast(D("100.04"), D("100"), CUTOFF, BASE) == 0
    for costs in BASE, STRESS:
        assert forecast(D("100.03"), D("100"), CUTOFF, costs) < 0
        assert forecast(D("100.06"), D("100"), CUTOFF, costs) > 0
    model = Model(CUTOFF, 7, ((10, 18),) * 9)
    assert review("Frozen model", rising, model)["action"] == "Sell"  # exactly 55%
    assert review("Frozen model", rising, MODEL)["action"] == "Hold"
    last = replace(rising, at=REVIEWS[-1], extra=None)
    for policy in POLICIES[1:-1]:
        assert review(policy, last, MODEL)["reason"] == "Last scheduled review"
        assert review(policy, last, MODEL)["prob"] is None
    with pytest.raises(ValueError):
        review("Hybrid", replace(rising, extra=None), MODEL)
    with pytest.raises(ValueError):
        decide((rising,), "Hybrid", MODEL)


def test_later_crash_does_not_rewrite_decisions_or_early_settlements() -> None:
    w = window(8)
    case = episode(w, BASE)
    # Even the tick simultaneous with the third decision must be invisible to it.
    ticks = tuple(t if i < 15 else replace(t, btc="98.00") for i, t in enumerate(w.ticks))
    changed = episode(replace(w, ticks=ticks), BASE)
    assert case.seal != changed.seal
    assert case.readings[:3] == changed.readings[:3]
    assert case.readings[3] != changed.readings[3]
    assert case.sales[1].realised == changed.sales[1].realised
    assert case.sales[2].realised is not None and changed.sales[2].realised is None
    a, b = (project(c, MODEL)["runs"][1] for c in (case, changed))
    assert a["request"] == b["request"] == 7500
    assert a["reviews"] == b["reviews"]
    assert a["status"] == "Sold" and b["status"] == "Unfilled"
    assert b["realised"] is b["capture"] is None
    assert b["net"] == str(changed.hold.net)
    assert len(case.pairs(8)) == 6 and len(changed.pairs(8)) == 4
    with pytest.raises(ValueError):
        project(case, replace(MODEL, cutoff=case.origin + 1))


@pytest.mark.parametrize("stop, aborted", [(3500, 0), (4000, 1)])
def test_stop_before_request_or_during_delay_never_fabricates_sale(stop, aborted) -> None:
    w = window(8)
    origin = w.ticks[0].at_ms
    trial = _trial(prepare(replace(w, stop_ms=origin + stop)), BASE, 1)
    assert trial["status"] == "stopped" and trial["pending"] is None
    assert trial["accounting"]["counts"]["aborted"] == aborted
    assert trial["accounting"]["counts"]["settlement_filled"] == 1
    with pytest.raises(ValueError, match="stopped"):
        _outcome(trial, origin, w.probes[0].symbol, 3500)


@pytest.mark.parametrize("index, fault", [
    (4, {"ask_qty": "0.051"}), (6, {"orders_known": False}), (6, {"depth": False})
])
def test_missing_position_or_evidence_excludes_whole_comparison(index, fault) -> None:
    w = window(8)
    ticks = list(w.ticks)
    ticks[index] = replace(ticks[index], **fault)
    with pytest.raises(ValueError):
        episode(replace(w, ticks=tuple(ticks)), BASE)


def test_changed_evidence_and_unmatched_design_are_refused() -> None:
    w = window(8)
    for bad in (replace(w, ticks=()), replace(w, probes=w.probes[:-1]),
                replace(w, ticks=w.ticks[:-1])):
        with pytest.raises(ValueError):
            episode(bad, BASE)
    data = prepare(w)
    for slot in (-1, 8, True):
        with pytest.raises(ValueError):
            _trial(data, BASE, slot)
    data.observations[1]["inputs"][0]["value"] = "1000"
    with pytest.raises(ValueError, match="changed"):
        _trial(data, BASE, 1)


def test_held_and_unfilled_cases_remain_in_paired_dashboard_results() -> None:
    study = json.loads(STUDY.read_bytes())
    assert study["initial"] == "50.00" and study["credit"] == 0
    a, b = study["profiles"]
    assert a["model"] != b["model"]
    for profile in a, b:
        cases = profile["scenarios"]
        assert summary(cases) == profile["summary"]
        with pytest.raises(ValueError):
            summary(cases[:-1])
        assert profile["ml"]["test"] == 42 and profile["ml"]["unpaired"] == 6
        for i, case in enumerate(cases):
            assert a["scenarios"][i]["evidence"] == b["scenarios"][i]["evidence"]
            assert case["entry"] == (2000 if profile is a else 2500)
            hold = case["runs"][-1]
            assert hold["status"] == "Held" and hold["request"] is None
            for row in case["runs"][:-1]:
                assert row["request"] == row["reviews"][-1]["at"]
                assert [r["action"] for r in row["reviews"]].count("Sell") == 1
                if case["name"] == "Missed limit":
                    assert row["status"] == "Unfilled" and row["fill"] is row["realised"] is None
                    assert row["net"] == hold["net"] and row["fees"] == hold["fees"]
                else:
                    assert row["net"] == row["realised"]
                    assert row["fill"] - row["request"] == (500 if profile is a else 1000)
                    assert D(row["fees"]) > D(hold["fees"])
        cases[-1]["runs"].pop()
        with pytest.raises(ValueError):
            summary(cases)


def test_verified_rebuild_refuses_changed_projection(monkeypatch) -> None:
    monkeypatch.setattr(exit_comparison, "run", lambda: "{}")
    with pytest.raises(ValueError, match="unverified"):
        exit_comparison.check()


def test_all_training_and_held_out_ledgers_reproduce_the_dashboard() -> None:
    result = exit_comparison.check()
    assert result["sha256"] == "32bfaba1cc744caaed05e47d54548bf3dfcda77d213a68c3d5c0311394c781b1"
    assert [p["ml"]["brier"] for p in result["profiles"]] == ["0.124620", "0.123587"]
