"""Exercise M4 and M6 on fixed synthetic evidence only, with disposable ledgers."""

import json
import sys
from collections.abc import Iterator
from dataclasses import asdict
from decimal import Decimal
from itertools import product

from app.backtest.design import BTC, ETH
from app.backtest.midnight import measure_midnight
from app.db import make_engine
from app.midnight.tape import CHANNELS, Plan, Row, Tape, record, wire
from app.risk import midnight


def _case(plan: Plan, records: Tape, *, expected: bool) -> Row:
    db = make_engine("sqlite://")
    try:
        risk = midnight.run(db, plan, records, mode="new")
        # Keep the writer's receipt in memory, independent of the risk database.
        performance = measure_midnight(db, plan, records, expected_receipt=risk["receipt"])
    finally:
        db.dispose()
    if (performance["complete"] is not expected or performance["qualified"]
            or any(performance[k] for k in (
                "credited_learning_days", "credited_paper_days", "credited_trades",
            ))):
        raise ValueError("unexpected synthetic midnight result")
    account = risk["state"]["account"]
    lot = plan.lot()
    return dict(
        plan=asdict(plan), filled=lot.filled, cancelled=lot.cancelled,
        realised_aud=format(Decimal(account["realized_aud"]), "f"),
        journal_status=risk["status"],
        committed_records=risk["sequence"], receipt=risk["receipt"], performance=performance,
    )


def examples() -> Iterator[tuple[str, Plan, Tape]]:
    """A blank fault name identifies each ordinary account."""
    for asset, partial, stress in product((BTC, ETH), (False, True), (False, True)):
        plan = Plan(asset, partial, stress)
        yield "", plan, record(plan)

    for path in ("suspension", "drawdown", "emergency"):
        plan = Plan(path=path)
        yield path, plan, record(plan)

    plan = Plan(partial=True)
    full = record(plan)
    first = next(i for i, raw in enumerate(full) if json.loads(raw).get("kind") == "closed_before")
    unknown = json.loads(full[first-1])
    unknown["feeds"][CHANNELS.index("orders")]["value"]["known"] = False
    late = json.loads(full[first])
    late["received_ms"] += 1
    for fault, tape in (
        ("unknown_order", (*full[:first-1], wire(unknown), *full[first:])),
        ("late_close", (*full[:first], wire(late), *full[first+1:])),
        ("missing_close", full[:-1]),
    ):
        yield fault, plan, tape


def demo() -> Row:
    cases, refusals = [], {}
    for fault, plan, records in examples():
        result = _case(plan, records, expected=not fault)
        if fault:
            refusals[fault] = result
        else:
            cases.append(result)
    return dict(
        scope="synthetic_midnight_integration", initial_aud="50.00",
        qualification_credit=False, cases=cases, refusals=refusals,
    )


if __name__ == "__main__":
    if sys.argv[1:]:
        raise SystemExit("This synthetic demonstration takes no arguments.")
    print(json.dumps(demo(), indent=2))
