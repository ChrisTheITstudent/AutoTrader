"""The user-facing example must separate refused histories from actual zero results."""

import json
import subprocess
import sys
from decimal import Decimal

import pytest

from app.backtest.midnight import measure_midnight
from app.db import make_engine
from app.midnight.tape import CHANNELS, Plan, digest, record, wire
from app.risk import midnight
from scripts.midnight_integration import demo


def test_fixed_report_contains_only_synthetic_unrealised_changes() -> None:
    report = demo()
    assert report["scope"] == "synthetic_midnight_integration"
    assert report["initial_aud"] == "50.00" and not report["qualification_credit"]
    cases = report["cases"]
    assert len(cases) == len({case["receipt"] for case in cases}) == 8
    for case in cases:
        assert Decimal(case["realised_aud"]) == 0
        assert case["filled"] == "0.060"
        assert case["cancelled"] == ("0.001" if case["plan"]["partial"] else "0.000")
        assert case["committed_records"] == 21
        assert len(case["performance"]["days"]) == 2
    assert cases[0]["performance"]["net_aud"] == "-0.19192110"
    rejected = report["refusals"]
    assert set(rejected) == {
        "suspension", "drawdown", "emergency", "unknown_order", "late_close", "missing_close",
    }
    assert "unknown_orders" in rejected["unknown_order"]["performance"]["reasons"]
    assert rejected["missing_close"]["performance"]["boundary_missing"]
    for case in rejected.values():
        assert case["performance"]["net_aud"] is None
        assert case["performance"]["return_pct"] is None
        assert not case["performance"]["days"]


def test_demo_refuses_extra_arguments() -> None:
    result = subprocess.run(
        [sys.executable, "-B", "-m", "scripts.midnight_integration", "other"],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode and not result.stdout and "takes no arguments" in result.stderr


@pytest.mark.parametrize(("channel", "field", "value"), [
    ("orders", "known", False), ("orders", "pending", "pending"),
    ("orders", "cancelled", "0.000"), ("orders", "filled", "0.061"),
    ("orders", "journal", "different"), ("orders", "entry", "other"),
    ("btc_provider", "fresh", False), ("eth_provider", "disagreement", True),
    ("eth_depth", "bids", []), ("aud", "usable", False),
])
def test_relinked_unknown_or_contradictory_report_blocks_risk_and_performance(
    channel: str, field: str, value: object,
) -> None:
    plan = Plan(partial=True)
    rows = [json.loads(b) for b in record(plan)]
    rows[4]["feeds"][CHANNELS.index(channel)]["value"][field] = value
    changed = [wire(rows[0])]
    for row in rows[1:]:
        changed.append(wire(dict(row, previous=digest(changed[-1]))))
    evidence = tuple(changed)
    db = make_engine("sqlite://")
    try:
        result = midnight.run(db, plan, evidence, mode="new")
        limits = result["state"]["limits"]
        assert limits["equity"] is None and limits["opening"] == "50.00"
        position = result["state"]["account"]["positions"][plan.asset]
        assert Decimal(position["quantity"]) == Decimal("0.060")
        measured = measure_midnight(db, plan, evidence, expected_receipt=result["receipt"])
        assert not measured["complete"] and measured["evidence_error_ticks"] == 1
        assert measured["return_pct"] is measured["last_equity_aud"] is None
        assert measured["credited_trades"] == 0
    finally:
        db.dispose()
