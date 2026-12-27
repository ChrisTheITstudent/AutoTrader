"""Build a read-only snapshot from the fixed synthetic comparison. No external inputs."""

from decimal import Decimal

from app.backtest.midnight import measure_midnight
from app.db import make_engine
from app.midnight.tape import Plan, Row, Tape, wire
from app.risk import midnight
from scripts.midnight_integration import examples


def _point(plan: Plan, event: Row, state: Row) -> Row:
    account, limits = state["account"], state["limits"]
    outcome = event.get("outcome", {}).get("status")
    if outcome:
        kind = {"filled": "fill", "partial": "partial", "pending": "pending"}[outcome]
    elif "request" in event:
        kind = "request"
    else:
        kind = {
            None: "mark", "midnight_mark": "mark", "midnight_close": "close",
            "midnight_refusal": "refusal",
        }[event.get("kind")]
    return dict(
        seq=event["sequence"], at=event["at_ms"], kind=kind, equity=limits["equity"],
        peak=limits["peak"], opening=limits["opening"], cash=account["cash_aud"],
        fees=account["fees_aud"], held=account["positions"][plan.asset]["quantity"],
        stop=limits["stop_reason"], suspended=limits["suspended"],
    )


def _project(fault: str, plan: Plan, tape: Tape) -> Row:
    db = make_engine("sqlite://")
    try:
        published = midnight.run(db, plan, tape, mode="new")
        measured = measure_midnight(db, plan, tape, expected_receipt=published["receipt"])
        checked, rows = midnight.verified(db, plan, tape)
    finally:
        db.dispose()
    if (published != checked or measured["complete"] != (not fault)
            or measured["qualified"] or any(measured[k] for k in (
                "credited_learning_days", "credited_paper_days", "credited_trades",
            ))):
        raise ValueError("unexpected midnight comparison")
    lot = plan.lot()
    account = published["state"]["account"]
    asset = plan.asset.removesuffix("USDT")
    quantity = "partial" if plan.partial else "full"
    cost = "stress" if plan.stress else "base"
    days = [
        dict(opening=d["opening_aud"], closing=d["closing_aud"],
             net=d["net_aud"], returnPct=d["return_pct"])
        for d in measured["days"]
    ]
    return dict(
        id=fault or f"{asset.lower()}-{quantity}-{cost}", asset=asset,
        partial=plan.partial, stress=plan.stress, receipt=published["receipt"],
        filled=lot.filled, cancelled=lot.cancelled, cash=account["cash_aud"],
        fees=account["fees_aud"], realised=format(Decimal(account["realized_aud"]), "f"),
        complete=measured["complete"], reasons=measured["reasons"], net=measured["net_aud"],
        returnPct=measured["return_pct"], drawdown=measured["max_drawdown_pct"],
        suspended=measured["suspended"], stop=measured["stop_reason"], days=days,
        points=[_point(plan, e, s) for e, s in rows],
    )


def snapshot() -> bytes:
    cases = [_project(fault, plan, tape) for fault, plan, tape in examples()]
    return wire(dict(source="synthetic", version=1, initial="50.00", credit=0, cases=cases)) + b"\n"
