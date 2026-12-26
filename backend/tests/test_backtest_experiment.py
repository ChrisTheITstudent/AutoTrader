"""Independent numerical checks and causal counterexamples for the offline engine."""

import json
import socket
from dataclasses import replace
from decimal import ROUND_FLOOR, Context, Decimal, Inexact, localcontext

import pytest

from app.backtest import run, verify
from app.backtest.design import BASE, BTC, DAY, START, days, faults
from app.backtest.experiment import MAX_BYTES, _compare, _holdouts, _schedule
from app.backtest.replay import _accounting, _request, prepare, replay_trial, sha
from app.paper.history import encode
from scripts.backtest_demo import PINS, summary


@pytest.fixture(scope="module")
def reports():
    def refuse(*args, **kwargs):
        pytest.fail("attempted network access")

    with pytest.MonkeyPatch.context() as guard:
        guard.setattr(socket, "socket", refuse)
        guard.setattr(socket, "getaddrinfo", refuse)
        return {name: run(name) for name in PINS}


@pytest.fixture
def walk(reports):
    return json.loads(reports["walk_forward"])


@pytest.fixture
def cases(reports):
    return json.loads(reports["faults"])["cases"]


def records(trial):
    return [e["record"] for e in trial["events"]]


@pytest.mark.parametrize("name", PINS)
def test_pinned_reconstruction_independent_of_ambient_precision(reports, name):
    with localcontext(Context(prec=3, rounding=ROUND_FLOOR, traps=[Inexact])):
        verify(reports[name], PINS[name], suite=name)


def test_scheduled_windows_and_comparability(walk, reports):
    assert walk["source"] == "synthetic" and walk["initial_aud"] == "50.00"
    assert walk["scored"] == ["holdout_1", "holdout_2"]
    assert len(walk["windows"]) == 3
    for index, window in enumerate(walk["windows"]):
        start = START + index * DAY
        assert len(window["archives_sha256"]) == 48
        assert len(window["observations"]) == 4
        for n, obs in enumerate(window["observations"]):
            at = start + 1500 + n * 2000
            assert obs["probe"]["at_ms"] == obs["request"]["decision_ms"] == at
            assert len(obs["inputs"]) == 3 and not obs["withheld"]
            for row in obs["inputs"]:
                assert row["at_ms"] == at
                assert all(start <= ref["available_ms"] < at for ref in row["refs"])
                assert row["refs"][-1]["available_ms"] == at - 500
        for label, scenario in window["scenarios"].items():
            assert scenario["comparison"]["comparable"]
            trials = scenario["trials"]
            manifest = trials["probe"]["manifest"]
            for arm, trial in trials.items():
                m = trial["manifest"]
                assert m["archives"] == manifest["archives"]
                assert m["evidence_sha256"] == manifest["evidence_sha256"]
                assert m["policy"].endswith("provider-decisions-v2")
                assert m["start_aud"] == "50.00" and m["source"] == "synthetic"
                assert m["costs"] == manifest["costs"]
                perf = trial["performance"]
                assert perf["complete"] and perf["ticks"] == 43
                assert perf["max_interval_ms"] == 3_600_000
                assert perf["days"][0]["start_ms"] == start
                assert perf["days"][0]["end_ms"] == start + DAY - 1
                assert len(m["orders"]) == {"cash": 0, "passive": 1, "probe": 4}[arm]
                assert all("request" not in r for r in records(trial)[:3])
                fills = [r["outcome"] for r in records(trial)
                         if r.get("outcome", {}).get("status") == "filled"]
                assert len(fills) == len(m["orders"])
                assert all(f["observed_delay_ms"] == (500 if label == "baseline" else 1000)
                           for f in fills)
            assert trials["cash"]["performance"]["net_aud"] == "0.00"
            assert trials["passive"]["manifest"]["orders"] == manifest["orders"][:1]
        assert (window["scenarios"]["stress"]["trials"]["probe"]["manifest"]["orders"]
                == window["scenarios"]["baseline"]["trials"]["probe"]["manifest"]["orders"])
    compact = summary(walk, json.loads(reports["faults"]))
    assert compact["net_aud"]["holdout_1"]["baseline"]["probe"] == "0.00039014"
    assert compact["net_aud"]["holdout_1"]["stress"]["probe"] == "-0.03928470"
    assert compact["net_aud"]["holdout_2"]["baseline"]["probe"] == "-0.14322618"
    assert compact["net_aud"]["holdout_2"]["stress"]["probe"] == "-0.18275732"
    baseline, stress = walk["holdouts"]["baseline"], walk["holdouts"]["stress"]
    assert baseline["loss_days"] == 1 and stress["loss_days"] == 2
    assert baseline["ranges"]["excess_aud"]["passive"] == {
        "minimum": "-0.13534285", "maximum": "0.03520157",
    }


