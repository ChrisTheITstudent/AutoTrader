"""Verify a late synthetic posting while withholding the original interval and all credit."""

import json
from decimal import Context, Decimal, localcontext

from sqlalchemy import Engine

from app.backtest.design import BASE, STRESS
from app.backtest.midnight_orders import _Posted, _require, measure_orders
from app.midnight.orders import END, FIRST, STEP, Plan, Row, Tape
from app.risk import late_orders


def measure_late(
    db: Engine, source: Engine, plan: Plan, records: Tape, reply: bytes, *,
    expected_receipt: str, expected_late: str,
) -> Row:
    original = measure_orders(source, plan, records, expected_receipt=expected_receipt)
    _require(not original["complete"] and original["last_equity_aud"] is None
             and not original["windows"] and original["net_aud"] is None, "original interval")
    linked = late_orders.run(db, source, plan, records, reply, expected_receipt=expected_receipt,
                             mode="verify")
    if type(expected_late) is not str or linked["receipt"] != expected_late:
        raise ValueError("external late receipt mismatch")
    with localcontext(Context(prec=160)):
        proof, state = json.loads(reply), linked["state"]
        at, received, confirmed = state["effective_ms"], state["received_ms"], state["confirmed_ms"]
        hold = state["original_hold"]
        _require(linked["sequence"] == 1 and linked["status"] == "complete"
                 and state["blocked"] and hold["invalidated"] and proof["order"] == hold["order"]
                 and state["parent"] == expected_receipt == proof["parent"]
                 and at == FIRST + int(plan.stress) * STEP and at <= END < received < confirmed
                 and Decimal(proof["filled"]) + Decimal(proof["cancelled"])
                 == Decimal(hold["order"]["quantity"]), "late identity and timing")
        posted = _Posted()
        if state["status"] == "filled":
            # Validate the original reservation as it was immediately before the hold.
            # This is a temporary accounting input. The source stays invalidated.
            posted.post(dict(hold, invalidated=False), state["outcome"], at,
                        STRESS if plan.stress else BASE)
        else:
            _require(state["status"] == "cancelled" and state["outcome"] is None
                     and Decimal(proof["cancelled"]) == Decimal(hold["order"]["quantity"]),
                     "late cancellation")
        posted.check(state["account"], plan.asset)
        return dict(
            source="synthetic", asset=plan.asset, stress=plan.stress, parent=expected_receipt,
            receipt=expected_late, status=state["status"], effective_ms=at, received_ms=received,
            confirmed_ms=confirmed, original_reserved_aud=hold["debit"], original="unresolved",
            cash_aud=str(posted.cash), basis_aud=str(posted.basis), quantity=str(posted.held),
            fees_aud=format(posted.fees, "f"), realised_aud="0", fills=posted.fills,
            blocked=True, net_aud=None, equity_aud=None, windows=[], qualified=False,
            credited_learning_days=0, credited_paper_days=0, credited_trades=0,
        )
