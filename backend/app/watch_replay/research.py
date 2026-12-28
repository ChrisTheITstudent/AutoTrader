"""In-memory, explicitly invoked replay research. No feed, orders or model promotion.

Each label compares net AUD sale proceeds in slot t+5 with the all-in AUD buy
quote in slot t. These overlapping estimates are neither fills nor account P&L.
"""

from collections import deque
from dataclasses import dataclass
from math import exp, isfinite
from typing import Any

SYMBOLS = ("BTCUSDT", "ETHUSDT")
MODELS = ("logistic", "ridge", "forest", "ensemble")
HORIZON = 5
MIN_LABELS = 8
WINDOW = 5
BPS = 10_000
Vector = tuple[float, ...]
Quotes = dict[str, tuple[float, float]]
Row = dict[str, Any]
_EXPLANATIONS = (
    "Logistic gain probability times observed gain and non-gain means.",
    "Online ridge regression on movement, activity and round-trip cost.",
    "Five fixed depth-two trees with leaf means shrunk toward the past mean.",
    "Equal-weight mean of the logistic, ridge and tree forecasts.",
)
# Fixed partitions on scaled features. Only leaf statistics learn from outcomes.
_TREES = (
    (1, 0.0, 2, 0.0), (1, 0.0, 3, 0.1), (2, 0.0, 4, 0.4),
    (3, 0.1, 4, 0.4), (1, -0.05, 2, 0.1),
)


def _clip(value: float) -> float:
    return max(-1.0, min(1.0, value))


def _dot(a: Vector, b: Vector) -> float:
    return sum(x*y for x, y in zip(a, b, strict=True))


def _partition(x: Vector) -> tuple[int, ...]:
    return tuple(4*i + 2*int(x[a] > u) + int(x[b] > v)
                 for i, (a, u, b, v) in enumerate(_TREES))


@dataclass(frozen=True, slots=True)
class _Example:
    slot: int
    revision: int
    buy: float
    x: Vector
    condition: str
    forecasts: Vector | None


@dataclass
class _Score:
    count: int = 0
    correct: int = 0
    error: float = 0.0

    def add(self, predicted: float, actual: float) -> None:
        self.count += 1
        self.correct += int((predicted > 0) == (actual > 0))
        self.error += abs(predicted - actual)

    def report(self) -> Row:
        return dict(scored=self.count, correct=self.correct,
                    mae_bps=BPS*self.error/self.count if self.count else None,
                    accuracy_pct=100*self.correct/self.count if self.count else None)


