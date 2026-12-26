"""Versioned experiment with closed inputs and separate, unscored hypothetical outcomes."""

from dataclasses import asdict
from decimal import Context, localcontext
from typing import Any

from app.backtest.design import BASE, BTC, DAY, ETH, STRESS
from app.backtest.replay import sha
from app.influences import DEFAULT
from app.paper.history import START, encode
from app.paper.replay import Costs
from app.strategies.comparison import compare, summarize
from app.strategies.fixtures import ENTRY_MS, FIRST, HOLD_MS, NAMES, MarketDay, schedule
from app.strategies.rules import KEYS, RULES
from app.strategies.simulation import SYMBOLS, Samples, alternative, benchmark, sample, strategy

Row = dict[str, Any]
COSTS = (("baseline", BASE), ("stress", STRESS))
FORMAT = "autotrader.strategies.v1"
MAX_BYTES = 16 * 1024 * 1024


def _scenario(samples: Samples, costs: Costs) -> Row:
    trials = {
        "cash": benchmark(samples, costs, None),
        "passive_btc": benchmark(samples, costs, BTC),
        "passive_eth": benchmark(samples, costs, ETH),
    }
    missing = []
    decisions = {}
    for rule in RULES:
        trial, log, withheld = strategy(samples, costs, rule)
        trials[rule] = trial
        decisions[rule] = log
        if withheld:
            missing.append(rule)
    paired = compare(trials, missing=tuple(missing))
    # Outcomes are measured only after both ledgers and the comparison have been fixed.
    hypothetical = [
        dict(at_ms=t, symbol=s, **alternative(samples, costs, t, s))
        for t in samples.day.entries for s in SYMBOLS
    ]
    return dict(trials=trials, decisions=decisions, comparison=paired,
                isolated_alternatives=hypothetical)


def _day(day: MarketDay) -> Row:
    observed = sample(day)
    return dict(
        design=asdict(day), archives_sha256=observed.archives,
        publications_sha256=observed.publications, influences_sha256=observed.measurements,
        inputs=observed.windows,
        scenarios={name: _scenario(observed, costs) for name, costs in COSTS},
    )


def run() -> bytes:
    """Generate all four days in order. No selection, data or parameter input."""
    with localcontext(Context(prec=160)):
        days = schedule()
        if tuple(d.name for d in days) != NAMES or any(
            d.ticks[0].at_ms != FIRST + n * DAY or d.ticks[-1].at_ms != FIRST + (n + 1) * DAY - 1
            or len(d.ticks) != 44 or d.stop_ms is not None for n, d in enumerate(days)
        ):
            raise ValueError("changed strategy schedule")
        windows = [_day(day) for day in days]
        result = dict(
            format=FORMAT, source="synthetic", initial_aud=START, registry=sha(DEFAULT.export()),
            rules=RULES, inputs=KEYS, cutoff="strictly_before", tie_order=SYMBOLS,
            entries_ms=ENTRY_MS, exit_after_ms=HOLD_MS, windows=windows, scored=NAMES[1:],
            holdouts={name: summarize(tuple(w["scenarios"][name]["comparison"]
                                            for w in windows[1:])) for name, _ in COSTS},
            coverage="scheduled_ticks_only", uncertainty="dependent_synthetic_cases_only",
            activation=False, learning=False,
        )
        raw = encode(result).encode("ascii")
        if len(raw) > MAX_BYTES:
            raise ValueError("oversized strategy report")
        return raw


def verify(report: bytes, expected_sha256: str) -> None:
    """Only the original bytes and a full regeneration from installed rules can pass."""
    if (
        type(report) is not bytes or not 0 < len(report) <= MAX_BYTES
        or type(expected_sha256) is not str or sha(report) != expected_sha256
    ):
        raise ValueError("strategy evidence mismatch")
    if run() != report:
        raise ValueError("strategy reproduction failed")
