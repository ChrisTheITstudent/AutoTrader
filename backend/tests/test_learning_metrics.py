from decimal import ROUND_DOWN, Context, Inexact, localcontext

import pytest

from app.learning.metrics import drift, score

HIT = ("0.000000000000", False)
MISS = ("1.000000000000", False)


def test_binary_forecast_scores_and_strict_cutoff():
    rows = (
        ("0.800000000000", True), ("0.750000000000", False),
        ("0.500000000000", True), ("0.250000000000", False),
    )
    assert score(rows) == dict(
        n=4, wins=2, brier="0.228750000000", accuracy="0.500000000000",
        mean_probability="0.575000000000", win_rate="0.500000000000",
        confusion=dict(tp=1, fp=1, tn=1, fn=1),
    )


def test_no_forecasts_cannot_imply_perfect_accuracy_or_zero_error():
    result = score(())
    assert result["n"] == result["wins"] == sum(result["confusion"].values()) == 0
    for key in ("brier", "mean_probability", "accuracy", "win_rate"):
        assert result[key] is None


@pytest.mark.parametrize("bad", [
    None, [HIT], (list(HIT),), (("0.000000000000",),), ((*HIT, 0),),
    ((0.5, True),), (("0.5", True),), (("1.000000000001", False),),
    (("-0.000000000000", True),), (("0.00000000000\uff10", True),), (("NaN", True),),
    ((HIT[0], None),), ((HIT[0], 1),),
])
def test_invalid_evidence_is_rejected_even_in_small_blocks(bad):
    with pytest.raises(ValueError):
        score(bad)
    with pytest.raises(ValueError):
        drift((), bad)
    with pytest.raises(ValueError):
        drift(bad, ())


def test_insufficient_block_is_never_stable_or_alert():
    for m, n in ((0, 16), (15, 16), (16, 15)):
        result = drift((HIT,) * m, (MISS,) * n)
        assert result["status"] == "insufficient" and result["rise"] is None
        assert (result["reference_n"], result["observed_n"]) == (m, n)


def test_exact_threshold_and_unequal_block_sizes():
    before = (HIT,) * 16
    after = (HIT,) * 18 + (MISS,) * 2
    assert drift(before, after) == dict(
        status="alert", reference_n=16, observed_n=20, minimum_n=16,
        threshold="0.100000000000", reference_brier="0.000000000000",
        observed_brier="0.100000000000", rise="0.100000000000",
    )
    reverse = drift(after, before)
    assert reverse["status"] == "stable" and reverse["rise"] == "-0.100000000000"
    near = drift(before, (*after[:-1], ("0.999999999999", False)))
    assert near["rise"] == near["threshold"] and near["status"] == "stable"


def test_scores_ignore_ambient_decimal_settings():
    with localcontext(Context(prec=2, rounding=ROUND_DOWN, traps=[Inexact])):
        rows = (MISS, MISS, HIT) * 6
        assert score(rows)["brier"] == "0.666666666667"
        result = drift((HIT,) * 16, rows)
        assert result["status"] == "alert" and result["rise"] == "0.666666666667"
