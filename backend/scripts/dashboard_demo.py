"""Project only the pinned M7 synthetic holdouts into a read-only dashboard fixture."""

import json
import sys
from dataclasses import asdict
from decimal import Decimal
from typing import Any

from app.backtest.replay import sha
from app.strategies import run
from app.strategies.comparison import compare
from app.strategies.fixtures import NAMES, MarketDay, schedule
from scripts.strategy_demo import PIN

Row = dict[str, Any]
_ACCOUNTS = (
    ("primary", "baseline", "momentum"),
    ("challenger", "baseline", "reversion"),
    ("stress", "stress", "momentum"),
    ("btc", "baseline", "passive_btc"),
    ("eth", "baseline", "passive_eth"),
    ("cash", "baseline", "cash"),
)


def _account(name: str, case: Row, arm: str, clock: tuple[int, ...], evidence: str) -> Row:
    trial = case["trials"][arm]
    manifest = trial["manifest"]
    events = trial["events"]
    if (manifest["evidence_sha256"] != evidence
            or tuple(e["record"]["at_ms"] for e in events) != clock):
        raise ValueError("unmatched market or clock")

    orders = {order["order_id"]: order for order in manifest["orders"]}
    fills = []
    for i, event in enumerate(events):
        outcome = event["record"].get("outcome")
        if outcome is None or outcome["status"] == "pending":
            continue
        order = orders.pop(outcome["order_id"], None)
        if (order is None or outcome["status"] != "filled"
                or outcome["filled_quantity"] != order["quantity"]):
            raise ValueError("unexpected settlement in M7 fixture")
        posted = event["account"]
        fills.append(dict(
            i=i, side=order["side"], symbol=order["symbol"], quantity=outcome["filled_quantity"],
            price=outcome["vwap_usdt"], cash=posted["cash_aud"],
            realised=format(Decimal(posted["realized_aud"]), "f"), fees=posted["fees_aud"],
            order=outcome["order_id"],
        ))
    if orders or len(fills) != len(manifest["orders"]):
        raise ValueError("unmatched M7 orders")
    decisions = [
        dict(i=clock.index(d["at_ms"]), symbol=d["selected"], reason=d["reason"])
        for d in case["decisions"].get(arm, [])
    ]
    # Reported drawdown includes the pre-fill high. Points are post-event marks only.
    perf = trial["performance"]
    return dict(
        id=name, journal=trial["journal_sha256"], drawdown=perf["max_drawdown_pct"],
        points=[e["limits"]["equity"] for e in events], fills=fills, decisions=decisions,
        stopped=any(e["limits"]["stopped"] for e in events),
        suspended=any(e["limits"]["suspended"] for e in events), issues=perf["reasons"],
    )


def _window(row: Row, day: MarketDay) -> Row:
    if row["design"] != dict(name=day.name, stop_ms=None, ticks=[asdict(t) for t in day.ticks]):
        raise ValueError("unexpected M7 schedule")
    cases = row["scenarios"]
    for case in cases.values():
        paired = compare(case["trials"])
        if not paired["comparable"] or paired != case["comparison"]:
            raise ValueError("missing comparison evidence")
    clock = tuple(t.at_ms for t in day.ticks)
    evidence = cases["baseline"]["trials"]["cash"]["manifest"]["evidence_sha256"]
    return dict(
        id=day.name, start=clock[0], times=[at - clock[0] for at in clock],
        ticks=[dict(btc=t.btc, eth=t.eth) for t in day.ticks],
        accounts=[_account(name, cases[case], arm, clock, evidence)
                  for name, case, arm in _ACCOUNTS],
    )


def project(raw: bytes) -> bytes:
    """Check the exact evidence before parsing. No file, network or user input."""
    if type(raw) is not bytes or sha(raw) != PIN:
        raise ValueError("unverified M7 report")
    report = json.loads(raw)
    if (report["source"] != "synthetic" or report["initial_aud"] != "50.00"
            or report["activation"] is not False or report["learning"] is not False
            or report["scored"] != list(NAMES[1:])):
        raise ValueError("out of scope for the synthetic dashboard")
    windows = [_window(row, day)
               for row, day in zip(report["windows"][1:], schedule()[1:], strict=True)]
    ledger = dict(source="synthetic", sha256=PIN, initial="50.00", windows=windows)
    return json.dumps(ledger, allow_nan=False, separators=(",", ":")).encode("ascii") + b"\n"


if __name__ == "__main__":
    sys.stdout.buffer.write(project(run()))
