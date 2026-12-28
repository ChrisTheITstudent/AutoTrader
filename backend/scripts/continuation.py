"""Reproduce the single-interval dashboard evidence in disposable SQLite exercises."""

import sys
from contextlib import ExitStack
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory

from app.backtest.continuation import measure
from app.backtest.design import BTC, ETH
from app.db import make_engine
from app.midnight.continuation import Case
from app.midnight.late_orders import OUTCOMES, confirmation
from app.midnight.orders import Plan, Row, record
from app.midnight.tape import wire
from app.risk import continuation, late_orders, midnight_orders


def example(plan: Plan, outcome: str, path: str) -> Row:
    with TemporaryDirectory() as root, ExitStack() as handles:
        directory = Path(root).resolve()
        source, late, db = [make_engine("sqlite:///" + str(directory / (name + ".db")))
                            for name in ("source", "late", "continuation")]
        for ledger in (source, late, db):
            handles.callback(ledger.dispose)
        tape = record(plan)
        parent = midnight_orders.run(source, plan, tape, mode="new")["receipt"]
        proof = confirmation(plan, parent, outcome)
        linked = late_orders.run(late, source, plan, tape, proof, mode="new",
                                 expected_receipt=parent)["receipt"]
        case = Case(plan, parent, linked, outcome, path)
        result = continuation.run(db, source, late, case, mode="new")
        return measure(db, source, late, case, expected_receipt=result["receipt"])


def snapshot() -> bytes:
    cases = [example(Plan("unknown", asset, stress), outcome, path)
             for asset, stress, outcome in product((BTC, ETH), (False, True), OUTCOMES)
             for path in Case.paths(outcome)]
    return wire(dict(source="synthetic", initial_aud="50.00", credit=0, cases=cases)) + b"\n"


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("synthetic continuation takes no arguments")
    sys.stdout.buffer.write(snapshot())
