"""Offline research uses paired synthetic quotes only. Scores never represent fills."""

import json
from copy import deepcopy

import pytest

from app.watch_replay.research import HORIZON, MODELS, SYMBOLS, Research

BTC, ETH = SYMBOLS
EMPTY = {name: {} for name in MODELS}


def pair(btc=100.0, eth=20.0, friction=0.01):
    return {BTC: (btc, btc*(1-friction)), ETH: (eth, eth*(1-friction))}


def test_predict_before_label_update_and_score_only_at_maturity():
    fit = Research()
    for slot in range(17):
        assert fit.step(slot, pair()) == EMPTY
    for row in fit.summary():
        assert row["updates"] == 16
        assert row["pending"] == row["scored"] == 0
        assert row["accuracy_pct"] is row["mae_bps"] is None
    first = fit.step(17, pair())
    assert set(first) == {"logistic", "ridge", "forest", "ensemble"}
    assert first["forest"][BTC] == pytest.approx(-0.01)
    for row in fit.summary():
        assert row["latest"][BTC]["revision"] == 8
        assert row["latest"][BTC]["cost_bps"] == pytest.approx(100)
        assert row["latest"][BTC]["predicted_net"] == first[row["id"]][BTC]
        assert row["updates"] == 18 and row["scored"] == 0 and row["pending"] == 2
    for slot in range(18, 22):
        fit.step(slot, pair())
    assert all(r["scored"] == 0 and r["pending"] == 10 for r in fit.summary())
    # Mutating a returned dictionary must not rewrite a saved prediction.
    frozen = deepcopy(first)
    first["forest"][BTC] = 0.25
    fit.step(22, pair(btc=105))
    for row in fit.summary():
        predicted = frozen[row["id"]]
        errs = (abs(predicted[BTC]-(105*0.99/100-1)), abs(predicted[ETH]+0.01))
        assert row["scored"] == 2 and row["pending"] == 10
        assert row["mae_bps"] == pytest.approx(sum(errs)*5000)
        assert row["accuracy_pct"] == 50
        assert row["assets"][BTC]["conditions"]["flat"]["scored"] == 1
        assert row["assets"][BTC]["conditions"]["rising"]["scored"] == 0


@pytest.mark.parametrize("explicit", [True, False])
def test_discard_outcomes_at_or_across_any_gap(explicit):
    fit = Research()
    for slot in range(22):
        fit.step(slot, pair())
    if explicit:
        assert fit.step(22, {}) == EMPTY
    for slot in range(23, 27):
        assert fit.step(slot, pair()) == EMPTY
        for r in fit.summary():
            assert r["discarded"] == 10
            assert r["scored"] == r["pending"] == 0
            assert r["updates"] == 26
            assert r["latest"][ETH]["predicted_net"] is None
    for slot in range(27, 32):
        predicted = fit.step(slot, pair())
        assert all(set(v) == set(SYMBOLS) for v in predicted.values())
        assert all(row["updates"] == 26 and row["scored"] == 0 for row in fit.summary())
    fit.step(32, pair())
    assert all(row["scored"] == 2 and row["updates"] == 28 for row in fit.summary())


def test_deterministic_prefix_future_change_and_asset_isolation():
    def run(shock):
        fit = Research()
        history = []
        for n in range(120):
            forecasts = fit.step(n, pair(btc=100+(n % 7)+(shock if n >= 90 else 0), eth=20+n))
            if n >= 17:
                for s in SYMBOLS:
                    assert all(-1 <= forecasts[k][s] <= 1 for k in MODELS)
                    components = [forecasts[k][s] for k in ("logistic", "ridge", "forest")]
                    assert forecasts["ensemble"][s] == pytest.approx(sum(components)/3)
            history.append(forecasts)
        report = fit.summary()
        json.dumps(report, allow_nan=False)
        for row in report:
            assert row["version"] == row["id"] + "@1"
            assert row["scored"] == 2*(120-17-HORIZON)
            assert row["pending"] == 2*HORIZON
            assert row["explanation"]
        return history, report

    plain, base = run(0)
    assert (plain, base) == run(0)
    changed, altered = run(10)
    assert plain[:90] == changed[:90] and plain[90:] != changed[90:]
    for row, other in zip(base, altered, strict=True):
        assert row["assets"][ETH] == other["assets"][ETH]
        assert row["assets"][BTC] != other["assets"][BTC]


def test_unclipped_errors_preserve_large_losses_and_gains():
    fit = Research()
    for n in range(22):
        fit.step(n, pair(friction=0))
    fit.step(22, pair(btc=300, eth=10, friction=0))
    for row in fit.summary():
        # Earlier forecasts were zero. Actual hypothetical returns +200% and -50%.
        assert row["mae_bps"] == pytest.approx(12500)
        assert row["correct"] == 1


def test_invalid_data_cannot_advance_or_replace_a_slot():
    fit = Research()
    for n in range(20):
        fit.step(n, pair())
    before = fit.summary()
    for slot in (19, 0, -1, True, 20.0):
        with pytest.raises(ValueError):
            fit.step(slot, pair())
    for invalid in ({BTC: (1, 1)}, {**pair(), "OTHER": (5, 4)}, pair(btc=float("nan")),
                    pair(eth=float("inf")), pair(friction=-0.1), pair(eth=0),
                    pair(btc=True), {**pair(), ETH: [2, 1]}):
        with pytest.raises(ValueError):
            fit.step(20, invalid)
    assert fit.summary() == before
    assert fit.step(20, pair()) != EMPTY
