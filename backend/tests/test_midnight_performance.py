"""M6 checks the risk ledger before releasing either synthetic day."""

from dataclasses import replace
from decimal import Decimal, localcontext
from shutil import copyfile
from threading import Event

import pytest
from sqlalchemy import update

from app.backtest.design import BTC, ETH, START
from app.backtest.midnight import measure_midnight
from app.backtest.returns import measure
from app.db import make_engine
from app.midnight import study
from app.midnight.tape import FIRST, LAST, Plan, record
from app.risk import journal, midnight


@pytest.fixture
def db():
    engine = make_engine("sqlite://")
    try:
        yield engine
    finally:
        engine.dispose()


def _no_credit(report):
    assert report["qualified"] is False and report["source"] == "synthetic"
    assert report["credited_learning_days"] == report["credited_paper_days"] == 0
    assert report["credited_trades"] == 0


def _withheld(report):
    _no_credit(report)
    assert not report["complete"] and report["reasons"] and report["days"] == []
    for key in ("max_drawdown_pct", "loss_days", "net_aud", "return_pct"):
        assert report[key] is None


@pytest.mark.parametrize("partial", [False, True])
@pytest.mark.parametrize("asset,stress,first,last", [
    (BTC, False, "50.04687459", "49.80807890"),
    (BTC, True, "50.02879165", "49.79023494"),
    (ETH, False, "49.86735417", "50.07556313"),
    (ETH, True, "49.84945089", "50.05745149"),
])
def test_first_day_excludes_same_time_price_and_next_day_uses_close(
    db, asset, partial, stress, first, last,
):
    plan = Plan(asset, partial, stress)
    records = record(plan)
    result = midnight.run(db, plan, records, mode="new")
    with localcontext() as ctx:
        ctx.prec = 3
        report = measure_midnight(db, plan, records, expected_receipt=result["receipt"])
    _no_credit(report)
    assert report["complete"] and not report["reasons"]
    assert report["closes"] == (first, last)
    assert report["last_ms"] == LAST and report["last_equity_aud"] == last
    assert report["peak_aud"] == result["state"]["limits"]["peak"]
    assert report["ticks"] == result["sequence"]
    assert report["loss_days"] == 1
    assert Decimal(report["net_aud"]) == Decimal(last) - 50
    assert Decimal(report["return_pct"]) == (Decimal(last) - 50) * 2
    assert report["max_drawdown_pct"] == report["observed_max_drawdown_pct"]
    assert Decimal(report["max_drawdown_pct"]) > 0
    one, two = report["days"]
    for day, begin, end, before, after in (
        (one, START, FIRST, "50.00", first), (two, FIRST, LAST, first, last),
    ):
        assert (day["start_ms"], day["end_ms"], day["until_ms"]) == (begin, end - 1, end)
        assert day["opening_aud"] == before and day["closing_aud"] == after
        net = Decimal(after) - Decimal(before)
        assert Decimal(day["net_aud"]) == net
        assert day["return_pct"] == format(net * 100 / Decimal(before), ".12f")
    # The original API never accepts same-time records as proof of continuity.
    _, rows = midnight.verified(db, plan, records)
    with pytest.raises(ValueError, match="sequence"):
        measure(rows, start_ms=START, end_ms=LAST, status="complete")
    points = [(dict(event, sequence=i), state) for i, (event, state) in enumerate(
        ((e, s) for e, s in rows if e.get("kind") != "midnight_close"), 1)]
    point_only = measure(points, start_ms=START, end_ms=points[-1][0]["at_ms"], status="complete")
    assert point_only["reasons"] == ["unverified_midnight"] and point_only["days"] == []


def test_reversal_changes_peak_and_drawdown_without_changing_daily_results():
    reports = []
    for path in ("ordinary", "reversal"):
        plan = Plan(path=path)
        records = record(plan)
        db = make_engine("sqlite://")
        try:
            result = midnight.run(db, plan, records, mode="new")
            reports.append(measure_midnight(db, plan, records, expected_receipt=result["receipt"]))
        finally:
            db.dispose()
    basic, reversal = reports
    assert basic["days"] == reversal["days"]
    assert Decimal(reversal["peak_aud"]) > Decimal(basic["peak_aud"])
    assert Decimal(reversal["max_drawdown_pct"]) > Decimal(basic["max_drawdown_pct"])


@pytest.mark.parametrize("path", ["suspension", "emergency", "drawdown"])
def test_safety_events_keep_the_prefix_and_suppress_the_entire_comparison(db, path):
    plan = Plan(path=path)
    records = record(plan)
    result = midnight.run(db, plan, records, mode="new")
    report = measure_midnight(db, plan, records, expected_receipt=result["receipt"])
    _withheld(report)
    if path == "suspension":
        assert report["suspended"] and "daily_suspension" in report["reasons"]
        assert report["closes"] == ()
    else:
        assert report["stop_reason"] == path and "stopped" in report["reasons"]
        if path == "drawdown":
            assert report["closes"] == ("58.03553327",)
            assert Decimal(report["observed_max_drawdown_pct"]) >= 10
        else:
            assert report["closes"] == ("50.04687459",)


