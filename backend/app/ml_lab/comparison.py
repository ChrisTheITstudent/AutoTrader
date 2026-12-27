"""Compare frozen decisions on independent AUD 50 episodes. Never compound them."""

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from .design import ASSETS, BLOCKS, HORIZONS, SPLIT, TEST, Example
from .forecasts import Fit
from .ledger import Matrix, Result
from .policy import Decision, Policy, choose, entry, sell

D = Decimal
Row = dict[str, Any]
DESCRIPTIONS = {
    "Cash": "Retain the full starting balance.",
    "Hold BTC": "Buy BTC once and mark the open position at the end.",
    "Hold ETH": "Buy ETH once and mark the open position at the end.",
    "Momentum": "Take the strongest positive last move and request resale at two seconds.",
    "Prior": "Use the earlier win rate and typical gain and loss for each sale time.",
    "Logistic": "Use the earlier logistic model with the last move and order book balance.",
    "Forest": "Average trees trained on different samples and input subsets.",
    "Newton boost": "Fit successive trees with a penalty on large adjustments.",
    "Leaf boost": "Split the most useful price or order book range first.",
    "Ordered boost": "Fit symmetric trees using errors from earlier examples.",
    "Neural net": "Combine six inputs through five connected hidden units.",
    "LSTM": "Process the last four moves in order, then include price and book balance.",
    "Ensemble": "Average the forecasts of the four tree models and two neural networks.",
    "Corrected": "Adjust the ensemble for earlier average forecast errors by sale time.",
    "Hybrid": "Only enter if the best ensemble proposal has a positive latest move.",
    "Q policy": "Compare frozen action values at entry and again after each observed mark.",
}


def _fmt(value: Decimal | None, places: int = 8) -> str | None:
    return None if value is None else format(value, f".{places}f")


def _mean(values: list[Decimal]) -> Decimal:
    if not values:
        raise ValueError("no observations")
    return sum(values, D(0)) / len(values)


@dataclass(frozen=True, slots=True)
class Score:
    n: int
    mae: Decimal
    brier: Decimal
    gain_error: Decimal
    loss_error: Decimal


def score(fit: Fit, rows: tuple[Example, ...]) -> Score:
    # Score all common filled alternatives, even when the account opted out.
    pairs = [(fit.predict(r.x, h), v) for r in rows
             for h, v in enumerate(r.net) if v is not None]
    return Score(
        len(pairs), _mean([abs(f.net - v) for f, v in pairs]),
        _mean([(f.probability - int(v > 0)) ** 2 for f, v in pairs]),
        _mean([abs(f.gain - max(D(0), v)) for f, v in pairs]),
        _mean([abs(f.loss - max(D(0), -v)) for f, v in pairs]),
    )


def alert(error: Decimal, reference: Decimal) -> bool:
    return error > D("1.5") * reference and error - reference >= D(".01")


def _decision(name: str, rows: tuple[Example, ...], fit: Fit | None, q: Policy) -> Decision:
    features = tuple(r.x for r in rows)
    if fit is not None:
        if fit.name != name:
            raise ValueError("mismatched forecast")
        return choose(fit, features)
    if name == "Cash":
        return Decision(None, None, False, "Keep cash as a benchmark")
    if name in ("Hold BTC", "Hold ETH"):
        return Decision(int(name == "Hold ETH"), None, True, "Hold to the final observation")
    if name == "Momentum":
        i = int(features[1][3] > features[0][3])
        if features[i][3] > 0:
            return Decision(i, 0, True, "Largest positive latest move")
        return Decision(None, None, False, "Neither latest move was positive")
    if name != "Q policy":
        raise ValueError("unknown account")
    asset = entry(q, features)
    if asset is None:
        return Decision(None, None, False, "Cash matched or beat both entry values")
    for h in range(3):
        if sell(q, rows[asset].marks[:h + 1]):
            reason = "Sale value met or exceeded waiting" if h < 2 else "Final scheduled review"
            return Decision(asset, h, True, reason)
    raise ValueError("missing sale decision")


