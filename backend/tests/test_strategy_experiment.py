"""The approved experiment must tell the same story as the individual risk ledgers."""

import json
import socket
from dataclasses import replace
from decimal import ROUND_FLOOR, Context, Decimal, Inexact, localcontext
from pathlib import Path

import pytest

from app.backtest.design import BASE, BTC, DAY, ETH
from app.backtest.replay import sha
from app.paper.history import encode
from app.strategies import experiment, run, verify
from app.strategies.fixtures import FIRST, HOLD_MS, MATURITY_MS, schedule
from app.strategies.simulation import alternative, benchmark, choose, sample, strategy
from scripts.dashboard_demo import project
from scripts.strategy_demo import PIN, summary


@pytest.fixture(scope="module")
def report():
    def refuse(*args, **kwargs):
        pytest.fail("unexpected network access")

    with pytest.MonkeyPatch.context() as guard:
        guard.setattr(socket, "socket", refuse)
        guard.setattr(socket, "getaddrinfo", refuse)
        with localcontext(Context(prec=3, rounding=ROUND_FLOOR, traps=[Inexact])):
            raw = run()
    assert sha(raw) == PIN
    return raw


def test_dashboard_matches_the_rebuilt_synthetic_evidence(report):
    ledger = Path(__file__).resolve().parents[2] / "frontend" / "src" / "ledger.json"
    assert ledger.read_text(encoding="ascii").encode("ascii") == project(report)


def test_clock_eligibility_and_full_audit(report):
    data = json.loads(report)
    assert data["source"] == "synthetic" and data["initial_aud"] == "50.00"
    assert data["activation"] is data["learning"] is False
    assert data["scored"] == ["continuation", "reversal", "mixed"]
    assert len(data["windows"]) == 4
    for index, day in enumerate(data["windows"]):
        start = FIRST + index * DAY
        assert len(day["archives_sha256"]) == 48
        assert len(day["inputs"]) == 4
        for at, assets in day["inputs"].items():
            assert set(assets) == {BTC, ETH}
            for symbol, rows in assets.items():
                for r in rows:
                    assert r["symbol"] == symbol and r["at_ms"] == int(at)
                    assert all(start <= ref["available_ms"] < int(at) for ref in r["refs"])
                    assert r["refs"][-1]["available_ms"] == int(at) - 500
        for name, scenario in day["scenarios"].items():
            assert scenario["comparison"]["comparable"]
            trials = scenario["trials"]
            assert len(trials) == 5
            assert all(t["performance"]["ticks"] == 44 for t in trials.values())
            assert all(t["manifest"]["source"] == "synthetic" for t in trials.values())
            assert all(t["manifest"]["start_aud"] == "50.00" for t in trials.values())
            for rule, choices in scenario["decisions"].items():
                orders = trials[rule]["manifest"]["orders"]
                assert len(choices) == 2
                for i, choice in enumerate(choices):
                    at = start + 1500 + i * 5000
                    assert choice["at_ms"] == at and "exit_reason" not in choice
                    selected = choice["selected"]
                    pair = [o for o in orders if at <= o["decision_ms"] <= at + HOLD_MS]
                    if selected is None:
                        assert not pair
                        continue
                    estimate = choice["estimates"][selected]
                    assert Decimal(estimate["edge_aud"]) > 0
                    buy, sell = pair
                    assert buy["symbol"] == sell["symbol"] == selected
                    assert buy["decision_ms"] == at and sell["decision_ms"] == at + HOLD_MS
                    assert buy["quantity"] == sell["quantity"] == "0.060"
                    assert Decimal(buy["limit"]["price"]) == Decimal(estimate["entry_usdt"])
                    assert buy["side"] == "buy" and sell["side"] == "sell"
                fills = [e["record"]["outcome"] for e in trials[rule]["events"]
                         if e["record"].get("outcome", {}).get("status") == "filled"]
                assert len(fills) == len(orders)
                assert all(o["observed_delay_ms"] == (500 if name == "baseline" else 1000)
                           for o in fills)
            alternatives = scenario["isolated_alternatives"]
            assert len(alternatives) == 4
            assert all(a["status"] == "closed" and a["horizon_ms"] == a["at_ms"] + MATURITY_MS
                       for a in alternatives)


