"""Closed simulator replies for the original unresolved overnight buy."""

import re
from dataclasses import asdict

from app.midnight.orders import END, FIRST, STEP, Plan
from app.midnight.tape import wire

VERSION = "autotrader.synthetic.late-orders.v1"
OUTCOMES = ("filled", "cancelled")


def confirmation(plan: Plan, expected_receipt: str, outcome: str) -> bytes:
    """An invented venue record and a separate, fixed account statement.

    The statement amounts are fixture values. The readers must reproduce
    them from the original reservation, execution levels and cost schedule.
    """
    if (type(plan) is not Plan or Plan(**asdict(plan)).path != "unknown"
            or type(expected_receipt) is not str
            or not re.fullmatch("[0-9a-f]{64}", expected_receipt)
            or type(outcome) is not str or outcome not in OUTCOMES):
        raise ValueError("expected a synthetic late order")
    effective = FIRST + (STEP if plan.stress else 0)
    fill = outcome == "filled"
    cash, debit, fees, exchange, conversion = (
        ("40.97297975", "9.02702025", "0.02702025", "0.00900000", "0.01352025")
        if plan.stress else
        ("40.98199100", "9.01800900", "0.01800900", "0.00600000", "0.00900900")
    )
    # A venue cancellation has no execution or fees. Never invent a local cancel request.
    quantity = "0.060" if fill else "0.000"
    return wire(dict(
        format=VERSION, source="synthetic", parent=expected_receipt, plan=asdict(plan),
        order=asdict(plan.requests()[0]), status=outcome, effective_ms=effective,
        received_ms=END + STEP, filled=quantity, cancelled="0.000" if fill else "0.060",
        price_usdt="100.00" if fill else None, exchange_fee_usdt=exchange if fill else "0",
        fx_aud="1.500" if fill else None, fx_fee_aud=conversion if fill else "0",
        statement=dict(at_ms=END + 2 * STEP, cash_aud=cash if fill else "50.00",
                       basis_aud=debit if fill else "0", quantity=quantity,
                       fees_aud=fees if fill else "0", realised_aud="0"),
    ))
