"""Research on the recorded AUD bid and offer. No funds, orders or promotion.

A label compares the all-in purchase now with the first eligible net sale quote
at or after the requested time. Outcomes overlap. Never sum them as earnings.
"""

from bisect import bisect_left
from collections import deque
from dataclasses import dataclass
from math import fsum
from operator import itemgetter

from app.observer.prices import INTERVAL
from app.watch_replay.research import (
    BPS,
    MIN_LABELS,
    MODELS,
    SYMBOLS,
    WINDOW,
    Quotes,
    Row,
    Vector,
    _Asset,
    _clip,
    _Example,
    _verify,
)

HORIZONS = (5, 10, 30, 60, 120, 300, 900, 1800, 3600, 14400)
HISTORY = 32
CONDITIONS = ("rising", "falling", "flat")

# Study.step admits at most two quotes per closed INTERVAL. Keep one extra
# interval for the left edge, and trim in chunks rather than shifting each tick.
_KEEP = 2*(max(HORIZONS)*1000//INTERVAL+1)
_TRIM = 1024


def pattern_seconds(seconds: int) -> int:
    """Span for a fixed entry. Five distinct regular quotes need at least 8 s."""
    if type(seconds) is not int or seconds not in HORIZONS:
        raise ValueError("unknown pattern horizon")
    return max(seconds, (WINDOW-1)*INTERVAL//1000)


@dataclass(slots=True)
class _Measure:
    tp: int = 0
    fp: int = 0
    tn: int = 0
    fn: int = 0
    error: float = 0.0
    flat_error: float = 0.0
    net_signal: float = 0.0
    net_all: float = 0.0

    @property
    def n(self) -> int:
        return self.tp + self.fp + self.tn + self.fn

    def score(self, predicted: float, actual: float, flat: float) -> None:
        if predicted > 0:
            self.tp += int(actual > 0)
            self.fp += int(actual <= 0)
            self.net_signal += actual
        else:
            self.fn += int(actual > 0)
            self.tn += int(actual <= 0)
        self.net_all += actual
        self.error += abs(predicted - actual)
        self.flat_error += abs(flat - actual)

    def view(self) -> Row:
        n = self.n
        count = self.tp + self.fp
        return dict(
            scored=n, tp=self.tp, fp=self.fp, tn=self.tn, fn=self.fn,
            mae_bps=self.error/n if n else None,
            flat_mae_bps=self.flat_error/n if n else None,
            mean_signal_bps=self.net_signal/count if count else None,
            mean_all_bps=self.net_all/n if n else None,
            cash_bps=0, cash_correct=self.tn+self.fp,
        )


class _Results:
    """Evaluate every forecast against the same outcome as both simple controls."""

    def __init__(self) -> None:
        self.total = _Measure()
        self.by_condition = {condition: _Measure() for condition in CONDITIONS}
        self.history: deque[Row] = deque(maxlen=HISTORY)
        self.errors: deque[tuple[float, float]] = deque(maxlen=HISTORY)

    def add(self, example: _Example, at: int, predicted: float, actual: float,
            flat: float, segment: int) -> None:
        self.total.score(predicted, actual, flat)
        self.by_condition[example.condition].score(predicted, actual, flat)
        n = self.total.n
        self.history.append(dict(
            start_ms=example.slot, at_ms=at, segment=segment, revision=example.revision,
            forecast_bps=predicted, actual_bps=actual,
            mae_bps=self.total.error/n, flat_mae_bps=self.total.flat_error/n,
        ))
        self.errors.append((abs(predicted-actual), abs(flat-actual)))

    def view(self, name: str, forecast: float | None, revision: int | None) -> Row:
        n = len(self.errors)
        return dict(
            id=name, revision=revision, forecast_bps=forecast,
            **self.total.view(),
            rolling_mae_bps=fsum(a for a, _ in self.errors)/n if n else None,
            rolling_flat_mae_bps=fsum(b for _, b in self.errors)/n if n else None,
            history=[point.copy() for point in self.history],
            conditions={name: c.view() for name, c in self.by_condition.items()},
        )


class _Horizon:
    """Each market, horizon and cost profile owns separate models and a time queue."""

    def __init__(self, seconds: int):
        self.delay = seconds*1000
        self.asset = _Asset()
        # Here _Example.slot stores the original wall-clock timestamp in milliseconds.
        # The original model's five-slot scheduler is deliberately never called.
        self.queue: deque[tuple[_Example, float]] = deque()
        self.discarded = self.segment = 0
        self.results = [_Results() for _ in MODELS]

    def gap(self) -> None:
        self.discarded += len(self.queue)
        self.queue.clear()
        self.segment += 1

    def step(self, now: int, buy: float, sell: float, x: Vector, condition: str) -> None:
        # Freeze the forecast before learning from any target that matures on this tick.
        asset = self.asset
        predictions = asset._forecast(x) if asset.updates >= MIN_LABELS else None
        new = _Example(now, asset.updates, buy, x, condition, predictions)
        while self.queue and self.queue[0][0].slot+self.delay <= now:
            old, flat = self.queue.popleft()
            if now-old.slot-self.delay > INTERVAL:
                self.discarded += 1
                self.segment += 1
                continue
            if old.forecasts is not None:
                actual = BPS*(sell/old.buy-1)
                for stat, forecast in zip(self.results, old.forecasts, strict=True):
                    stat.add(old, now, BPS*forecast, actual, flat, self.segment)
            # The original research routine scores before updating logistic weights,
            # ridge coefficients and tree leaves. The ensemble has no separate fit.
            asset._mature(old, sell)
        self.queue.append((new, BPS*(sell/buy-1)))

    def view(self, symbol: str) -> Row:
        latest = self.queue[-1][0] if self.queue else None
        values = latest.forecasts if latest else None
        revision = latest.revision if latest and values else None
        return dict(
            symbol=symbol, seconds=self.delay//1000,
            updates=self.asset.updates, positive=self.asset.wins, pending=len(self.queue),
            discarded=self.discarded,
            next_ms=self.queue[0][0].slot+self.delay if self.queue else None,
            models=[self.results[i].view(name, BPS*values[i] if values else None, revision)
                    for i, name in enumerate(MODELS)],
        )


class Study:
    """Pass one verified paired quote per original tick, or {} for any interruption."""

    def __init__(self) -> None:
        self._times: deque[int] = deque(maxlen=2)
        self._prices = {s: deque[float](maxlen=WINDOW) for s in SYMBOLS}
        self._sales = {s: list[tuple[int, float]]() for s in SYMBOLS}
        self._models = {s: [_Horizon(h) for h in HORIZONS] for s in SYMBOLS}

    def pattern(self, symbol: str, seconds: int) -> tuple[float, float, float, float, float] | None:
        """Sample a full uninterrupted lookback using only prices known at the decision."""
        span = pattern_seconds(seconds)*1000
        sales = self._sales[symbol]
        if len(sales) < WINDOW or sales[-1][0]-sales[0][0] < span:
            return None
        start = sales[-1][0]-span
        previous = -1
        points = []
        # Never interpolate. Pick the nearest observation at each quarter,
        # preferring the earlier one on a tie. The fifth is always the current bid.
        for offset in range(4):
            target = start+offset*span//4
            i = bisect_left(sales, target, key=itemgetter(0))
            if i and target-sales[i-1][0] <= sales[i][0]-target:
                i -= 1
            at, price = sales[i]
            if i <= previous or i == len(sales)-1 or abs(at-target) >= INTERVAL:
                return None
            previous = i
            points.append(price)
        return points[0], points[1], points[2], points[3], sales[-1][1]

    def step(self, at_ms: int, prices: Quotes) -> None:
        if (type(at_ms) is not int or at_ms < 0 or self._times and at_ms <= self._times[-1]
                or len(self._times) == 2 and at_ms-self._times[0] <= INTERVAL):
            # Three observations in a closed 2 s window cannot come from distinct
            # scheduled slots. This check also bounds pending memory independently.
            raise ValueError("invalid research clock")
        _verify(prices)
        if not prices or self._times and at_ms-self._times[-1] >= 2*INTERVAL:
            for symbol in SYMBOLS:
                self._prices[symbol].clear()
                self._sales[symbol].clear()
                for horizon in self._models[symbol]:
                    horizon.gap()
        self._times.append(at_ms)
        for symbol, (buy, sell) in prices.items():
            sales = self._sales[symbol]
            sales.append((at_ms, sell))
            if len(sales) >= _KEEP+_TRIM:
                del sales[:_TRIM]
            history = self._prices[symbol]
            history.append(sell)
            if len(history) < WINDOW:
                continue
            # Match the existing features at issue time. No future price determines
            # the regime used to grade a past forecast.
            prior = tuple(history)
            recent = sell/prior[-2]-1
            trend = sell/prior[0]-1
            activity = sum(abs(b/a-1) for a, b in zip(prior[:-1], prior[1:], strict=True))/4
            condition = "rising" if trend > 0 else "falling" if trend < 0 else "flat"
            features = (1.0, *(_clip(v*100) for v in (recent, trend, activity, 1-sell/buy)))
            for horizon in self._models[symbol]:
                horizon.step(at_ms, buy, sell, features, condition)

    def view(self) -> Row:
        rows = [h.view(symbol) for symbol in SYMBOLS for h in self._models[symbol]]
        return dict(rows=rows, next_ms=min((r["next_ms"] for r in rows
                                            if r["next_ms"] is not None), default=None))
