"""Hand-settled, fabricated labels isolate the economic diagnostic from model fitting."""

import json
from dataclasses import replace
from decimal import Decimal, localcontext

import pytest

from app.influences.registry import SYMBOLS
from app.learning.data import FIRST, Block, Features, Outcome
from app.optimisation.diagnostic import describe

LOW = "0.500000000000"
HIGH = "0.500000000001"
TOP = "1.000000000000"
SKIP = (LOW, LOW) * 12
PAIR = (HIGH, LOW, HIGH, TOP) + SKIP[4:]


@pytest.fixture
def block() -> Block:
    features = tuple(
        Features(t, s, ("0", "0"), (t - 1000, t - 500, t - 500), "synthetic")
        for t in range(FIRST + 1500, FIRST + 60000, 5000) for s in SYMBOLS
    )

    def labels(case: str, lag: int, proceeds: tuple[str, str]) -> tuple[Outcome, ...]:
        result = []
        for i, feature in enumerate(features):
            t = feature.at_ms
            amount = proceeds[i % 2]
            net = Decimal(amount) - Decimal("9.00000000")
            result.append(Outcome(
                t, feature.symbol, case, t + 3000, t + lag, t + 2000 + lag,
                "100.00", "100.50", "9.00000000", amount, str(net), net > 0,
            ))
        return tuple(result)

    return Block(
        0, features, labels("baseline", 500, ("9.03000001", "8.97999999")),
        labels("stress", 1000, ("9.00000000", "8.96000000")), "t", ("a",), "m",
    )


def test_diagnostic_one_per_instant_with_net_costs_and_cash_comparison(block: Block) -> None:
    with localcontext() as ctx:
        ctx.prec = 2
        result = describe(block, "baseline", PAIR)
    assert json.loads(json.dumps(result, allow_nan=False)) == result
    assert result["selected"] == 2 and result["abstained"] == 10
    assert len(result["instants"]) == 12
    assert [x["symbol"] for x in result["instants"]] == [*SYMBOLS] + [None] * 10
    assert [x["net_aud"] for x in result["instants"][:2]] == ["0.03000001", "-0.02000001"]
    assert result["wins"] == result["losses"] == 1
    assert result["gross_profit_aud"] == "0.03000001"
    assert result["gross_loss_aud"] == "0.02000001"
    assert result["net_aud"] == "0.01000000" and result["cash_net_aud"] == "0.00000000"
    assert result["profit_factor"] == "1.499999750000"

    stress = describe(block, "stress", PAIR)
    assert [x["symbol"] for x in stress["instants"]] == [x["symbol"] for x in result["instants"]]
    assert stress["flat"] == stress["losses"] == 1 and stress["wins"] == 0
    assert stress["net_aud"] == "-0.04000000" and stress["profit_factor"] == "0.000000000000"


def test_diagnostic_abstains_on_ties_and_threshold_and_never_invents_losses(block: Block) -> None:
    result = describe(block, "baseline", (TOP, TOP, LOW, "0.000000000000") + SKIP[4:])
    assert result["selected"] == 0 and result["abstained"] == 12
    assert result["instants"][0]["reason"] == "tie"
    assert result["instants"][1]["reason"] == "below_or_at_cutoff"
    assert result["net_aud"] == result["cash_net_aud"]
    assert result["profit_factor"] is None
    gains = describe(block, "baseline", (TOP, HIGH) * 12)
    assert gains["wins"] == gains["selected"] == 12
    assert gains["net_aud"] == "0.36000012" and gains["profit_factor"] is None


@pytest.mark.parametrize("forecasts", [
    SKIP[:-1], SKIP + (LOW,), list(SKIP), (True,) + SKIP[1:],
    ("0.5",) + SKIP[1:], ("1.000000000001",) + SKIP[1:], ("NaN",) + SKIP[1:],
])
def test_diagnostic_rejects_malformed_forecasts(block: Block, forecasts: object) -> None:
    with pytest.raises(ValueError):
        describe(block, "baseline", forecasts)  # type: ignore[arg-type]


def test_diagnostic_rejects_invalid_cases_and_corruption_even_if_abstaining(block: Block) -> None:
    with pytest.raises(ValueError):
        describe(block, "unknown", SKIP)
    for bad in (
        replace(block, features=block.features[::-1]),
        replace(block, baseline=block.baseline[1:]),
        replace(block, stress=(replace(block.stress[0], ask="NaN"), *block.stress[1:])),
        replace(block, stress=(replace(block.stress[0], net_aud="1"), *block.stress[1:])),
    ):
        with pytest.raises(ValueError):
            describe(bad, "baseline", SKIP)