@pytest.mark.parametrize("drop,kept", [(5, 0), (6, 1), (10, 1)])
def test_missing_evidence_cannot_release_a_partial_result(db, drop, kept):
    plan = Plan()
    original = record(plan)
    records = original[:drop] + original[drop + 1:]
    result = midnight.run(db, plan, records, mode="new")
    report = measure_midnight(db, plan, records, expected_receipt=result["receipt"])
    _withheld(report)
    assert len(report["closes"]) == kept
    assert report["boundary_missing"] == (drop != 6)
    assert report["last_equity_aud"] is None and report["evidence_error_ticks"] == 1
    assert "unverified_midnight" in report["reasons"]


class _PauseAfter(Event):
    def __init__(self, cut):
        super().__init__()
        self.remaining = cut

    def is_set(self):
        self.remaining -= 1
        return self.remaining < 0


def _seal(db, plan, records, cut):
    paused = midnight.run(db, plan, records, mode="new", shutdown=_PauseAfter(cut))
    assert paused["sequence"] == cut
    assert journal.emergency_stop(db) == cut + 1
    return midnight.run(db, plan, records, mode="verify")["receipt"]


@pytest.mark.parametrize("cut,kept", [(0, 0), (14, 1), (21, 2)])
def test_an_operator_stop_overrides_a_complete_source(db, cut, kept):
    plan = Plan()
    records = record(plan)
    receipt = _seal(db, plan, records, cut)
    report = measure_midnight(db, plan, records, expected_receipt=receipt)
    _withheld(report)
    assert report["stop_reason"] == "operator_emergency_stop"
    assert len(report["closes"]) == kept
    assert (report["last_ms"] is None) == (cut == 0)


def test_changed_db_or_changed_input_cannot_reuse_the_study_result(db):
    plan = Plan()
    records = record(plan)
    receipt = midnight.run(db, plan, records, mode="new")["receipt"]
    other = Plan(partial=True)
    with pytest.raises(ValueError):
        measure_midnight(db, other, record(other), expected_receipt=receipt)
    with db.begin() as conn:
        conn.execute(update(journal.entries).where(
            journal.entries.c.sequence == 8).values(record="{}"))
    with pytest.raises(ValueError):
        measure_midnight(db, plan, records, expected_receipt=receipt)


@pytest.mark.parametrize("field", ["days", "closes", "peak_aud", "net_aud", "return_pct"])
def test_performance_cannot_be_copied_from_a_changed_study(db, monkeypatch, field):
    plan = Plan()
    records = record(plan)
    receipt = midnight.run(db, plan, records, mode="new")["receipt"]
    expected = study.review(plan, records)
    changed = replace(expected, **{field: () if field in ("days", "closes") else "99"})
    monkeypatch.setattr(study, "review", lambda *_: changed)
    with pytest.raises(ValueError, match="disagree"):
        measure_midnight(db, plan, records, expected_receipt=receipt)


@pytest.mark.parametrize("cut", [20, 21])
def test_replacing_a_sealed_file_with_a_complete_ledger_fails_even_at_equal_length(
    tmp_path, cut,
):
    plan = Plan()
    records = record(plan)
    ledger = tmp_path / "ledger.db"
    clean = tmp_path / "unsealed.db"
    reference = make_engine(f"sqlite:///{clean}")
    try:
        complete = midnight.run(reference, plan, records, mode="new")
        assert complete["sequence"] == 21
    finally:
        reference.dispose()
    db = make_engine(f"sqlite:///{ledger}")
    try:
        receipt = _seal(db, plan, records, cut)
        assert receipt != complete["receipt"]
        _withheld(measure_midnight(db, plan, records, expected_receipt=receipt))
        db.dispose()
        copyfile(clean, ledger)
        with pytest.raises(ValueError, match="receipt"):
            measure_midnight(db, plan, records, expected_receipt=receipt)
    finally:
        db.dispose()


def test_external_receipt_is_mandatory_and_must_match(db):
    plan = Plan()
    records = record(plan)
    receipt = midnight.run(db, plan, records, mode="new")["receipt"]
    for invalid in (True, None, 21, "", receipt.encode(), receipt.upper(), receipt + "0"):
        with pytest.raises(ValueError, match="receipt"):
            measure_midnight(db, plan, records, expected_receipt=invalid)


def test_late_conflict_after_two_closes_removes_all_returns(db):
    plan = Plan()
    records = (*record(plan), b"unexpected")
    receipt = midnight.run(db, plan, records, mode="new")["receipt"]
    report = measure_midnight(db, plan, records, expected_receipt=receipt)
    _withheld(report)
    assert report["evidence_error_ticks"] == 1
    assert report["closes"] == ("50.04687459", "49.80807890")
    assert report["last_equity_aud"] is None
