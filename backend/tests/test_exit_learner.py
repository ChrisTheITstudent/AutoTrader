"""Matched, completed synthetic sales only. No data feed or model deployment."""

from dataclasses import FrozenInstanceError, replace
from decimal import ROUND_FLOOR, Context, Inexact, localcontext
from decimal import Decimal as D
from itertools import product
from typing import Any, cast

import pytest

from app.exits.learner import Model, Sample, fit, score

FALL = Sample(0, 1000, 2500, D(".04"), D("-.02"), D(".035"), D(".01"))
RISE = Sample(1, 4000, 5500, D(".03"), D(".01"), D(".029"), D(".036"))
TRAIN = (
    FALL,
    replace(FALL, at=1500, mature=3000),
    RISE,
    replace(RISE, at=4500, mature=6000),
    replace(RISE, at=5000, mature=6500, net=D("-.03")),
)
TEST = (
    replace(FALL, episode=2, at=7000, mature=8500),
    replace(RISE, episode=2, at=7500, mature=9000, wait=RISE.sell),
    replace(FALL, episode=3, at=9500, mature=11000, net=D("0")),
)


def test_conditional_probabilities_and_paired_brier_errors() -> None:
    # Prior (2+1)/(5+2) = 3/7. Test forecasts are 3/4, 1/4, 3/7. Labels are 1, 0, 1.
    with localcontext(Context(prec=3, rounding=ROUND_FLOOR, traps=[Inexact])):
        model = fit(TRAIN, 7000)
        assert model.prior == D("0.428571428571")
        assert model.predict(FALL.net, FALL.move) == D(".75")
        assert model.predict(RISE.net, RISE.move) == D(".25")
        assert model.predict(D("-1"), RISE.move) == model.prior  # one match
        assert model.predict(D("0"), FALL.move) == model.prior  # no matches
        assert score(model, TEST) == {
            "train": 5, "test": 3, "worse": 2, "prior": "0.428571",
            "brier": "0.150510", "baseline": "0.278912", "neutral": "0.250000",
        }


def test_all_nine_feature_cells_are_distinct_and_zero_is_neutral() -> None:
    states = tuple(product((D("-1"), D("-0"), D("1")), repeat=2))
    rows = tuple(
        replace(FALL, net=net, move=move, at=100*i+j+1, mature=100*i+j+3,
                wait=D("-1") if j < i else FALL.sell)
        for i, (net, move) in enumerate(states)
        for j in range(8)
    )
    model = fit(rows, 1000)
    assert model.cells == tuple((i, 8) for i in range(9))
    for i, (net, move) in enumerate(states):
        assert model.predict(net * 2, move * 3) == D(i + 1) / 10


def test_later_outcomes_cannot_change_predictions_or_earlier_fit() -> None:
    model = fit(TRAIN, 7000)
    original = score(model, TEST)
    changed = (*TEST[:-1], replace(TEST[-1], wait=D("1")))
    assert score(model, changed)["brier"] != original["brier"]
    assert score(model, TEST) == original
    assert model == fit(TRAIN, 7000)
    with pytest.raises(FrozenInstanceError):
        model.last_episode = 2  # type: ignore[misc]


def test_overlap_immature_mixed_or_repeated_rows_are_refused() -> None:
    model = fit(TRAIN, 7000)
    for cutoff in (6500, 6499, 0, True, 7000.0):
        with pytest.raises(ValueError):
            fit(TRAIN, cast(int, cutoff))
    for rows in (
        (), TEST[::-1], (TEST[0], TEST[0]), (replace(TEST[0], at=6999),),
        (replace(TEST[0], episode=1),), (TEST[0], replace(TEST[1], episode=1)),
        (replace(TEST[0], mature=TEST[0].at),),
    ):
        with pytest.raises(ValueError):
            score(model, rows)
    with pytest.raises(ValueError, match="mature"):
        fit((replace(FALL, mature=7000), RISE), 7000)
    with pytest.raises(ValueError):
        fit((), 7000)


def test_malformed_features_and_outcomes_fail_closed() -> None:
    model = fit(TRAIN, 7000)
    for bad in (None, True, 0, 0.1, "1", D("NaN"), D("Infinity"), D("-Infinity")):
        for key in ("net", "move", "wait", "sell"):
            with pytest.raises(ValueError):
                fit((replace(FALL, **{key: cast(Any, bad)}),), 7000)
            with pytest.raises(ValueError):
                score(model, (replace(TEST[0], **{key: cast(Any, bad)}),))
    for key in ("episode", "at", "mature"):
        for value in (-1, True, 2.5):
            with pytest.raises(ValueError):
                fit((replace(FALL, **{key: cast(Any, value)}),), 7000)


def test_invalid_counts_and_mutable_models_are_rejected() -> None:
    for cells in (((0, 0),), ((0, 0),) * 9, ((1, 0),) * 9, ((True, 1),) * 9,
                  ((2, 2000),) * 9, [(0, 1)] * 9, ([0, 1],) * 9):
        with pytest.raises(ValueError):
            Model(7000, 1, cast(Any, cells))
