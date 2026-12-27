"""Fixed synthetic comparison only. No file, configuration, market or order input."""

import json
import sys
from dataclasses import asdict
from decimal import Decimal
from itertools import product

from app.backtest.design import BASE, BTC, ETH, STRESS, Probe, Window
from app.backtest.replay import prepare, replay_trial
from app.backtest.tape import Tick
from app.midnight.restart import recover
from app.midnight.study import Review, review
from app.midnight.tape import FIRST, STEP, Plan, Row, Tape, digest, record


def _control(plan: Plan, expected: Review) -> Row:
    """Same opening quantity, costs and prices around midnight on a SHORT M4 path."""
    ticks = tuple(
        Tick(FIRST + t, "101.00" if t == -STEP else "98.00" if t == 0 else "100.00",
             "99.00" if t == -STEP else "103.00" if t == 0 else "100.00",
             ask_qty="0.060" if plan.partial and t in (-2000, -1500) else "1")
        for t in range(-4000, 1, STEP)
    )
    probe = Probe(FIRST - 2500, plan.asset, "buy", "0.061" if plan.partial else "0.060",
                  "IOC" if plan.partial else "FOK")
    data = prepare(Window("point-control", ticks, (probe,)))
    trial = replay_trial(data, "probe", STRESS if plan.stress else BASE)
    before, after = trial["events"][-2:]
    perf = trial["performance"]
    lot = plan.lot()
    side = before["account"]["positions"][plan.asset]
    if (before["limits"]["equity"] != expected.closes[0]
            or Decimal(before["account"]["cash_aud"]) != lot.portfolio.cash_aud
            or Decimal(before["account"]["fees_aud"]) != lot.portfolio.fees_aud
            or Decimal(side["quantity"]) != lot.portfolio.positions[plan.asset].quantity
            or Decimal(side["basis_aud"]) != lot.portfolio.positions[plan.asset].basis_aud
            or before["account"] != after["account"]
            or before["record"]["observation"]["qualified_until_ms"] != FIRST - STEP
            or not after["limits"]["boundary_missing"]
            or after["record"]["boundary_equity"] is not None
            or perf["complete"] or perf["net_aud"] is not None
            or perf["return_pct"] is not None or perf["reasons"] != ["unverified_midnight"]):
        raise ValueError("point-only comparison changed")
    return dict(journal=trial["journal_sha256"], reason=perf["reasons"][0],
                previous_mark=before["limits"]["equity"], return_pct=None)


def _check(plan: Plan, rows: Tape) -> Review:
    reference = review(plan, rows)
    # Lose the reply on each closing record in separate database copies.
    cuts = [i for i, raw in enumerate(rows, 1) if json.loads(raw).get("kind") == "closed_before"]
    for cut in cuts:
        if review(plan, recover(rows, cut)) != reference:
            raise ValueError("reopened result changed")
    return reference


def demo() -> Row:
    cases = []
    for asset, partial, stress in product((BTC, ETH), (False, True), (False, True)):
        plan = Plan(asset, partial, stress)
        lot = plan.lot()
        rows = record(plan)
        result = _check(plan, rows)
        if result.status != "verified" or len(result.days) != 2:
            raise ValueError("failed reference run")
        cases.append(dict(
            plan=asdict(plan), opening_journal=lot.journal, transcript_tip=digest(rows[-1]),
            quantity=lot.filled, cancelled=lot.cancelled, cash_aud=str(lot.portfolio.cash_aud),
            realised_aud=format(lot.portfolio.realized_aud, "f"),
            point_control=_control(plan, result), shadow=asdict(result),
        ))
    refusals = {}
    for path in ("suspension", "drawdown", "emergency", "missing_first_barrier"):
        plan = Plan(path=path if path != "missing_first_barrier" else "ordinary")
        rows = record(plan)
        if path == "missing_first_barrier":
            rows = tuple(r for r in rows if not (
                json.loads(r).get("kind") == "closed_before" and json.loads(r)["at"] == FIRST
            ))
        refused = _check(plan, rows)
        if refused.status != "withheld" or refused.net_aud is not None:
            raise ValueError("invalid evidence produced a return")
        refusals[path] = asdict(refused)
    return dict(scope="synthetic_midnight_study", initial_aud="50.00",
                value_basis="open lot at estimated exit after costs",
                qualification_credit=False, cases=cases, refusals=refusals)


if __name__ == "__main__":
    if sys.argv[1:]:
        raise SystemExit("This synthetic demonstration takes no arguments.")
    print(json.dumps(demo(), indent=2))