def test_results_from_independently_priced_round_trips(report):
    data = json.loads(report)
    compact = summary(data)
    for label, rule, nets, factor in (
        ("baseline", "momentum", ["0.11707843", "-0.25093843", "-0.01775697"], "0.435729193726"),
        ("baseline", "reversion", ["-0.26889048", "0.15298251", "-0.02673298"], "0.517491101687"),
        ("stress", "momentum", ["0.07728678", "-0.29036178", "0.00"], "0.266174081176"),
        ("stress", "reversion", ["-0.30829586", "0.11315494", "0.00"], "0.367033602073"),
    ):
        assert [compact["net_aud"][day][label][rule] for day in data["scored"]] == nets
        stats = data["holdouts"][label]["arms"][rule]
        assert stats["round_trips"] == (5 if label == "baseline" else 4)
        assert stats["profit_factor"] == factor and stats["days_with_open_inventory"] == 0
        assert stats["loss_days"] == (2 if label == "baseline" else 1)
    mixed = data["windows"][-1]["scenarios"]
    assert mixed["baseline"]["decisions"]["momentum"][0]["estimates"][BTC][
        "edge_aud"] == "0.00737169"
    assert mixed["stress"]["decisions"]["momentum"][0]["estimates"][BTC][
        "edge_aud"] == "-0.01067531"
    hypothetical = mixed["stress"]["isolated_alternatives"]
    assert any(Decimal(a["net_aud"]) > 0 for a in hypothetical)
    for name in ("momentum", "reversion"):
        trial = mixed["stress"]["trials"][name]
        assert trial["manifest"]["orders"] == []
        assert trial["accounting"]["cash_aud"] == "50.00"


def test_changed_or_truncated_reports_cannot_verify(report):
    for raw in (report[:-1], b"", b"x" * (experiment.MAX_BYTES + 1), bytearray(report)):
        with pytest.raises(ValueError, match="evidence"):
            verify(raw, PIN)
    forged = json.loads(report)
    forged["windows"][1]["scenarios"]["baseline"]["decisions"]["momentum"].pop()
    raw = encode(forged).encode()
    with pytest.raises(ValueError, match="reproduction"):
        verify(raw, sha(raw))


def _short(changes=None):
    changes = changes or {}
    day = schedule()[1]
    return replace(day, ticks=tuple(replace(t, **changes.get(i, {}))
                                    for i, t in enumerate(day.ticks[:20])))


def test_future_liquidity_cannot_rewrite_a_decision():
    before, decisions, _ = strategy(sample(_short()), BASE, "momentum")
    changed, later, _ = strategy(sample(_short({4: {"ask_qty": "0.051"}})), BASE, "momentum")
    assert encode(decisions[0]) == encode(later[0])
    assert before["events"][:4] == changed["events"][:4]
    assert before["exit_reviews"][0]["exit_reason"] == "exit_requested"
    assert changed["exit_reviews"][0]["exit_reason"] == "no_fill"


def test_tied_stop_precedes_exit_and_inconsistent_exit_inputs_withhold():
    day = _short()
    halted = sample(replace(day, stop_ms=day.entries[0] + HOLD_MS))
    trial, _, _ = strategy(halted, BASE, "momentum")
    assert trial["stop_reason"] == "emergency" and len(trial["manifest"]["orders"]) == 1
    assert trial["exit_reviews"][0]["exit_reason"] == "stopped"
    gap = sample(_short({6: {"depth": False}}))
    trial, choices, missing = strategy(gap, BASE, "momentum")
    assert missing and choices[1]["reason"] == "still_holding"
    assert trial["exit_reviews"][0]["exit_reason"] == "missing_exit_inputs"


def test_modified_estimate_input_cannot_force_even_an_abstention():
    observed = sample(_short())
    first = observed.day.entries[0]
    observed.windows[first][BTC][3]["value"] = "-200"
    with pytest.raises(ValueError, match="changed strategy inputs"):
        strategy(observed, BASE, "momentum")
    with pytest.raises(ValueError, match="changed strategy inputs"):
        benchmark(observed, BASE, None)
    with pytest.raises(ValueError, match="changed strategy inputs"):
        alternative(observed, BASE, first, BTC)


def test_select_strongest_edge_and_stable_tie_order():
    day = _short()
    at = day.entries[0]
    for price, expected in (("99.00", BTC), ("98.50", ETH)):
        earlier = tuple(replace(t, eth=p) for t, p in zip(day.ticks, ("97", price, "100"),
                                                          strict=False))
        view = sample(replace(day, ticks=earlier + day.ticks[3:])).windows[at]
        assert choose("momentum", at, dict(reversed(view.items())), BASE)["selected"] == expected


def test_no_schedule_substitution_or_external_feed(monkeypatch):
    with pytest.raises(TypeError):
        run("historical")
    days = schedule()
    monkeypatch.setattr(experiment, "schedule", lambda: days[1:] + days[:1])
    with pytest.raises(ValueError, match="schedule"):
        run()
