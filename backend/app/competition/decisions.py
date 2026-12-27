"""Only pre-entry features and already settled earlier episodes can reach the selector."""

from dataclasses import dataclass, replace
from decimal import Decimal as D

from app.ml_lab.design import Vector
from app.ml_lab.forecasts import Estimate, Fit
from app.ml_lab.policy import Decision
from app.ml_lab.trees import check_row

from .paths import WINDOW
from .registry import Spec

DESCRIPTIONS = {
    "logistic": "Fixed logistic comparison. The primary role confers no qualification.",
    "cash": "Keep AUD 50 in cash. No order or fee.",
    "btc": "Buy BTC and retain it at its conservative closing estimate.",
    "eth": "Buy ETH and retain it at its conservative closing estimate.",
    "forest": "Compare six sale proposals from the frozen random forest.",
    "ensemble": "Average four tree and two neural forecasts for each proposal.",
    "reversal": "Test a two-second rebound after a sharp fall with supportive depth.",
    "adaptive": "Follow an eligible model using the prior six outcomes or stay in cash.",
}


def describe(spec: Spec) -> str:
    if spec.rule == "consensus":
        return f"Require both Logistic and Ensemble to predict above AUD {spec.threshold}."
    return DESCRIPTIONS[spec.rule]


@dataclass(frozen=True, slots=True)
class Past:
    regime: str
    net: D
    status: str


def regime(features: tuple[Vector, ...]) -> str:
    if len(features) != 2:
        raise ValueError("both assets required")
    for x in features:
        check_row(x)
    moves = [x[3] for x in features]
    if max(map(abs, moves)) < 0.25:
        return "Quiet"
    if min(moves) > 0:
        return "Rising"
    if max(moves) < 0:
        return "Falling"
    return "Mixed"


def _sold(window: tuple[Past, ...]) -> tuple[Past, ...]:
    return tuple(p for p in window if p.status == "Sold")


def alert(history: tuple[Past, ...]) -> bool:
    recent = _sold(history[-WINDOW:])
    return len(history) >= WINDOW and len(recent) >= 2 and sum(p.net for p in recent) < 0


def _rating(window: tuple[Past, ...], current: str) -> D:
    if len(window) != WINDOW or alert(window):
        return D(0)
    sold = _sold(window)
    realised = sum((p.net for p in sold), D(0))
    if realised <= 0:
        return D(0)
    similar = sum((p.net for p in sold if p.regime == current), D(0))
    # An unrealised gain cannot win selection. Charge a research penalty for
    # each missed sale, plus its negative mark, without altering any ledger.
    penalty = sum((D(".02") - min(D(0), p.net) for p in window if p.status == "Unfilled"), D(0))
    return realised + similar / 2 - penalty


def select(
    specs: tuple[Spec, ...], history: dict[str, tuple[Past, ...]], current: str,
) -> tuple[str, str]:
    if set(history) != {s.uid for s in specs} or len({len(v) for v in history.values()}) != 1:
        raise ValueError("incomparable model histories")
    cash = next(s for s in specs if s.rule == "cash")
    if len(history[cash.uid]) < WINDOW:
        return cash.uid, "Waiting for six completed episodes"
    eligible = (s for s in specs if s.role in ("Primary", "Challenger"))
    scores = [(s, _rating(history[s.uid][-WINDOW:], current)) for s in eligible]
    best, rating = max(scores, key=lambda pair: pair[1])
    if rating <= 0:
        return cash.uid, "No positive score after open-position penalties"
    return best.uid, f"{best.name} led on earlier results (score {rating:.4f})"


def _predict(
    spec: Spec, forecasts: dict[str, Fit], x: Vector, h: int,
) -> tuple[Estimate, D]:
    if spec.rule == "consensus":
        a, b = (forecasts[n].predict(x, h) for n in ("Logistic", "Ensemble"))
        mean = Estimate((a.gain + b.gain) / 2, (a.loss + b.loss) / 2,
                        (a.probability + b.probability) / 2)
        return mean, min(a.net, b.net)
    estimate = forecasts[spec.rule.title()].predict(x, h)
    return estimate, estimate.net


def propose(spec: Spec, features: tuple[Vector, ...], fits: dict[str, Fit]) -> Decision:
    if spec.rule == "cash":
        return Decision(None, None, False, "Keep cash as a benchmark")
    if spec.rule in ("btc", "eth"):
        return Decision(int(spec.rule == "eth"), None, True, "Hold through the final quote")
    if spec.rule == "reversal":
        falls = [(x[3], i) for i, x in enumerate(features) if x[3] < -0.30 and x[4] >= 0]
        if not falls:
            return Decision(None, None, False, "No steep fall with supportive depth")
        return Decision(min(falls)[1], 0, True, "Buy the sharper dip and review after two seconds")
    if spec.rule == "adaptive":
        raise ValueError("selector needs prior episodes")
    proposals = [
        (i, h, *_predict(spec, fits, x, h))
        for h in range(3) for i, x in enumerate(features)
    ]
    i, h, estimate, score = max(proposals, key=lambda p: p[3])
    enter = score > spec.threshold
    if spec.rule == "consensus":
        reason = "Both forecasts cleared the margin" if enter else "Insufficient agreement"
    else:
        reason = "Highest positive net forecast" if enter else "No positive net forecast"
    return Decision(i, h, enter, reason, estimate)


def plan(
    specs: tuple[Spec, ...], history: dict[str, tuple[Past, ...]],
    features: tuple[Vector, ...], fits: dict[str, Fit],
) -> dict[str, tuple[str, Decision]]:
    source, reason = select(specs, history, regime(features))
    choices = {
        s.uid: (s.uid, propose(s, features, fits)) for s in specs if s.role != "Selector"
    }
    selected = choices[source][1]
    selector = next(s for s in specs if s.role == "Selector")
    detail = reason if source == next(s.uid for s in specs if s.rule == "cash") else (
        f"{reason}. {selected.reason}."
    )
    choices[selector.uid] = (source, replace(selected, reason=detail))
    return choices
