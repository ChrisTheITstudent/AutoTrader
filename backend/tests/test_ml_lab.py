"""Synthetic-only, paired ML forecasting, timing, accounting and policy checks."""

import json
from dataclasses import replace
from decimal import Decimal as D
from pathlib import Path

import pytest

from app.ml_lab.comparison import DESCRIPTIONS, alert, score
from app.ml_lab.design import (
    ASSETS,
    BASE,
    BUY,
    FIRST,
    HORIZONS,
    SPLIT,
    STRESS,
    TEST,
    TRAIN,
    examples,
    label,
    observe,
    tape,
)
from app.ml_lab.experiment import freeze
from app.ml_lab.forecasts import ADJUST, Estimate, Fit, explain, outcome, validate
from app.ml_lab.ledger import matrix
from app.ml_lab.policy import Policy, choose, entry, sell
from scripts import ml_comparison

FILE = Path(__file__).resolve().parents[2] / "frontend" / "src" / "ml.json"
ZERO = (0.0,) * 6
RISE = (*ZERO[:3], 0.5, 0.0, 0.0)


def test_reproduces_all_fits_and_verified_ledgers() -> None:
    report = ml_comparison.check()
    assert report["status"] == "verified" and report["initial"] == "50.00"
    assert report["credit"] == 0 and report["source"] == "synthetic"
    a, b = report["profiles"]
    assert a["evidence"] != b["evidence"] and a["frozen"] != b["frozen"]
    assert a["matched"] == b["matched"] == 120 and a["unmatched"] == b["unmatched"] == 24


def test_refuse_altered_study(monkeypatch) -> None:
    monkeypatch.setattr(ml_comparison, "run", lambda: "{}")
    with pytest.raises(ValueError, match="unverified"):
        ml_comparison.check()


def test_no_crossed_pairs_late_labels_or_missing_training_history() -> None:
    rows = examples(0, TRAIN, BASE)
    validate(rows, 0, TRAIN)
    for bad in (
        rows[1:], rows[::-1], rows + rows[:2],
        (*rows[:-1], replace(rows[-1], mature=FIRST + TRAIN * 86_400_000)),
        (*rows[:-1], replace(rows[-1], net=(None, D(1), D(1)))),
        (*rows[:-1], replace(rows[-1], x=(*ZERO[:-1], float("nan")))),
    ):
        with pytest.raises(ValueError):
            validate(bad, 0, TRAIN)
    with pytest.raises(ValueError):
        tape(True)


def test_time_and_liquidity_fail_closed() -> None:
    path = tape(0)
    observe(path[:5], ASSETS[0], FIRST + BUY)
    for bad in (path[:4], path[:6], (replace(path[0], depth=False), *path[1:])):
        with pytest.raises(ValueError):
            observe(bad, ASSETS[0], FIRST + BUY)
    for fault in ({"orders_known": False}, {"ask_qty": "0.051"}, {"depth": False}):
        changed = (*path[:6], replace(path[6], **fault), *path[7:])
        with pytest.raises(ValueError):
            matrix(0, changed, STRESS)
    with pytest.raises(ValueError):
        label(0, path, "unlisted", BASE)


def test_magnitude_probability_and_neutral_feature_explanation() -> None:
    def predictor(x):
        return Estimate(D(str(x[3])), D(".03"), D(".8"))

    fit = Fit("Fixture", (predictor,) * 3)
    d = choose(fit, (ZERO, RISE))
    assert (d.enter, d.asset, d.h) == (True, 1, 0)
    assert d.driver == "Latest move" and d.impact == D(".5")
    assert not choose(fit, (ZERO, ZERO)).enter
    assert explain(fit, ZERO, 0) == (None, None)
    with pytest.raises(ValueError):
        choose(fit, (ZERO,))
    trial = replace(examples(0, 1, BASE)[0], x=RISE, net=(D(".4"), D("-.05"), None))
    scores = score(fit, (trial,))
    assert scores.n == 2 and scores.mae == D(".295")
    assert scores.brier == D(".34")
    assert scores.gain_error == D(".3") and scores.loss_error == D(".025")
    with pytest.raises(ValueError):
        outcome(trial, 2)


def test_one_bias_correction_is_frozen_before_independent_reference() -> None:
    study = freeze(BASE)
    frozen = study.seal()
    assert study.reference[0].index == TRAIN + ADJUST
    assert study.reference[-1].index == SPLIT - 1
    blend, corrected, hybrid = study.fits[-3:]
    rows = examples(TRAIN, ADJUST, BASE)
    for h in range(3):
        residual = sum(outcome(r, h) - blend.predict(r.x, h).net for r in rows)
        assert abs(residual / len(rows) - corrected.correction[h]) < D("1e-20")
        assert corrected.predict(RISE, h).probability == blend.predict(RISE, h).probability
        assert hybrid.predict(RISE, h) == blend.predict(RISE, h)
    # The simultaneous entry tick and all later moves can change outcomes only.
    path = tape(SPLIT)
    new = path[:5] + tuple(replace(t, btc="98.00") for t in path[5:])
    original, changed = (label(SPLIT, t, ASSETS[0], BASE) for t in (path, new))
    assert original.x == changed.x and original.net != changed.net
    for fit in study.fits:
        assert choose(fit, (original.x, ZERO)) == choose(fit, (changed.x, ZERO))
        score(fit, (changed,))
    assert study.seal() == frozen


def test_deterioration_needs_both_conditions() -> None:
    assert alert(D(".031"), D(".02"))
    assert not alert(D(".03"), D(".02"))
    assert not alert(D(".008"), D(".001"))
    assert alert(D(".011"), D(".001"))


def test_policy_uses_only_current_observation_and_never_exceeds_deadline() -> None:
    buy = (((1, 0), D(0), D(".1")),)
    wait = (((1, 1), D(".03"), D(".08")),)
    policy = Policy(buy, (wait, wait))
    assert entry(policy, (ZERO, RISE)) == 1
    assert entry(policy, (ZERO, ZERO)) is None
    assert not sell(policy, (D(".05"),))
    assert sell(policy, (D(".05"), D(".01")))
    assert not sell(policy, (D(".05"), D(".06")))
    assert sell(policy, (D(".05"), D(".06"), D(".07")))
    with pytest.raises(ValueError):
        sell(policy, ())


def test_independent_account_outcomes_include_missed_sales_and_abstentions() -> None:
    data = json.loads(FILE.read_bytes())
    for p, cost in zip(data["profiles"], (BASE, STRESS), strict=True):
        assert tuple(row["name"] for row in p["accounts"]) == tuple(DESCRIPTIONS)
        for row in p["accounts"]:
            cases = row["cases"]
            assert [c["id"] for c in cases] == list(range(1, TEST + 1))
            assert D(row["mean"]) == round(sum(D(c["net"]) for c in cases) / TEST, 8)
            for i, c in enumerate(cases, SPLIT):
                if c["status"] in ("Skipped", "Cash"):
                    assert D(c["net"]) == D(c["fees"]) == 0
                if c["seconds"] is None:
                    continue
                r = label(i, tape(i), c["symbol"] + "USDT", cost)
                expected = r.net[HORIZONS.index(c["seconds"])]
                if expected is None:
                    assert c["actual"] is None and c["status"] in ("Skipped", "Unfilled")
                else:
                    assert D(c["actual"]) == expected
                    if c["status"] == "Sold":
                        assert D(c["net"]) == expected
                if c["predicted"] is not None:
                    assert abs(D(c["predicted"]) - D(c["gain"]) + D(c["loss"])) <= D("1e-8")
