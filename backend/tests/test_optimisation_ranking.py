import json
from decimal import Context, Decimal, Inexact, localcontext

import pytest

from app.optimisation.ranking import TRIALS, rank

EQUAL = (Decimal(4),) * 6


def test_retain_prior_when_each_alternative_fails_a_requirement():
    losses = dict.fromkeys(TRIALS, EQUAL)
    losses["full_all"] = (Decimal(2), Decimal(4)) * 3
    losses["return_all"] = (Decimal(5), Decimal(1)) * 3
    losses["book_all"] = tuple(map(Decimal, (5, 2, 2, 2, 2, 2)))
    result = rank(losses)
    assert (result["selected"], result["reason"]) == ("prior", "retain_prior")
    trials = result["trials"]
    assert [key for key in trials if trials[key]["eligible"]] == ["prior"]
    assert trials["full_all"]["failures"] == ["stress_not_better"]
    assert trials["return_all"]["failures"] == ["baseline_not_better", "worst_fold_worse"]
    assert trials["book_all"]["failures"] == ["worst_fold_worse"]
    assert trials["book_recent"]["failures"] == ["baseline_not_better", "stress_not_better"]


def test_minimise_worst_cost_then_total_then_declared_order():
    losses = dict.fromkeys(reversed(TRIALS), EQUAL)
    losses["full_all"] = (Decimal(0), Decimal(3)) * 3
    losses["return_all"] = (Decimal(2),) * 6
    losses["book_all"] = tuple(map(Decimal, (4, 2, 1, 1, 1, 1)))
    losses["book_recent"] = (Decimal(1), Decimal(4), Decimal(1), Decimal(1), Decimal(2), Decimal(1))
    result = rank(losses)
    assert (result["selected"], result["reason"]) == ("book_all", "robust_improvement")
    assert tuple(result["trials"]) == TRIALS
    assert result == json.loads(json.dumps(result, allow_nan=False))
    assert result["trials"]["book_all"] == dict(
        fold_sse=[f"{n}.{'0' * 24}" for n in (4, 2, 1, 1, 1, 1)],
        baseline_sse="6.000000000000000000000000", stress_sse="4.000000000000000000000000",
        worst_fold_sse="4.000000000000000000000000", eligible=True, failures=[],
    )


def test_selection_preserves_last_decimal_even_under_low_ambient_precision():
    losses = dict.fromkeys(TRIALS, EQUAL)
    for name, digit in (("full_all", "9"), ("book_recent", "8")):
        losses[name] = (Decimal("3." + "9" * 23 + digit),) * 2 + EQUAL[2:]
    with localcontext(Context(prec=2, traps=[Inexact])):
        result = rank(losses)
        assert result["selected"] == "book_recent"
        assert result["trials"]["full_all"]["baseline_sse"] == "11." + "9" * 24


def test_extreme_valid_sums_and_signed_zero():
    losses = dict.fromkeys(TRIALS, (Decimal(24),) * 6)
    losses["full_recent"] = (Decimal("-0"),) * 6
    result = rank(losses)
    assert result["selected"] == "full_recent"
    assert "-" not in json.dumps(result["trials"]["full_recent"])


@pytest.mark.parametrize("losses", [
    None, {}, list(zip(TRIALS, [EQUAL] * 7, strict=True)),
    dict.fromkeys((*TRIALS[:-1], "prior"), EQUAL), dict.fromkeys((*TRIALS, "extra"), EQUAL),
])
def test_require_all_and_only_predeclared_trials(losses):
    with pytest.raises(ValueError):
        rank(losses)


@pytest.mark.parametrize("bad", [
    None, list(EQUAL), EQUAL[:5], EQUAL + EQUAL,
    *((x, *EQUAL[1:]) for x in (
        0, 0.0, True, "1", Decimal("-1e-24"), Decimal("24.000000000000000000000001"),
        Decimal("1e-25"), Decimal("sNaN"), Decimal("NaN"), Decimal("Infinity"),
    )),
])
def test_invalid_fold_even_in_last_trial_blocks_the_entire_comparison(bad):
    losses = dict.fromkeys(TRIALS, EQUAL)
    losses[TRIALS[-1]] = bad
    with pytest.raises(ValueError):
        rank(losses)