def test_hand_calculated_spread_fx_fees_and_conservative_exit(walk):
    trials = walk["windows"][0]["scenarios"]["baseline"]["trials"]
    probe, passive = trials["probe"], trials["passive"]
    buy, sale = (records(probe)[i]["outcome"] for i in (4, 8))
    # 0.060 * 100.01. Add 10 bps in USDT, convert at 1.500 and round FX fee up.
    assert buy["gross_usdt"] == "6.00060" and buy["exchange_fee_usdt"] == "0.00600060"
    assert buy["fx_aud"] == "1.500" and buy["fx_fee_aud"] == "0.00900991"
    assert buy["candidate_cash_delta_aud"] == "-9.01891081"
    # Sell at the bid 99.98 and convert the post-fee amount at 1.499, rounding down.
    assert sale["gross_usdt"] == "5.99880" and sale["candidate_cash_delta_aud"] == "8.97422578"
    a = probe["accounting"]
    assert a["cash_aud"] == "49.91062994" and a["realized_aud"] == "-0.08937006"
    assert a["fees_aud"] == "0.07197244240"
    assert Decimal(a["impact_usdt"]) == 0
    assert a["half_spread_usdt"] == "0.00120" and a["shortfall_usdt"] == "0.00240"
    assert probe["performance"]["max_drawdown_pct"] == "0.178740120000"
    held = passive["accounting"]
    assert held["positions"][BTC]["quantity"] == "0.060"
    assert held["cash_aud"] == "40.98108919" and Decimal(held["realized_aud"]) == 0
    # A hypothetical exit at 99.99 includes both fees. It is never posted as cash.
    assert held["exit_proceeds_aud"] == "8.97512338"
    assert passive["performance"]["last_equity_aud"] == "49.95621257"


def test_no_comparison_for_failed_pairs_or_missing_measurements(walk):
    window = walk["windows"][1]
    data = prepare(days()[1])
    scenario = window["scenarios"]["baseline"]
    trials = scenario["trials"]
    trials["passive"]["accounting"]["counts"].clear()
    assert _compare(data, trials)["reasons"] == ["no_passive_entry"]
    data.observations[0]["request"] = None
    assert "missing_inputs" in _compare(data, trials)["reasons"]
    scenario["comparison"] = _compare(data, trials)
    assert _holdouts(walk["windows"], "baseline") == {
        "expected": 2, "comparable": 1, "ranges": None, "loss_days": None,
    }


def test_later_market_changes_cannot_rewrite_earlier_requests_or_postings():
    window = faults()[3]
    original = prepare(window)
    for index in (3, 6):
        ticks = list(window.ticks)
        ticks[index] = replace(ticks[index], btc="100.50", eth="100.50")
        changed = prepare(replace(window, ticks=tuple(ticks)))
        assert original.observations[0] == changed.observations[0]
        assert original.influences_sha256 != changed.influences_sha256
        assert (replay_trial(original, "probe", BASE)["events"][:index]
                == replay_trial(changed, "probe", BASE)["events"][:index])
    # Even a receipt tied with the decision is too late for an input.
    first = original.observations[0]["inputs"]
    first[0]["refs"][0]["available_ms"] = window.probes[0].at_ms
    with pytest.raises(ValueError, match="misaligned"):
        _request(window.probes[0], first)


