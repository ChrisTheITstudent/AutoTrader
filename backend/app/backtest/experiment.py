"""Deterministic offline backtests. The only public inputs select built-in synthetic suites."""

from dataclasses import asdict
from decimal import Context, Decimal, localcontext
from itertools import pairwise
from typing import Any

from app.backtest.design import BASE, BTC, DAY, STRESS, Window, days, faults
from app.backtest.replay import REQUIRED, Prepared, prepare, replay_trial, sha
from app.influences import DEFAULT
from app.paper.history import START, encode
from app.risk.limits import next_boundary_ms

Row = dict[str, Any]
FORMAT = "autotrader.backtest.v1"
MAX_BYTES = 16 * 1024 * 1024
ASSUMPTIONS = (("baseline", BASE), ("stress", STRESS))
ARMS = ("probe", "cash", "passive")


def _schedule(windows: tuple[Window, ...]) -> None:
    # Separate accounts and disjoint observation windows. Only the last two are scored.
    if tuple(w.name for w in windows) != ("practice", "holdout_1", "holdout_2"):
        raise ValueError("incomplete walk-forward schedule")
    for a, b in pairwise(windows):
        if a.ticks[-1].at_ms + 1 != b.ticks[0].at_ms:
            raise ValueError("non-consecutive test days")
    for w in windows:
        start = w.ticks[0].at_ms
        if (
            next_boundary_ms(start) != start + DAY or w.ticks[-1].at_ms != start + DAY - 1
            or tuple(p.at_ms - start for p in w.probes) != (1500, 3500, 5500, 7500)
            or w.probes[0].symbol != BTC or w.probes[0].side != "buy"
            or w.stop_ms is not None
        ):
            raise ValueError("invalid walk-forward window")


def _inputs(data: Prepared) -> Row:
    return dict(
        design=asdict(data.window), archives_sha256=[sha(raw) for raw in data.segments],
        publications_sha256=sha(data.publications), observations=data.observations,
        influences_sha256=data.influences_sha256,
    )


def _compare(data: Prepared, trials: dict[str, Row]) -> Row:
    errors = [name for name in ARMS if not trials[name]["performance"]["days"]]
    if any(row["request"] is None for row in data.observations):
        errors.append("missing_inputs")
    if trials["passive"]["accounting"]["counts"].get("settlement_filled", 0) != 1:
        errors.append("no_passive_entry")
    if errors:
        return dict(comparable=False, reasons=errors, excess_aud=None)
    # All three use the same ticks and cost schedule. Never replace a failed passive
    # entry with cash or discard one side of a failed pair.
    net = {name: Decimal(trials[name]["performance"]["net_aud"]) for name in ARMS}
    return dict(comparable=True, reasons=[], excess_aud={
        name: format(net["probe"] - net[name], "f") for name in ("cash", "passive")
    })


def _day(window: Window) -> Row:
    data = prepare(window)
    scenarios = {}
    for label, costs in ASSUMPTIONS:
        trials = {arm: replay_trial(data, arm, costs) for arm in ARMS}
        scenarios[label] = dict(trials=trials, comparison=_compare(data, trials))
    return dict(**_inputs(data), scenarios=scenarios)


def _range(values: list[Decimal]) -> Row:
    return dict(minimum=format(min(values), "f"), maximum=format(max(values), "f"))


def _holdouts(windows: list[Row], label: str) -> Row:
    paired = [w["scenarios"][label] for w in windows[1:]]
    valid = sum(s["comparison"]["comparable"] for s in paired)
    if valid != len(paired):
        return dict(expected=len(paired), comparable=valid, ranges=None, loss_days=None)
    probe = [s["trials"]["probe"]["performance"] for s in paired]
    return dict(
        expected=len(paired), comparable=valid, loss_days=sum(p["loss_days"] for p in probe),
        ranges=dict(
            return_pct=_range([Decimal(p["return_pct"]) for p in probe]),
            excess_aud={
                arm: _range([Decimal(s["comparison"]["excess_aud"][arm]) for s in paired])
                for arm in ("cash", "passive")
            },
        ),
    )


def run(suite: str = "walk_forward") -> bytes:
    """Build one canonical experiment without files, accounts, data downloads or training."""
    if type(suite) is not str or suite not in ("walk_forward", "faults"):
        raise ValueError("expected built-in synthetic suite")
    with localcontext(Context(prec=160)):
        result: Row = dict(
            format=FORMAT, suite=suite, source="synthetic", initial_aud=START,
            registry_sha256=sha(DEFAULT.export()), required_inputs=REQUIRED,
            cutoff="strictly_before", coverage="scheduled_ticks_only",
            uncertainty="descriptive_only_no_independence_or_profitability_inference",
        )
        if suite == "walk_forward":
            schedule = days()
            _schedule(schedule)
            windows = [_day(w) for w in schedule]
            result.update(
                windows=windows, scored=[w.name for w in schedule[1:]],
                holdouts={name: _holdouts(windows, name) for name, _ in ASSUMPTIONS},
            )
        else:
            cases = {}
            for case in faults():
                data = prepare(case)
                cases[case.name] = dict(**_inputs(data), trial=replay_trial(data, "probe", BASE))
            result["cases"] = cases
        raw = encode(result).encode("ascii")
        if len(raw) > MAX_BYTES:
            raise ValueError("oversized synthetic report")
        return raw


def verify(raw: bytes, expected_sha256: str, *, suite: str = "walk_forward") -> None:
    """Retain the expected digest separately. Regenerate from code, never replay supplied JSON."""
    if (
        type(raw) is not bytes or not 0 < len(raw) <= MAX_BYTES
        or type(expected_sha256) is not str or sha(raw) != expected_sha256
    ):
        raise ValueError("backtest evidence mismatch")
    if run(suite) != raw:
        raise ValueError("backtest reproduction failed")
