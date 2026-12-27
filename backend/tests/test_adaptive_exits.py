"""Small, deterministic decision checks plus a single M4/M6 path in normal CI."""

from dataclasses import replace
from decimal import Decimal as D
from decimal import localcontext

import pytest

from app.backtest.design import BASE
from app.backtest.replay import prepare
from app.exits.adaptive import ARMS, TIMES, compare, decide, prepare_reviews
from app.exits.paths import PRACTICE, window
from app.exits.rules import Reading
from scripts import adaptive_exits as study


def history(*marks):
    records = []
    values = [D(x) for x in marks]
    for i, mark in enumerate(values):
        move = mark - values[max(0, i - 1)]
        records.append(Reading(TIMES[i], mark, max(values[:i+1]), move, D(0), None))
    return records


def test_activation_review_clock_and_final_request():
    prior = history(".05", ".03")
    assert decide(prior, "Trailing", 500).gap == D(".02")
    assert decide(prior, "Trailing", 1000) is None
    assert decide(prior, "Trailing", 2000) is None
    for rule, step in ARMS:
        flat = history(*([".049"] * (len(TIMES) - 2) + ["-.07", "-.15"]))
        assert decide(flat[:-1], rule, step) is None
        last = decide(flat, rule, step)
        assert last.reason == "Last scheduled review" and last.gap is None
    for invalid in ([], prior[1:], prior[::-1], prior + prior):
        with pytest.raises(ValueError):
            decide(invalid, "Trailing", 500)
    with pytest.raises(ValueError):
        decide(prior, "Combined", 250)


def test_distance_uses_four_earlier_moves_excluding_the_latest_and_the_entry():
    short = history(".20", ".20", ".20", ".20", ".11")
    quiet = history(".20", ".20", ".20", ".20", ".20", ".14")
    noisy = history(".20", ".13", ".20", ".13", ".20", ".10")
    measured = history(".20", ".19", ".20", ".19", ".20", ".10")
    with localcontext() as ctx:
        ctx.prec = 2
        assert decide(short, "Volatility", 500).gap == D(".06")
        assert decide(quiet, "Volatility", 500).gap == D(".04")
        assert decide(noisy, "Volatility", 500).gap == D(".10")
        assert decide(measured, "Volatility", 500).gap == D(".06")
        # The same pre-drop moves must give the same gap after a larger drop.
        quiet[-1] = replace(quiet[-1], mark=D("-.20"), move=D("-.40"))
        assert decide(quiet, "Volatility", 500).gap == D(".04")


def test_one_pullback_recovery_and_confirmation_use_scheduled_reviews():
    path = history(".20", ".14", ".20", ".14", ".14")
    for rule in ("Confirmation", "Combined"):
        assert all(decide(path[:i], rule, 500) is None for i in range(1, 5))
        assert decide(path, rule, 500).reason == "Two consecutive floor breaches"
        assert decide(path, rule, 1000) is None
    path = history(".20", ".19", ".18")
    for rule in ("Reversal", "Combined"):
        assert decide(path, rule, 500).reason == "Two declines totalling at least two cents"
        assert decide(path, rule, 1000) is None
        assert decide(history(".20", ".19", ".1801"), rule, 500) is None
        assert decide(history(".20", ".20", ".18"), rule, 500) is None


def test_delays_change_only_post_entry_path_not_horizon_or_requests():
    original = window(len(PRACTICE))
    assert study.delayed(original, 0) == original
    for i in range(1, 4):
        shifted = study.delayed(original, 500 * i)
        assert shifted.probes == original.probes and shifted.ticks[:6] == original.ticks[:6]
        assert [t.at_ms for t in shifted.ticks] == [t.at_ms for t in original.ticks]
        assert [t.btc for t in shifted.ticks[6+i:]] == [t.btc for t in original.ticks[6:-i]]
    with pytest.raises(ValueError):
        study.delayed(original, 499)
    for bad in (replace(original, probes=()), replace(original, ticks=()),
                replace(original, stop_ms=original.ticks[8].at_ms)):
        with pytest.raises(ValueError):
            prepare_reviews(bad)


def test_missed_limit_replays_once_per_distinct_request_and_verifies_control(monkeypatch):
    path = window(len(PRACTICE) + 7)
    saved = study.controls()[0]["scenarios"][-1]
    data = prepare_reviews(path)
    case = compare(data, BASE)
    seal = prepare(path).seal
    study.verify(case, saved, seal)
    runs = case["runs"]
    assert tuple((r["rule"], r["step_ms"]) for r in runs) == ARMS
    assert case["replays"] == len({r["request"] for r in runs}) + 1
    assert len({r["journal"] for r in runs}) == case["replays"] - 1
    assert case["replays"] < len(runs)
    assert runs[0]["status"] == "Marked open" and D(runs[0]["net"]) < 0
    assert runs[0]["fill"] is runs[0]["realised"] is None
    for r in runs:
        assert D(r["delta"]) == D(r["net"]) - D(runs[0]["net"])
        control = next(c for c in runs if c["rule"] == "Trailing" and c["step_ms"] == r["step_ms"])
        assert D(r["rule_delta"]) == D(r["net"]) - D(control["net"])
    runs[0]["journal"] = "changed"
    with pytest.raises(ValueError, match="control"):
        study.verify(case, saved, seal)
    data.observations[1]["inputs"][0]["value"] = "99"
    with pytest.raises(ValueError, match="changed"):
        compare(data, BASE)
    monkeypatch.setattr(study, "PIN", "changed")
    with pytest.raises(ValueError, match="unverified"):
        study.controls()


def test_summary_uses_same_path_and_same_cadence_as_separate_comparisons():
    cases = []
    for group, n in (("original", 8), ("delayed", 24), ("paired", 20)):
        for i in range(n):
            runs = [dict(rule=rule, step_ms=step, request=step, fill=None,
                         net=str(D(step) / 10000), drawdown="0.02") for rule, step in ARMS]
            delay = 500 * (1 + i // 8) if group == "delayed" else 0
            name = str(i % 8 if group == "delayed" else i)
            cases.append(dict(group=group, name=name, delay_ms=delay, runs=runs))
    result = study.summary(cases)
    assert len(result) == 4 * len(ARMS)
    for row in result:
        assert row["sold"] == 0 and row["vs_cadence"]["same"] == row["paths"]
        if row["step_ms"] == 500:
            assert row["vs_control"]["worse"] == row["paths"]
            assert row["vs_control"]["changed_requests"] == row["paths"]
            assert D(row["vs_control"]["mean_delta_aud"]) == D("-.15")
    with pytest.raises(ValueError):
        study.summary(cases[:-1])
    with pytest.raises(ValueError):
        study.summary(cases[:-1] + [cases[-2]])
    cases[-1]["runs"].pop()
    with pytest.raises(ValueError):
        study.summary(cases)
