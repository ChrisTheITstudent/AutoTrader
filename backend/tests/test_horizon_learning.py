"""Paired synthetic AUD quotes. A forecast never supplies a fill."""

import json
from copy import deepcopy

import pytest

from app.horizons import learning
from app.horizons.entry import _forecasts
from app.horizons.learning import HISTORY, HORIZONS, Study
from app.watch_replay.research import MODELS, SYMBOLS, Research

BTC, ETH = SYMBOLS


def quote(btc=100, eth=100, cost=1):
    return {BTC: (btc, btc-cost), ETH: (eth, eth-cost)}


def run(n=24, *, origin=0):
    s = Study()
    for i in range(n):
        s.step(origin+i*2000, quote())
    return s


def row(s, seconds=10, symbol=BTC):
    return next(r for r in s.view()["rows"] if r["seconds"] == seconds and r["symbol"] == symbol)


def test_empty_history_warm_up_and_first_due_time():
    s = run(4)
    v = s.view()
    assert v["next_ms"] is None and len(v["rows"]) == 20
    assert {r["seconds"] for r in v["rows"]} == {
        5, 10, 30, 60, 120, 300, 900, 1800, 3600, 14400
    }
    for r in v["rows"]:
        assert r["next_ms"] is None and r["pending"] == 0
        for m in r["models"]:
            assert m["scored"] == 0
            assert m["mae_bps"] is m["forecast_bps"] is m["revision"] is None
            assert m["flat_mae_bps"] is m["rolling_mae_bps"] is None
            assert m["mean_signal_bps"] is m["mean_all_bps"] is None
    s.step(8000, quote())
    assert s.view()["next_ms"] == 13000
    assert row(s, 5)["pending"] == 1
    assert row(s, 14400)["next_ms"] == 14_408_000


def test_exact_ten_seconds_reproduces_original_delayed_fit_on_regular_prices():
    s, reference = Study(), Research()
    for i in range(84):
        pair = quote(99+i % 5, 152-i % 8)
        original = reference.step(i, pair)
        s.step(i*2000, pair)
        if i < 15:
            continue
        for sym in SYMBOLS:
            summary = row(s, 10, sym)
            for m, ref in zip(summary["models"], reference.summary(), strict=True):
                assert m["id"] == ref["id"]
                asset = ref["assets"][sym]
                assert summary["updates"] == asset["updates"]
                assert summary["positive"] == asset["wins"]
                if sym not in original[m["id"]]:
                    assert m["forecast_bps"] is None
                else:
                    assert m["revision"] == asset["latest"]["revision"]
                    assert m["forecast_bps"] == original[m["id"]][sym]*10000
                for condition, detail in m["conditions"].items():
                    old = asset["conditions"][condition]
                    assert detail["scored"] == old["scored"]
                    assert detail["tp"]+detail["tn"] == old["correct"]
                    if old["scored"]:
                        assert detail["mae_bps"] == pytest.approx(old["mae_bps"])


@pytest.mark.parametrize("dt,accepted", [(0, True), (1, True), (2000, True), (2001, False)])
def test_jitter_uses_the_first_sample_at_or_after_due_time_within_tolerance(dt, accepted):
    s = run(7)
    # 8 s origin, 13 s due. A 12 s reading is too early.
    assert not row(s, 5)["updates"]
    s.step(13000+dt, quote(101))
    r = row(s, 5)
    # At 15 s both the 8 s and the 10 s origins are due. Never double-use an origin.
    assert r["updates"] == int(accepted)+int(dt >= 2000)
    assert r["discarded"] == int(not accepted)
    assert r["positive"] == 0
    assert row(s, 10)["updates"] == 0


