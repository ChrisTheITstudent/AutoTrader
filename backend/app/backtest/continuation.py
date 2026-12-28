"""M6 independently revalues each confirmed lot. No result across the earlier gap."""

from decimal import Context, Decimal, localcontext

from sqlalchemy import Engine

from app.backtest.design import BASE, BTC, STRESS
from app.backtest.late_orders import measure_late
from app.backtest.midnight_orders import _charges, _Posted, _require
from app.midnight.continuation import TIMES, Case
from app.midnight.late_orders import confirmation
from app.midnight.orders import Row, record
from app.risk import continuation


def measure(
    db: Engine, source: Engine, late: Engine, case: Case, *, expected_receipt: str,
) -> Row:
    """Require three independent checkpoints, including the prior blocked outcome."""
    earlier = measure_late(
        late, source, case.plan, record(case.plan),
        confirmation(case.plan, case.parent, case.outcome),
        expected_receipt=case.parent, expected_late=case.linked,
    )
    result, rows = continuation.verified(db, source, late, case)
    if type(expected_receipt) is not str or result["receipt"] != expected_receipt:
        raise ValueError("external continuation receipt mismatch")
    with localcontext(Context(prec=160)):
        return _measure(case, earlier, result, rows)


def _measure(case: Case, earlier: Row, result: Row, rows: list[tuple[Row, Row]]) -> Row:
    _require(earlier["blocked"] and earlier["net_aud"] is None and earlier["equity_aud"] is None
             and not earlier["windows"] and not earlier["qualified"] and result["prior_gap"]
             and not result["orders_allowed"] and result["credit"] == 0, "original gap")
    posted = _Posted(cash=Decimal(earlier["cash_aud"]), held=Decimal(earlier["quantity"]),
                     basis=Decimal(earlier["basis_aud"]), fees=Decimal(earlier["fees_aud"]))
    costs = STRESS if case.plan.stress else BASE
    asset = case.plan.asset
    peak = Decimal("50.00")
    points: list[Row] = []
    ticks = case.ticks()
    _require(len(rows) == (5 if case.path == "ordinary" else 3)
             and len(rows) == result["sequence"], "interval length")
    for n, (event, state) in enumerate(rows):
        tick = ticks[n]
        limits = state["limits"]
        posted.check(event["before"], asset)
        posted.check(state["account"], asset)
        _require(event["sequence"] == n + 1 and event["at_ms"] == limits["at_ms"] == TIMES[n]
                 and state["pending"] is None and not event["orders_allowed"]
                 and event["prior_gap"] and limits == event["limits"]
                 and not {"request", "decision", "outcome"} & event.keys(), "continuation")
        value = None
        if tick.depth:
            ask = Decimal(tick.btc if asset == BTC else tick.eth)
            gross = (ask - Decimal("0.01")) * posted.held
            value = posted.cash + _charges(gross, False, costs)[0]
            peak = max(peak, value)
            _require(not event["evidence_errors"] and event["mark_error"] is None
                     and Decimal(limits["equity"]) == value, "fresh valuation")
        else:
            _require(bool(event["evidence_errors"]) and limits["equity"] is None, "missing mark")
        emergency = case.path == "emergency" and n == 2
        drawdown = value is not None and value <= peak * Decimal("0.90")
        suspended = value is not None and value <= Decimal("49.00")
        reason = "emergency" if emergency else "drawdown" if drawdown else None
        _require(Decimal(limits["opening"]) == 50 and Decimal(limits["peak"]) == peak
                 and not limits["boundary_missing"] and limits["stopped"] == bool(reason)
                 and limits["stop_reason"] == reason and limits["suspended"] == suspended,
                 "retained limits")
        status = reason or ("suspended" if suspended else "gap" if value is None else "marked")
        points.append(dict(seq=n+1, at=tick.at_ms, status=status, peak=str(peak),
                           equity=str(value) if value is not None else None))
    end = points[-1]["status"]
    expected = "suspended" if case.path == "suspension" else case.path
    _require(end == ("marked" if case.path == "ordinary" else expected)
             and result["status"] == ("complete" if end == "marked" else "stopped"
                                      if end in ("emergency", "drawdown") else "withheld"),
             "final status")
    change = None
    if end == "marked":
        change = format(Decimal(points[-1]["equity"]) - Decimal(points[0]["equity"]), "f")
    return dict(asset=asset, stress=case.plan.stress, parent=case.parent, late=case.linked,
                receipt=result["receipt"], outcome=case.outcome, path=case.path,
                cash=earlier["cash_aud"], quantity=earlier["quantity"], fees=earlier["fees_aud"],
                gap=True, net=change, points=points)