class _Asset:
    """One isolated model history per asset and cost profile."""

    def __init__(self) -> None:
        self.history: deque[float] = deque(maxlen=WINDOW)
        self.queue: deque[_Example] = deque(maxlen=HORIZON)
        self.latest: Row = {}
        self.discarded = self.updates = self.wins = 0
        self.gains = self.losses = 0.0
        self.logit: Vector = (0.0,) * 5
        self.ridge: Vector = (0.0,) * 5
        # Inverse of I + sum(x x^T). Unit diagonal is the fixed ridge penalty.
        self.inverse = tuple(tuple(float(i == j) for j in range(5)) for i in range(5))
        self.counts = [0] * (4*len(_TREES))
        self.sums = [0.0] * len(self.counts)
        self.scores = [{c: _Score() for c in ("rising", "falling", "flat")} for _ in MODELS]

    def gap(self) -> None:
        self.discarded += sum(e.forecasts is not None for e in self.queue)
        self.queue.clear()
        self.history.clear()
        self.latest = {}

    def _probability(self, x: Vector) -> float:
        return 1 / (1 + exp(-max(-40.0, min(40.0, _dot(self.logit, x)))))

    def _forecast(self, x: Vector) -> Vector:
        p = self._probability(x)
        gain = self.gains / max(1, self.wins)
        loss = self.losses / max(1, self.updates - self.wins)
        logistic = _clip(p*gain + (1-p)*loss)
        ridge = _clip(_dot(self.ridge, x))
        mean = (self.gains + self.losses)/self.updates
        forest = sum((self.sums[i]+mean)/(self.counts[i]+1)
                     for i in _partition(x))/len(_TREES)
        return logistic, ridge, forest, (logistic + ridge + forest)/3

    def _mature(self, e: _Example, sell: float) -> None:
        actual = sell/e.buy - 1
        # Score the immutable forecasts made five slots ago, before any update.
        if e.forecasts is not None:
            for scores, forecast in zip(self.scores, e.forecasts, strict=True):
                scores[e.condition].add(forecast, actual)

        # Bound training influence to +/-100%. Errors above use the raw outcome.
        target, x = _clip(actual), e.x
        delta = 0.2*(int(target > 0) - self._probability(x))
        self.logit = tuple(w + delta*v for w, v in zip(self.logit, x, strict=True))
        self.wins += int(target > 0)
        self.gains += max(0.0, target)
        self.losses += min(0.0, target)
        # Recursive least squares, avoiding an unbounded history of training rows.
        z = tuple(_dot(row, x) for row in self.inverse)
        denom = 1 + _dot(z, x)
        residual = target - _dot(self.ridge, x)
        self.ridge = tuple(w + residual*v/denom for w, v in zip(self.ridge, z, strict=True))
        self.inverse = tuple(tuple(cell - z[i]*z[j]/denom for j, cell in enumerate(row))
                             for i, row in enumerate(self.inverse))
        for leaf in _partition(x):
            self.counts[leaf] += 1
            self.sums[leaf] += target
        self.updates += 1

    def step(self, slot: int, buy: float, sell: float) -> Vector | None:
        self.history.append(sell)
        if len(self.history) < WINDOW:
            return None
        history = tuple(self.history)
        recent = sell/history[-2] - 1
        trend = sell/history[0] - 1
        activity = sum(abs(b/a - 1) for a, b in zip(history[:-1], history[1:], strict=True))/4
        cost = 1 - sell/buy
        condition = "rising" if trend > 0 else "falling" if trend < 0 else "flat"
        # Scale by 100 bps. Current and earlier quotes are the only inputs.
        x = (1.0, *(_clip(v*100) for v in (recent, trend, activity, cost)))
        forecasts = self._forecast(x) if self.updates >= MIN_LABELS else None
        current = _Example(slot, self.updates, buy, x, condition, forecasts)
        self.latest = dict(slot=slot, revision=current.revision, condition=condition,
                           move_2s_bps=recent*BPS, move_8s_bps=trend*BPS,
                           mean_abs_move_bps=activity*BPS, cost_bps=cost*BPS)
        if self.queue and self.queue[0].slot + HORIZON == slot:
            self._mature(self.queue.popleft(), sell)
        self.queue.append(current)
        return forecasts

    def detail(self, i: int) -> Row:
        values = self.queue[-1].forecasts if self.queue else None
        return dict(updates=self.updates, wins=self.wins, discarded=self.discarded,
                    pending=sum(e.forecasts is not None for e in self.queue),
                    latest=dict(self.latest, predicted_net=values[i] if values else None),
                    conditions={k: v.report() for k, v in self.scores[i].items()})


def _verify(quotes: Quotes) -> None:
    if type(quotes) is not dict or quotes and set(quotes) != set(SYMBOLS):
        raise ValueError("expected paired AUD quotes or an explicit empty gap")
    for pair in quotes.values():
        # Enclose the provider decimal ranges and their FX products. Bounds
        # prevent extreme float inputs from producing non-finite target ratios.
        if (type(pair) is not tuple or len(pair) != 2
                or any(type(p) not in (float, int) or not 1e-60 <= p <= 1e60 or not isfinite(p)
                       for p in pair) or pair[1] > pair[0]):
            raise ValueError("invalid all-in buy and net sale prices")


class Research:
    """Replay one cost profile in order. Start a new instance to reproduce it."""

    def __init__(self) -> None:
        self._last: int | None = None
        self._assets = {symbol: _Asset() for symbol in SYMBOLS}

    def step(self, slot: int, quotes: Quotes) -> dict[str, dict[str, float]]:
        if type(slot) is not int or slot < 0 or (self._last is not None and slot <= self._last):
            raise ValueError("expected a later observation slot")
        _verify(quotes)
        result: dict[str, dict[str, float]] = {name: {} for name in MODELS}
        if not quotes or (self._last is not None and slot != self._last + 1):
            for model in self._assets.values():
                model.gap()
        self._last = slot
        if quotes:
            for symbol, model in self._assets.items():
                values = model.step(slot, *quotes[symbol])
                if values is not None:
                    for key, value in zip(MODELS, values, strict=True):
                        result[key][symbol] = value
        return result

    def summary(self) -> list[Row]:
        report = []
        for i, name in enumerate(MODELS):
            assets = {s: a.detail(i) for s, a in self._assets.items()}
            stats = [v for a in self._assets.values() for v in a.scores[i].values()]
            total = _Score(sum(v.count for v in stats), sum(v.correct for v in stats),
                           sum(v.error for v in stats))
            report.append(dict(
                id=name, version=f"{name}@1", horizon_slots=HORIZON, **total.report(),
                updates=sum(a["updates"] for a in assets.values()),
                pending=sum(a["pending"] for a in assets.values()),
                discarded=sum(a["discarded"] for a in assets.values()),
                latest={s: a["latest"] for s, a in assets.items()}, assets=assets,
                explanation=_EXPLANATIONS[i],
            ))
        return report