def test_stale_then_recovered_and_in_flight_uncertainty(cases):
    first, later = cases["stale"]["observations"]
    assert first["request"] is None and first["withheld"] == ["stale"] * 3
    assert later["request"] and not later["withheld"]
    trial = cases["unknown"]["trial"]
    events = records(trial)
    assert events[4]["outcome"]["status"] == "unresolved"
    assert events[5]["outcome"]["reasons"] == ["prior_uncertainty"]
    assert events[8]["outcome"]["status"] == "filled"
    assert not trial["performance"]["complete"] and trial["performance"]["net_aud"] is None


def test_constrained_liquidity_refusals_and_no_fictitious_fees(cases):
    partial = records(cases["partial"]["trial"])[4]["outcome"]
    assert partial["status"] == "partial"
    assert Decimal(partial["filled_quantity"]) == Decimal("0.060")
    assert partial["cancelled_quantity"] == "0.001"
    thin = cases["thin"]["trial"]
    assert records(thin)[4]["outcome"]["reasons"] == ["fok_unfilled"]
    assert Decimal(thin["accounting"]["fees_aud"]) == 0
    limits = records(cases["limits"]["trial"])
    assert limits[3]["decision"]["reasons"] == ["exposure_limit", "loss_limit"]
    assert limits[7]["decision"]["reasons"] == ["short_sale"]
    assert limits[3]["decision"]["assessment"]["allowance"] == "0.25000000"


def test_stops_and_suspensions_preserve_terminal_state(cases):
    suspension = records(cases["suspension"]["trial"])
    assert suspension[7]["decision"]["reasons"] == ["daily_suspension"]
    for name in ("drawdown", "emergency"):
        case = cases[name]
        trial = case["trial"]
        assert len(case["observations"]) == 2
        assert trial["status"] == "stopped" and trial["stop_reason"] == name
        assert sum("request" in r for r in records(trial)) == 1
        assert trial["performance"]["net_aud"] is None
    assert cases["emergency"]["trial"]["accounting"]["counts"]["aborted"] == 1
    assert cases["drawdown"]["trial"]["accounting"]["positions"][BTC]["quantity"] == "0.060"
    for name in ("unpriced", "pending", "midnight"):
        perf = cases[name]["trial"]["performance"]
        assert not perf["complete"] and not perf["days"]
        assert perf["net_aud"] is perf["max_drawdown_pct"] is None
    assert cases["pending"]["trial"]["pending"] is not None
    assert cases["unpriced"]["trial"]["accounting"]["exit_proceeds_aud"] is None
    rollover = cases["midnight"]["trial"]
    assert rollover["performance"]["boundary_missing"]
    assert records(rollover)[6]["decision"]["reasons"] == ["unknown_risk_state"]


def test_internal_input_substitution_and_bad_accounting_refused(cases):
    data = prepare(faults()[0])
    for change in (dict(orders=()), dict(observations=()), dict(window=faults()[1]),
                   dict(influences_sha256="0" * 64)):
        with pytest.raises(ValueError, match="changed backtest"):
            replay_trial(replace(data, **change), "probe", BASE)
    events = cases["partial"]["trial"]["events"]
    events[-1]["account"]["cash_aud"] = "50.00"
    with pytest.raises(ValueError, match="balance"):
        _accounting([(e["record"], e) for e in events])


def test_omitted_request_and_forged_observation_fail_even_under_a_new_digest(reports):
    data = json.loads(reports["faults"])
    case = data["cases"]["partial"]
    case["trial"]["manifest"]["orders"].clear()
    case["observations"][0]["inputs"][0]["value"] = "999"
    case["design"]["ticks"][0]["btc"] = "999.00"
    altered = encode(data).encode()
    with pytest.raises(ValueError, match="reproduction"):
        verify(altered, sha(altered), suite="faults")


def test_no_custom_source_or_schedule_and_no_truncated_evidence(reports):
    for value in ("historical", "live", None, b"faults", {}):
        with pytest.raises(ValueError):
            run(value)
    for bad in (b"", reports["faults"][:-1], b"a" * (MAX_BYTES + 1)):
        with pytest.raises(ValueError, match="evidence"):
            verify(bad, PINS["faults"], suite="faults")
    a, b, c = days()
    for invalid in ((a, b), (a, c, b), (a, replace(b, ticks=a.ticks), c),
                    (a, b, replace(c, probes=c.probes[1:]))):
        with pytest.raises(ValueError):
            _schedule(invalid)