@pytest.mark.parametrize("seconds", HORIZONS)
def test_all_horizons_mature_never_early_and_preserve_overlapping_targets(seconds, monkeypatch):
    # Run each clock separately so the four-hour case does not also replay all
    # shorter histories. The other scenarios exercise simultaneous horizons.
    monkeypatch.setattr(learning, "HORIZONS", (seconds,))
    s = Study()
    samples = 2*((seconds+1)//2)+19
    for i in range(samples):
        s.step(i*2000, quote(btc=100+i, eth=20000-i))
    report = s.view()
    json.dumps(report, allow_nan=False)
    assert {r["seconds"] for r in report["rows"]} == {seconds}
    for r in report["rows"]:
        ticks = (r["seconds"]+1)//2
        assert r["pending"] == ticks
        assert r["updates"] == samples-4-ticks
        assert r["discarded"] == 0
        assert r["positive"] == (r["updates"] if r["symbol"] == BTC else 0)
        for m in r["models"]:
            assert m["scored"] == r["updates"]-ticks-8
            assert m["tp"]+m["fp"]+m["tn"]+m["fn"] == m["scored"]
            assert m["tp"]+m["fn"] == (m["scored"] if r["symbol"] == BTC else 0)
            assert len(m["history"]) == min(m["scored"], HISTORY)
            for h in m["history"]:
                assert h["at_ms"]-h["start_ms"] == ticks*2000
                assert h["revision"] == h["start_ms"]//2000-4-ticks
                assert h["segment"] == 0

    # Seven scores cannot unlock an entry. The next tick supplies the eighth
    # score at the documented ideal time, independently of the pattern or margin.
    assert all(seconds not in _forecasts(s, coin) for coin in SYMBOLS)
    s.step(samples*2000, quote(btc=100+samples, eth=20000-samples))
    assert all(seconds in _forecasts(s, coin) for coin in SYMBOLS)
    assert all(s.pattern(coin, seconds) is not None for coin in SYMBOLS)
    expected_seconds = (50, 58, 98, 158, 278, 638, 1838, 3638, 7238, 28838)
    assert samples*2 == expected_seconds[HORIZONS.index(seconds)]


@pytest.mark.parametrize("explicit", [True, False])
def test_gap_cancels_pending_targets_but_preserves_fit_and_previous_scores(explicit):
    s = run(27)
    before = row(s)
    if explicit:
        s.step(54000, {})
    s.step(56000, quote(105))
    restored = row(s)
    assert restored["discarded"] == before["pending"] == 5
    assert restored["updates"] == before["updates"]
    assert restored["models"][0]["scored"] == before["models"][0]["scored"]
    assert restored["models"][0]["forecast_bps"] is None
    assert restored["next_ms"] is None and s.view()["next_ms"] is None
    assert row(s, 14400)["discarded"] == 23
    for t in range(58000, 74001, 2000):
        s.step(t, quote(105))
    after = row(s)
    assert after["updates"] == before["updates"]+1
    assert after["positive"] == 0
    assert after["models"][0]["history"][-1]["segment"] == 1


def test_measures_false_positive_and_missed_signals_against_flat_and_cash_controls():
    s = run(22)
    initial = row(s)["models"][2]
    assert initial["scored"] == 0 and initial["forecast_bps"] < 0
    s.step(44000, quote(btc=110))
    first = row(s)["models"][2]
    assert first["fn"] == 1 and first["tp"] == first["tn"] == first["fp"] == 0
    assert first["cash_correct"] == 0 and first["cash_bps"] == 0
    assert first["mean_all_bps"] == pytest.approx(900)
    assert first["mean_signal_bps"] is None
    assert first["mae_bps"] == pytest.approx(1000)
    assert first["forecast_bps"] == initial["forecast_bps"]
    assert first["flat_mae_bps"] == pytest.approx(1000)
    assert first["conditions"]["flat"]["fn"] == 1
    assert first["conditions"]["rising"]["fn"] == 0
    assert row(s, 10, ETH)["models"][2]["tn"] == 1
    for i in range(23, 95):
        s.step(i*2000, quote(btc=100+i if i < 80 else 80))
    m = row(s)["models"][2]
    assert m["tp"] > 0 and m["fn"] > 0 and m["fp"] > 0
    assert m["mean_signal_bps"] < m["mean_all_bps"]
    assert m["rolling_mae_bps"] == pytest.approx(
        sum(abs(h["actual_bps"]-h["forecast_bps"]) for h in m["history"])/HISTORY)
    assert m["rolling_flat_mae_bps"] != m["flat_mae_bps"]


def test_always_predict_loss_achieves_full_accuracy_without_opportunities():
    s = run(55)
    for m in row(s)["models"]:
        assert m["scored"] == m["tn"] == m["cash_correct"] == 33
        assert m["flat_mae_bps"] == 0
        assert m["mean_signal_bps"] is None
        assert m["mean_all_bps"] == pytest.approx(-100)
        assert m["tp"] == m["fp"] == m["fn"] == 0


def test_immutable_outputs_and_target_errors_use_unclipped_net_returns():
    s = run(22)
    s.step(44000, quote(301))
    output = s.view()
    expected = deepcopy(output)
    assert row(s)["models"][0]["history"][0]["actual_bps"] == 20000
    output["rows"][0]["models"][0]["history"][0]["actual_bps"] = 75
    output["rows"][0]["models"].clear()
    assert expected == s.view()
    assert row(s)["models"][2]["conditions"]["flat"]["mae_bps"] == pytest.approx(20100)


def test_reproducible_market_isolation_and_current_quote_cannot_change_earlier_predictions():
    a, b = run(60), run(60)
    assert a.view() == b.view()
    before = row(a)
    a.step(120000, quote(200))
    b.step(120000, quote(21))
    assert row(a, 10, ETH) == row(b, 10, ETH)
    for i in range(len(MODELS)):
        left = row(a)["models"][i]["history"][-1]
        right = row(b)["models"][i]["history"][-1]
        assert left["forecast_bps"] == right["forecast_bps"]
        assert left["actual_bps"] != right["actual_bps"]
        assert left["start_ms"] < before["next_ms"] == left["at_ms"]


@pytest.mark.parametrize("at,prices", [
    (-1, quote()), (True, quote()), (50000.0, quote()), (46000, quote()),
    (48000, quote(cost=-1)), (48000, quote(btc=float("nan"))),
    (48000, quote(eth=float("inf"))), (48000, {BTC: (5, 4)}),
    (48000, {**quote(), "SOLUSDT": (10, 9)}), (48000, quote(btc=False)),
])
def test_bad_observation_cannot_mutate_saved_state(at, prices):
    s = run()
    before = s.view()
    with pytest.raises(ValueError):
        s.step(at, prices)
    assert s.view() == before


def test_multiple_samples_in_a_single_interval_cannot_grow_pending_memory():
    s = Study()
    s.step(1999, quote())
    s.step(2000, quote())
    with pytest.raises(ValueError):
        s.step(3999, quote())
    s.step(4000, quote())
