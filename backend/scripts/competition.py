"""Reconcile every synthetic comparison against its reviewed dashboard fixture."""

import json
import sys
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from typing import Any

from app.backtest.design import STRESS
from app.competition.paths import COUNT, START, tape
from app.competition.replay import run
from app.ml_lab.design import ASSETS, HORIZONS, label

PIN = "aab65f99f7c0668ae8f180d2351ee33be22095782ef8135832b2270a514c147e"
FILE = Path(__file__).resolve().parents[2] / "frontend" / "src" / "competition.json"
Row = dict[str, Any]


def fixed_choices(baseline: Row, stress: Row) -> Decimal:
    """Apply higher costs to unchanged baseline choices as a separate sensitivity test."""
    holds = {a["rule"]: a["cases"] for a in stress["accounts"] if a["rule"] in ("btc", "eth")}
    total = Decimal(0)
    for i, case in enumerate(baseline["cases"]):
        if case["status"] in ("Cash", "Skipped"):
            continue
        symbol = case["symbol"]
        net = None
        if case["seconds"] is not None:
            row = label(START + i, tape(i), ASSETS[("BTC", "ETH").index(symbol)], STRESS)
            net = row.net[HORIZONS.index(case["seconds"])]
        if net is None:
            net = Decimal(holds[symbol.lower()][i]["net"])
        total += net
    return total / COUNT


def check() -> Row:
    generated = run().encode("ascii")
    if (sha256(generated).hexdigest() != PIN
            or FILE.read_bytes().replace(b"\r\n", b"\n") != generated):
        raise ValueError("unverified competition")
    data = json.loads(generated)
    baseline, stress = data["profiles"]
    summaries: list[Row] = []
    for a in baseline["accounts"]:
        summaries.append(dict(uid=a["uid"], fixed_stress=format(fixed_choices(a, stress), ".8f")))
    return dict(scope="synthetic_competition", status="verified", sha256=PIN,
                episodes=COUNT, profiles=2, accounts=len(summaries), credit=data["credit"],
                sensitivity=summaries)


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("The offline competition takes no arguments.")
    try:
        print(json.dumps(check(), sort_keys=True))
    except (ValueError, OSError):
        raise SystemExit("Competition unavailable. Check the complete reviewed copy.") from None
