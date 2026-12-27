"""Rebuild each read-only account from synthetic M4 and M6 evidence."""

import sys
from decimal import Context, Decimal, localcontext
from itertools import product

from app.backtest.design import BTC, ETH
from app.backtest.midnight_orders import measure_orders
from app.db import make_engine
from app.midnight.orders import PATHS, Plan, Row, record
from app.midnight.tape import wire
from app.risk.midnight_orders import run, verified


def _points(plan: Plan, rows: list[tuple[Row, Row]]) -> list[Row]:
    points = []
    order: Row = {}
    filled = cancelled = "0.000"
    for event, state in rows:
        account, pending = state["account"], state["pending"]
        kind = "mark"
        if "request" in event:
            order = event["request"]
            filled = cancelled = "0.000"
            kind = "reserved"
        if event["kind"] == "order_close":
            kind = "close"
        if "confirmation" in event:
            kind = event["outcome"]["status"]
            reply = event["confirmation"]
            filled, cancelled = reply["filled"], reply["cancelled"]
        cash = account["cash_aud"]
        reserved = pending["debit"] if pending else "0.00"
        available = Decimal(cash) - Decimal(reserved)
        held = account["positions"][plan.asset]["quantity"]
        remaining = pending["order"]["quantity"] if pending else "0.000"
        requested = order.get("quantity", "0.000")
        if (available < 0 or (order.get("side") == "sell" and Decimal(remaining) > Decimal(held))
                or Decimal(filled) + Decimal(cancelled) + Decimal(remaining) != Decimal(requested)):
            raise ValueError("unreconciled reservation")
        points.append(dict(
            seq=event["sequence"], at=event["at_ms"], kind=kind,
            order=order.get("order_id"), side=order.get("side"), requested=requested,
            remaining=remaining, filled=filled, cancelled=cancelled, reserved=reserved,
            cash=cash, available=format(available, "f"), held=held,
            equity=None if kind == "unresolved" and plan.path == "unknown"
            else state["limits"]["equity"],
            fees=account["fees_aud"], realised=format(Decimal(account["realized_aud"]), "f"),
        ))
    return points


def _case(plan: Plan) -> Row:
    records = record(plan)
    db = make_engine("sqlite://")
    try:
        result = run(db, plan, records, mode="new")
        report = measure_orders(db, plan, records, expected_receipt=result["receipt"])
        checked, rows = verified(db, plan, records)
    finally:
        db.dispose()
    complete = plan.path in ("purchase", "sale", "partial", "cancel")
    if (checked != result or report["complete"] != complete or report["qualified"]
            or report["days"] or any(report[k] for k in (
                "credited_learning_days", "credited_paper_days", "credited_trades",
            ))):
        raise ValueError("unexpected synthetic order result")
    asset = plan.asset.removesuffix("USDT")
    cost = "stress" if plan.stress else "base"
    return dict(
        id=f"{asset.lower()}-{plan.path}-{cost}", asset=asset, path=plan.path, stress=plan.stress,
        receipt=result["receipt"], complete=complete, reason=None if complete else plan.path,
        net=report["net_aud"], realised=report["realised_aud"], fees=report["fees_aud"],
        windows=report["windows"], points=_points(plan, rows),
    )


def snapshot() -> bytes:
    with localcontext(Context(prec=160)):
        cases = [_case(Plan(*args)) for args in product(PATHS, (BTC, ETH), (False, True))]
        data = dict(version=1, source="synthetic", initial="50.00", credit=0, cases=cases)
        return wire(data) + b"\n"


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("synthetic order comparison takes no arguments")
    sys.stdout.buffer.write(snapshot())
