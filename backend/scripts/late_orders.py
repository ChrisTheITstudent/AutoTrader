"""Eight independent synthetic comparisons. Never combine the two hypothetical outcomes."""

import sys
from itertools import product

from app.backtest.design import BTC, ETH
from app.backtest.late_orders import measure_late
from app.db import make_engine
from app.midnight.late_orders import OUTCOMES, confirmation
from app.midnight.orders import Plan, Row, record
from app.midnight.tape import wire
from app.risk import late_orders, midnight_orders


def example(plan: Plan, outcome: str) -> Row:
    source, db = make_engine("sqlite://"), make_engine("sqlite://")
    try:
        tape = record(plan)
        parent = midnight_orders.run(source, plan, tape, mode="new")["receipt"]
        reply = confirmation(plan, parent, outcome)
        result = late_orders.run(db, source, plan, tape, reply, expected_receipt=parent, mode="new")
        return measure_late(db, source, plan, tape, reply, expected_receipt=parent,
                            expected_late=result["receipt"])
    finally:
        source.dispose()
        db.dispose()


def snapshot() -> bytes:
    cases = [example(Plan("unknown", asset, stress), outcome)
             for asset, stress, outcome in product((BTC, ETH), (False, True), OUTCOMES)]
    return wire(dict(source="synthetic", initial_aud="50.00", credit=0, cases=cases)) + b"\n"


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("synthetic late replies take no arguments")
    sys.stdout.buffer.write(snapshot())
