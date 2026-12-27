"""M6 charges a fill once, in its settlement window, regardless of the request time."""

from decimal import Decimal, localcontext
from threading import Event

import pytest

from app.backtest.design import BTC, ETH
from app.backtest.midnight_orders import measure_orders
from app.db import make_engine
from app.midnight.orders import END, FIRST, START, Plan, record
from app.risk import journal, midnight_orders


@pytest.fixture
def db():
    engine = make_engine("sqlite://")
    try:
        yield engine
    finally:
        engine.dispose()


def _measure(db, plan):
    tape = record(plan)
    result = midnight_orders.run(db, plan, tape, mode="new")
    with localcontext() as ctx:
        ctx.prec = 4
        report = measure_orders(db, plan, tape, expected_receipt=result["receipt"])
    assert report["qualified"] is False and report["source"] == "synthetic"
    assert report["credited_learning_days"] == report["credited_paper_days"] == 0
    assert report["credited_trades"] == 0 and report["days"] == []
    assert report["loss_days"] is None
    return report


def _withheld(report):
    assert not report["complete"] and report["reasons"] and report["windows"] == []
    for name in ("net_aud", "return_pct", "max_drawdown_pct"):
        assert report[name] is None


@pytest.mark.parametrize("asset", [BTC, ETH])
@pytest.mark.parametrize("path", ["purchase", "partial", "cancel", "sale"])
@pytest.mark.parametrize("stress,held,sold,entry_fees,total_fees", [
    (False, "-0.04288562", "-0.03390960", "0.01800900000", "0.03600419460"),
    (True, "-0.06087873", "-0.05191169", "0.02702025000", "0.05400628190"),
])
def test_only_posted_fills_change_partial_window_results(
    db, asset, path, stress, held, sold, entry_fees, total_fees,
):
    report = _measure(db, Plan(path, asset, stress))
    assert report["complete"] and not report["reasons"]
    before, after = report["windows"]
    assert before["label"] == "before" and after["label"] == "after"
    assert (before["start_ms"], before["end_ms"]) == (START, FIRST - 1)
    assert (after["start_ms"], after["end_ms"]) == (FIRST, END)
    assert before["closing_aud"] == after["opening_aud"] == report["closes"][0]
    assert after["closing_aud"] == report["last_equity_aud"]
    assert Decimal(before["opening_aud"]) == 50
    assert Decimal(before["realised_aud"]) == 0
    assert before["fills"] == int(path == "sale")
    assert after["fills"] == int(path != "cancel")
    net = Decimal(sold if path == "sale" else 0 if path == "cancel" else held)
    fees = Decimal(total_fees if path == "sale" else 0 if path == "cancel" else entry_fees)
    assert Decimal(report["net_aud"]) == net == Decimal(report["return_pct"]) / 2
    assert Decimal(before["net_aud"]) == (Decimal(held) if path == "sale" else 0)
    assert Decimal(before["net_aud"]) + Decimal(after["net_aud"]) == net
    assert Decimal(report["fees_aud"]) == fees
    assert Decimal(before["fees_aud"]) == (Decimal(entry_fees) if path == "sale" else 0)
    assert Decimal(before["fees_aud"]) + Decimal(after["fees_aud"]) == fees
    assert Decimal(after["realised_aud"]) == Decimal(report["realised_aud"]) == (
        net if path == "sale" else 0
    )


@pytest.mark.parametrize("stress", [False, True])
@pytest.mark.parametrize("path", ["unknown", "emergency", "drawdown", "suspension"])
def test_prior_close_retained_but_no_window_on_uncertainty_or_safety_event(db, path, stress):
    report = _measure(db, Plan(path, ETH, stress))
    _withheld(report)
    assert len(report["closes"]) == 1 and Decimal(report["realised_aud"]) == 0
    if path in ("drawdown", "emergency"):
        assert report["stop_reason"] == path
    elif path == "suspension":
        assert report["suspended"] and "daily_suspension" in report["reasons"]
    else:
        assert "unresolved" in report["reasons"]
        assert report["last_equity_aud"] is None


@pytest.mark.parametrize("drop", [0, 1, 9, 10, 14])
def test_missing_record_withholds_both_partial_windows(db, drop):
    plan = Plan()
    tape = record(plan)
    changed = tape[:drop] + tape[drop + 1:]
    if drop == 0:
        with pytest.raises(ValueError, match="manifest"):
            midnight_orders.run(db, plan, changed, mode="new")
        return
    result = midnight_orders.run(db, plan, changed, mode="new")
    report = measure_orders(db, plan, changed, expected_receipt=result["receipt"])
    _withheld(report)
    assert report["last_equity_aud"] is None
    assert len(report["closes"]) == int(drop > 9)


def test_manual_seal_invalidates_the_saved_performance_receipt(db):
    plan = Plan()
    tape = record(plan)
    published = midnight_orders.run(db, plan, tape, mode="new")
    journal.emergency_stop(db)
    with pytest.raises(ValueError, match="receipt"):
        measure_orders(db, plan, tape, expected_receipt=published["receipt"])
    sealed = midnight_orders.run(db, plan, tape, mode="verify")
    report = measure_orders(db, plan, tape, expected_receipt=sealed["receipt"])
    _withheld(report)
    assert report["stop_reason"] == "operator_emergency_stop"


def test_manual_seal_before_first_observation_has_no_mark(db):
    plan = Plan()
    tape = record(plan)
    stop = Event()
    stop.set()
    midnight_orders.run(db, plan, tape, mode="new", shutdown=stop)
    journal.emergency_stop(db)
    sealed = midnight_orders.run(db, plan, tape, mode="verify")
    report = measure_orders(db, plan, tape, expected_receipt=sealed["receipt"])
    _withheld(report)
    assert report["last_equity_aud"] is None and not report["closes"]


@pytest.mark.parametrize("index,part,key,field", [
    (7, 0, "request", "order_id"),
    (7, 1, "pending", "debit"),
    (9, 0, "confirmation", "filled"),
    (9, 0, "outcome", "fx_fee_aud"),
    (9, 1, "account", "cash_aud"),
])
def test_independent_m6_check_refuses_inconsistent_fields(db, monkeypatch, index, part, key, field):
    plan = Plan()
    tape = record(plan)
    published = midnight_orders.run(db, plan, tape, mode="new")
    result, rows = midnight_orders.verified(db, plan, tape)
    rows[index][part][key][field] = "0"
    monkeypatch.setattr(midnight_orders, "verified", lambda *_: (result, rows))
    with pytest.raises(ValueError, match="unreconciled"):
        measure_orders(db, plan, tape, expected_receipt=published["receipt"])