def _apply(case: Matrix, d: Decision) -> Result:
    if not d.enter:
        return case.cash
    if d.asset is None:
        raise ValueError("missing asset")
    return case.holds[d.asset] if d.h is None else case.sales[d.asset][d.h]


def _case(case: Matrix, index: int, d: Decision, result: Result, name: str) -> Row:
    estimate = d.estimate
    best = max(r.net for r in (case.cash, *case.holds, *case.sales[0], *case.sales[1]))
    proposed = case.rows[d.asset].net[d.h] if d.asset is not None and d.h is not None else None
    status = "Skipped" if not d.enter and name != "Cash" else result.status
    return dict(
        id=index + 1, condition=BLOCKS[index // 6],
        symbol=ASSETS[d.asset][:3] if d.asset is not None else None,
        seconds=HORIZONS[d.h] if d.h is not None else None, status=status,
        predicted=_fmt(estimate.net if estimate else None),
        gain=_fmt(estimate.gain if estimate else None),
        loss=_fmt(estimate.loss if estimate else None),
        probability=_fmt(estimate.probability if estimate else None),
        actual=_fmt(proposed), net=_fmt(result.net), fees=_fmt(result.fees, 11),
        reason=d.reason, driver=d.driver, impact=_fmt(d.impact),
        alternative=_fmt(best - result.net),
    )


def compare(
    name: str, fit: Fit | None, q: Policy, reference: tuple[Example, ...],
    cases: tuple[Matrix, ...], original: tuple[Decision, ...] | None = None,
    description: str | None = None,
) -> tuple[Row, tuple[Decision, ...]]:
    rows = tuple(r for c in cases for r in c.rows)
    if (
        [(r.index, r.asset) for r in rows] != [
            (i, asset) for i in range(SPLIT, SPLIT + TEST) for asset in ASSETS]
        or len(cases) != TEST or any(len(c.rows) != 2 for c in cases)
        or len({c.tape_id for c in cases}) != TEST
    ):
        raise ValueError("unmatched evaluation matrix")
    decisions = tuple(_decision(name, c.rows, fit, q) for c in cases)
    results = [_apply(c, d) for c, d in zip(cases, decisions, strict=True)]
    values = [r.net for r in results]
    fixed = [_apply(c, d).net for c, d in zip(
        cases, decisions if original is None else original, strict=True)]
    errors = score(fit, rows) if fit else None
    prior = score(fit, reference) if fit else None
    if errors and (errors.n != 120 or not prior or prior.n != 48):
        raise ValueError("unexpected label coverage")
    blocks = []
    for i, block in enumerate(BLOCKS):
        sub = score(fit, rows[12 * i:12 * i + 12]) if fit else None
        blocks.append(dict(
            name=block, mean=_fmt(_mean(values[6 * i:6 * i + 6])),
            mae=_fmt(sub.mae if sub else None),
            alert=bool(sub and prior and alert(sub.mae, prior.mae)),
        ))
    omitted = [(sum(values, D(0)) - n) / (TEST - 1) for n in values]
    result = dict(
        name=name, description=description or DESCRIPTIONS[name],
        mean=_fmt(_mean(values)), fixed=_fmt(_mean(fixed)), worst=_fmt(min(values)),
        omitMin=_fmt(min(omitted)), omitMax=_fmt(max(omitted)),
        drawdown=_fmt(max(r.drawdown for r in results)),
        fees=_fmt(_mean([r.fees for r in results])),
        sold=sum(r.status == "Sold" for r in results),
        open=sum(r.status in ("Unfilled", "Held") for r in results),
        wins=sum(n > 0 for n in values), mae=_fmt(errors.mae if errors else None),
        brier=_fmt(errors.brier if errors else None), reference=_fmt(prior.mae if prior else None),
        gainError=_fmt(errors.gain_error if errors else None),
        lossError=_fmt(errors.loss_error if errors else None),
        blocks=blocks,
        cases=[_case(c, i, decisions[i], results[i], name) for i, c in enumerate(cases)],
    )
    return result, decisions
