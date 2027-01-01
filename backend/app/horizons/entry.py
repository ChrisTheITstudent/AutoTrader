"""Causal entry candidates for the lab's independent paper accounts.

All buy and sale quotes already include the spread, exchange fees and AUD
conversion. The extra ten basis points are a decision margin, never a fee
posted to an account. Only the separate execution engine can simulate a fill.
"""

from dataclasses import dataclass
from math import fsum, isfinite

from app.horizons.learning import HORIZONS, Study
from app.watch_replay.research import BPS, MODELS, SYMBOLS, WINDOW, Quotes, _verify

BUFFER_BPS = 10
MIN_SCORED = 8
_ENSEMBLE = MODELS.index("ensemble")


@dataclass(frozen=True, slots=True)
class Candidate:
    symbol: str
    edge_bps: float
    horizon_s: int
    reason: str


def _forecasts(study: Study, symbol: str) -> dict[int, tuple[float, float]]:
    """Compare frozen forecasts after their own recent absolute errors."""
    scores: dict[int, tuple[float, float]] = {}
    for horizon in study._models[symbol]:
        errors = horizon.results[_ENSEMBLE].errors
        if len(errors) < MIN_SCORED or not horizon.queue:
            continue
        latest = horizon.queue[-1][0]
        if latest.forecasts is None or latest.slot != study._times[-1]:
            continue
        # Forecasts are net returns. Errors are already in basis points.
        margin = fsum(error for error, _ in errors)/len(errors)
        net = BPS*latest.forecasts[_ENSEMBLE]
        score = net - margin
        if isfinite(score):
            scores[horizon.delay//1000] = net, score
    return scores


def _adaptive(forecasts: dict[int, tuple[float, float]],
              fixed_s: int | None) -> tuple[float, int] | None:
    scores = {s: v[1] for s, v in forecasts.items()}
    if len(scores) < 2:
        return None
    if fixed_s is not None:
        return (scores[fixed_s], fixed_s) if fixed_s in scores else None
    seconds = max(scores, key=lambda h: (scores[h], -h))
    return scores[seconds], seconds


class Entries:
    """Controls use five adjacent quotes. Fixed groups use five points across the horizon."""

    def step(self, prices: Quotes, study: Study, *,
             fixed_s: int | None = None) -> dict[str, Candidate]:
        """A fixed experiment also requires its own scored, positive net forecast."""
        if fixed_s is not None and (type(fixed_s) is not int or fixed_s not in HORIZONS):
            raise ValueError("unknown comparison horizon")
        _verify(prices)
        choices: dict[str, Candidate] = {}
        # Study.step clears its own rolling window and pending examples on a gap.
        if not prices:
            return choices

        def offer(key: str, item: Candidate) -> None:
            if key not in choices or item.edge_bps > choices[key].edge_bps:
                choices[key] = item

        for symbol in SYMBOLS:
            history = study._prices[symbol]
            if len(history) < WINDOW:
                continue
            buy, sell = prices[symbol]
            current = study._models[symbol][0].queue[-1][0]
            if history[-1] != sell or current.buy != buy or current.slot != study._times[-1]:
                raise ValueError("entry quotes do not match the current study")
            if fixed_s is None:
                first, second, low, previous, _ = history
            else:
                pattern = study.pattern(symbol, fixed_s)
                if pattern is None:
                    continue
                first, second, low, previous, _ = pattern
            if not low < previous < sell:
                continue

            forecasts = _forecasts(study, symbol)
            # Apply the forecast gate per coin before ranking the permitted patterns.
            # The original four controls retain their own entry tests and deadlines.
            if fixed_s is not None and (fixed_s not in forecasts or
                                        round(forecasts[fixed_s][0], 8) <= BUFFER_BPS):
                continue
            # Confirm the low with two upticks. Estimate recovery only as far
            # as the lower of the two net sale prices observed before the dip.
            recovery = round(BPS*(min(first, second)/buy - 1), 8)
            rebound = low < min(first, second) and recovery > BUFFER_BPS
            if rebound:
                offer("bottom", Candidate(symbol, recovery, fixed_s or 10, "Confirmed rebound"))

            # Project one repeat of the observed four-interval price change.
            # Both exit experiments must receive identical entry opportunities.
            rise = round(BPS*((sell/first)*(sell/buy) - 1), 8)
            momentum = sell > first and rise > BUFFER_BPS
            if momentum:
                signal = Candidate(symbol, rise, fixed_s or 60, "Rising net sale prices")
                offer("peak", signal)
                offer("trailing", signal)

            if rebound or momentum:
                ranked = _adaptive(forecasts, fixed_s)
                if ranked and round(ranked[0], 8) > BUFFER_BPS:
                    edge, seconds = ranked
                    offer("adaptive_exit", Candidate(symbol, edge, seconds,
                                                     "Net forecast above recent error"))
        return choices
