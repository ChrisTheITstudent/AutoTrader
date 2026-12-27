"""Synthetic fixture only. The illustrated minimum counts never confer credit."""

from dataclasses import FrozenInstanceError, replace
from typing import Any

import pytest

from app.qualification import (
    _FULL,
    _LEARN,
    _PRIMARY,
    _Day,
    _example,
    _Fill,
    _Freeze,
    _replay,
    rehearse,
)

LEARNING = _example(30, "normal")[:-1]
FROZEN = (*LEARNING, _Freeze(_PRIMARY))
BUY = _Fill(_PRIMARY, 1, 1, 30 * 1440, "buy", 10)
SELL = replace(BUY, execution=2, minute=BUY.minute + 1, side="sell")
UNKNOWN = replace(SELL, status="unknown")
GAP = (*_FULL[:-1], "gap")


def paper(number: int, *fills: _Fill) -> _Day:
    return _Day(number, _PRIMARY, records=fills)


def test_prefixes_and_restart_filtering_never_authorise_or_credit() -> None:
    for day in range(96):
        r = rehearse(day)
        assert r.source == "synthetic" and r.initial_aud == "50.00"
        assert r.credited_learning_days == r.credited_paper_days == r.credited_trades == 0
        assert not r.qualified and not r.damaged and not r.unresolved
        assert r.learning_days == min(day, 30) and r.paper_days == max(0, day - 30)
        assert r.frozen == (day >= 30) and r.review_example == (day == 95)
        assert r.duplicates == int(day >= 32) and r.excluded == min(3, max(day - 32, 0))
    assert [rehearse(d).trades for d in range(89, 96)] == [472, 480, 480, 488, 490, 497, 500]
    assert rehearse() == rehearse(90)
    with pytest.raises(FrozenInstanceError):
        setattr(r, "qualified", True)  # noqa: B010
    with pytest.raises(ValueError):
        replace(r, credited_trades=500)


def test_minimum_trades_alone_cannot_replace_minimum_days() -> None:
    events = _example(89, "normal")
    day = events[-1]
    assert isinstance(day, _Day)
    extra = tuple(
        replace(leg, lot=501+i, execution=1002+2*i+offset, minute=88*1440+100+2*i+offset)
        for i in range(28) for offset, leg in enumerate((BUY, SELL))
    )
    before = (*events[:-1], replace(day, records=day.records + extra))
    r = _replay(before)
    assert (r.paper_days, r.trades, r.review_example) == (59, 500, False)
    assert _replay((*before, paper(90))).review_example
    pending = replace(BUY, lot=530, execution=1100, minute=89*1440, status="unknown")
    assert not _replay((*before, paper(90, pending))).review_example


@pytest.mark.parametrize("scenario,days,trades", [
    ("outage", 64, 493), ("unknown", 65, 499), ("damaged", 0, 0),
])
def test_faults(scenario: str, days: int, trades: int) -> None:
    r = rehearse(95, scenario)
    assert (r.paper_days, r.trades) == (days, trades)
    assert r.damaged == (scenario == "damaged")
    assert r.incomplete_days == int(scenario == "outage")
    assert r.unresolved == int(scenario == "unknown")
    assert not r.qualified and not r.review_example
    assert r.credited_learning_days == r.credited_paper_days == r.credited_trades == 0


def test_freeze_is_prospective_and_requires_accepted_learning_days() -> None:
    partial = (*LEARNING[:-1], _Day(30, _LEARN, GAP))
    assert _replay(partial).learning_days == 29
    with pytest.raises(ValueError):
        _replay((*partial, _Freeze(_PRIMARY)))
    run = (*partial, _Day(31, _LEARN), _Freeze(_PRIMARY), paper(32))
    r = _replay(run)
    assert (r.learning_days, r.paper_days, r.incomplete_days) == (30, 1, 1)
    with pytest.raises(ValueError):
        _replay((*run, paper(33, BUY, SELL)))  # Both executions pre-date this freeze.


def test_reject_gaps_reordering_changed_candidate_and_reused_runs() -> None:
    for events in (
        (*LEARNING, paper(31)),
        (*LEARNING, _Day(31, _LEARN, records=(BUY,))),
        (*LEARNING, _Freeze(replace(_PRIMARY, number=1))),
        (*LEARNING, _Freeze(replace(_PRIMARY, account="challenger"))),
        (*FROZEN, _Freeze(_PRIMARY)),
        (*FROZEN, paper(32)),
        (*FROZEN, paper(31), paper(31)),
        (*FROZEN, paper(31), _Day(32, replace(_PRIMARY, version=2))),
        (*FROZEN, paper(31), _Day(32, replace(_PRIMARY, number=3))),
    ):
        with pytest.raises(ValueError):
            _replay(events)


