"""Causal entry candidates for the lab's independent paper accounts.

All buy and sale quotes already include the spread, exchange fees and AUD
conversion. The extra ten basis points are a decision margin, never a fee
posted to an account. Only the separate execution engine can simulate a fill.
"""

from dataclasses import dataclass
from math import fsum, isfinite

from app.horizons.learning import Study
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


def _adaptive(study: Study, symbol: str) -> tuple[float, int] | None:
    """Compare frozen forecasts after their own recent absolute errors."""
    scores: dict[int, float] = {}
    for horizon in study._models[symbol]:
        errors = horizon.results[_ENSEMBLE].errors
        if len(errors) < MIN_SCORED or not horizon.queue:
            continue
        latest = horizon.queue[-1][0]
        if latest.forecasts is None or latest.slot != study._times[-1]:
            continue
        # Forecasts are net returns. Errors are already in basis points.
        margin = fsum(error for error, _ in errors)/len(errors)
        score = BPS*latest.forecasts[_ENSEMBLE] - margin
        if isfinite(score):
            scores[horizon.delay//1000] = score
    if len(scores) < 2:
        return None
    seconds = max(scores, key=lambda h: (scores[h], -h))
    return scores[seconds], seconds


class Entries:
    """Read the five-quote window of the study just stepped on this observation."""

    def step(self, prices: Quotes, study: Study) -> dict[str, Candidate]:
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
            first, second, low, previous, latest = history
            current = study._models[symbol][0].queue[-1][0]
            if latest != sell or current.buy != buy or current.slot != study._times[-1]:
                raise ValueError("entry quotes do not match the current study")
            if not low < previous < sell:
                continue

            # Confirm the low with two upticks. Estimate recovery only as far
            # as the lower of the two net sale prices observed before the dip.
            recovery = round(BPS*(min(first, second)/buy - 1), 8)
            rebound = low < min(first, second) and recovery > BUFFER_BPS
            if rebound:
                offer("bottom", Candidate(symbol, recovery, 10, "Confirmed rebound"))

            # Project one repeat of the observed four-interval price change.
            # Both exit experiments must receive identical entry opportunities.
            rise = round(BPS*((sell/first)*(sell/buy) - 1), 8)
            momentum = sell > first and rise > BUFFER_BPS
            if momentum:
                signal = Candidate(symbol, rise, 60, "Rising net sale prices")
                offer("peak", signal)
                offer("trailing", signal)

            if rebound or momentum:
                ranked = _adaptive(study, symbol)
                if ranked and round(ranked[0], 8) > BUFFER_BPS:
                    edge, seconds = ranked
                    offer("adaptive_exit", Candidate(symbol, edge, seconds,
                                                     "Net forecast above recent error"))
        return choices
