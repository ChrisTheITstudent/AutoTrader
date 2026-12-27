"""Fit, correct on a disjoint interval, then freeze. No test feedback."""

from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from math import isfinite

from app.backtest.design import DAY
from app.learning.model import Model

from . import nets, trees
from .design import ASSETS, BUY, END, FIRST, SPLIT, TRAIN, Example, Vector

D = Decimal
Scalar = Callable[[Vector], float]
Trainer = Callable[[str, tuple[Vector, ...], Vector], Scalar]
FAMILIES = ("Forest", "Newton boost", "Leaf boost", "Ordered boost", "Neural net", "LSTM")
NAMES = ("Prior", "Logistic", *FAMILIES, "Ensemble", "Corrected", "Hybrid")
DRIVERS = ("Oldest move", "Second move", "Third move", "Latest move", "Book balance", "Price level")
ADJUST = 8


@dataclass(frozen=True, slots=True)
class Estimate:
    gain: Decimal
    loss: Decimal
    probability: Decimal

    @property
    def net(self) -> Decimal:
        return self.gain - self.loss


Predictor = Callable[[Vector], Estimate]


@dataclass(frozen=True, slots=True)
class Fit:
    name: str
    models: tuple[Predictor, ...]
    correction: tuple[Decimal, ...] = ()

    def predict(self, x: Vector, h: int) -> Estimate:
        trees.check_row(x)
        if type(h) is not int or h not in (0, 1, 2):
            raise ValueError("invalid horizon")
        return self.models[h](x)


def validate(rows: tuple[Example, ...], start: int, stop: int) -> None:
    expected = [(i, symbol) for i in range(start, stop) for symbol in ASSETS]
    if [(r.index, r.asset) for r in rows] != expected:
        raise ValueError("incomplete or crossed episode split")
    for r in rows:
        time = FIRST + r.index * DAY
        if (
            r.at != time + BUY or r.mature != time + END or r.mature >= FIRST + stop * DAY
            or len(r.net) != 3 or len(r.marks) != 3
            or any(not isinstance(v, D) or not v.is_finite() or abs(v) > 1
                   for v in (*r.net, *r.marks))
        ):
            raise ValueError("unmatched or immature practice labels")
        trees.check_row(r.x)


def outcome(row: Example, h: int) -> Decimal:
    n = row.net[h]
    if n is None:
        raise ValueError("unpaired sale")
    return n


def _logit_x(x: Vector) -> tuple[str, str]:
    return format(x[3], ".12f"), format(x[4], ".12f")


def _simple(name: str, train: tuple[Example, ...], y: tuple[Decimal, ...]) -> Predictor:
    model = Model()
    for row, value in zip(train, y, strict=True):
        model = model.update(_logit_x(row.x), value > 0)
    up = sum((v for v in y if v > 0), D(0)) / max(model.wins, 1)
    down = -sum((v for v in y if v <= 0), D(0)) / max(model.seen - model.wins, 1)

    def predict(x: Vector) -> Estimate:
        prob = D(model.prior() if name == "Prior" else model.predict(_logit_x(x)))
        return Estimate(up * prob, down * (1 - prob), prob)

    return predict


def _bounded(value: float) -> Decimal:
    if not isfinite(value):
        raise ValueError("invalid model estimate")
    return D(format(min(1.0, max(0.0, value)), ".9f"))


def _regression(
    name: str, train: tuple[Example, ...], y: tuple[Decimal, ...], trainer: Trainer,
) -> Predictor:
    x = tuple(r.x for r in train)
    up = trainer(name, x, tuple(max(0.0, float(v)) for v in y))
    down = trainer(name, x, tuple(max(0.0, -float(v)) for v in y))
    positive = trainer(name, x, tuple(float(v > 0) for v in y))

    def predict(features: Vector) -> Estimate:
        return Estimate(*(_bounded(f(features)) for f in (up, down, positive)))

    return predict


def fit_one(name: str, train: tuple[Example, ...], trainer: Trainer) -> Fit:
    validate(train, 0, TRAIN)
    models = []
    for h in range(3):
        y = tuple(outcome(r, h) for r in train)
        if name in ("Logistic", "Prior"):
            models.append(_simple(name, train, y))
        else:
            models.append(_regression(name, train, y, trainer))
    return Fit(name, tuple(models))


def _pool(members: tuple[Fit, ...], h: int) -> Predictor:
    def predict(x: Vector) -> Estimate:
        results = [m.predict(x, h) for m in members]
        return Estimate(
            sum((r.gain for r in results), D(0)) / len(results),
            sum((r.loss for r in results), D(0)) / len(results),
            sum((r.probability for r in results), D(0)) / len(results),
        )

    return predict


def _correct(ensemble: Fit, h: int, bias: Decimal) -> Predictor:
    def predict(x: Vector) -> Estimate:
        raw = ensemble.predict(x, h)
        return Estimate(raw.gain + max(bias, D(0)), raw.loss + max(-bias, D(0)), raw.probability)

    return predict


def models(train: tuple[Example, ...], adjust: tuple[Example, ...]) -> tuple[Fit, ...]:
    validate(adjust, TRAIN, TRAIN + ADJUST)
    singles = tuple(
        fit_one(name, train, nets.fit if name in ("LSTM", "Neural net") else trees.fit)
        for name in NAMES[:8]
    )
    members = singles[2:]
    blend = Fit("Ensemble", tuple(_pool(members, h) for h in range(3)))
    # One correction, using only realised errors from the first calibration segment.
    bias = tuple(
        sum((outcome(r, h) - blend.predict(r.x, h).net for r in adjust), D(0)) / len(adjust)
        for h in range(3)
    )
    corrected = Fit("Corrected", tuple(_correct(blend, h, b) for h, b in enumerate(bias)), bias)
    if TRAIN + ADJUST >= SPLIT:
        raise ValueError("no independent error reference")
    return (*singles, blend, corrected, Fit("Hybrid", blend.models))


def explain(fit: Fit, x: Vector, h: int) -> tuple[str | None, Decimal | None]:
    """Largest one-at-a-time neutralisation effect with instrument and time fixed."""
    value = fit.predict(x, h).net
    deltas = tuple(
        value - fit.predict((*x[:i], 0.0, *x[i + 1:]), h).net for i in range(len(x))
    )
    index = max(range(len(x)), key=lambda i: abs(deltas[i]))
    if abs(deltas[index]) < D(".0000005"):
        return None, None
    return DRIVERS[index], deltas[index]