def test_restart_late_resolution_reordered_partial_sales_and_terminal_refusal() -> None:
    prefix = (*FROZEN, paper(31, BUY, UNKNOWN))
    assert _replay(prefix).unresolved == 1
    resolved = (*prefix, paper(32, SELL), paper(33, BUY, UNKNOWN, SELL))
    r = _replay(resolved)
    assert (r.trades, r.unresolved, r.duplicates) == (1, 0, 3)
    assert _replay(resolved) == r and _replay(prefix).trades == 0
    refused = (*prefix, paper(32, replace(SELL, status="refused")))
    assert _replay(refused).unresolved == 1 and not _replay(refused).trades
    with pytest.raises(ValueError):
        _replay((*refused, paper(33, SELL)))
    first = replace(SELL, units=4)
    second = replace(SELL, execution=3, units=6, minute=SELL.minute+1)
    start = (*FROZEN, paper(31, BUY, second))
    assert _replay(start).unresolved == 1 and not _replay(start).trades
    assert _replay((*start, paper(32, first, second))).trades == 1


@pytest.mark.parametrize("fault", ["gap", "stale", "outage"])
def test_need_continuous_coverage_through_confirmation(fault: str) -> None:
    skipped = _Day(32, _PRIMARY, (fault, *_FULL[1:]))
    prefix = (*FROZEN, paper(31, BUY, UNKNOWN), skipped)
    r = _replay((*prefix, paper(33, SELL)))
    assert (r.paper_days, r.trades, r.excluded) == (2, 0, 1)
    # A later duplicate cannot revoke an already reconciled trade.
    old = _replay((*FROZEN, paper(31, BUY, SELL), skipped, paper(33, SELL)))
    assert (old.paper_days, old.trades, old.duplicates) == (2, 1, 1)


def test_foreign_fills_requests_and_counterfactuals_cannot_close_a_lot() -> None:
    other = [replace(_PRIMARY, version=2), replace(_PRIMARY, number=3),
             replace(_PRIMARY, account="challenger")]
    ignored = [replace(SELL, run=run) for run in other]
    ignored.extend(replace(SELL, status=s) for s in ("request", "hypothetical", "refused"))
    r = _replay((*FROZEN, paper(31, BUY, *ignored)))
    assert (r.trades, r.excluded, r.unresolved) == (0, 6, 1)


def test_contradictory_or_out_of_period_evidence_fails_closed() -> None:
    for records in (
        (SELL,), (BUY, replace(SELL, units=11)), (BUY, replace(SELL, side="buy")),
        (BUY, replace(SELL, asset="ETHUSDT")), (BUY, replace(SELL, minute=BUY.minute)),
        (BUY, replace(SELL, minute=31*1440)), (BUY, UNKNOWN, replace(SELL, units=9)),
        (BUY, SELL, replace(BUY, execution=3, lot=2), replace(SELL, execution=4, lot=2)),
    ):
        with pytest.raises(ValueError):
            _replay((*FROZEN, paper(31, *records)))


@pytest.mark.parametrize("bad", [True, -1, 96, 90.0, None, "live", {}, []])
def test_no_coercion_or_external_inputs(bad: Any) -> None:
    with pytest.raises(ValueError):
        rehearse(bad)
    with pytest.raises(ValueError):
        rehearse(95, bad)


def test_exact_internal_types_and_coverage() -> None:
    for fields in ({"version": True}, {"number": 0}, {"account": "other"}):
        with pytest.raises(ValueError):
            replace(_PRIMARY, **fields)
    for item in ({"execution": True}, {"units": 0}, {"minute": 1.0}, {"lot": -1},
                 {"status": "filled"}, {"asset": "other"}, {"side": "hold"}):
        with pytest.raises(ValueError):
            replace(BUY, **item)
    for hours in (_FULL[1:], (*_FULL, "observed"), (*_FULL[:-1], "assumed")):
        with pytest.raises(ValueError):
            _Day(31, _PRIMARY, hours)
