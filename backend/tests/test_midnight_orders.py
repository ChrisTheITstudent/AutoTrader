"""Verify the exact read-only presentation and refusal of untrusted synthetic evidence."""

import json
import subprocess
import sys
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path

import pytest

from app.backtest.midnight_orders import measure_orders
from app.db import make_engine
from app.midnight.orders import FIRST, PATHS, Plan, record
from app.midnight.tape import digest, wire
from app.risk.midnight_orders import run
from scripts.midnight_orders import snapshot

SOURCE = Path(__file__).resolve().parents[2] / "frontend" / "src"


def test_exact_offline_order_dashboard():
    raw = snapshot()
    assert raw == (SOURCE / "orders.json").read_bytes().replace(b"\r\n", b"\n")
    assert f"const pin = '{digest(raw)}'" in (SOURCE / "orders.ts").read_text("utf-8")
    data = json.loads(raw)
    assert (data["initial"], data["credit"], data["source"]) == ("50.00", 0, "synthetic")
    cases = data["cases"]
    assert len(cases) == len({c["id"] for c in cases}) == len({c["receipt"] for c in cases}) == 32
    assert {c["path"] for c in cases} == set(PATHS)
    assert sum(len(c["points"]) for c in cases) == 384
    for item in cases:
        points = item["points"]
        previous, close, first = points[7:10]
        assert close["at"] == first["at"] == FIRST
        assert previous["kind"] == "reserved" and close["kind"] == "close"
        assert dict(previous, kind="close", seq=9, at=FIRST) == close
        for p in points:
            assert Decimal(p["available"]) + Decimal(p["reserved"]) == Decimal(p["cash"])
            assert Decimal(p["requested"]) == sum(
                Decimal(p[key]) for key in ("remaining", "filled", "cancelled")
            )
        if item["complete"]:
            assert len(points) == 14 and len(item["windows"]) == 2
            assert first["kind"] == ("pending" if item["stress"] else {
                "partial": "partial", "cancel": "cancelled",
            }.get(item["path"], "filled"))
            assert Decimal(points[-1]["remaining"]) == 0
            assert Decimal(points[-1]["equity"]) == 50 + Decimal(item["net"])
        else:
            assert len(points) == 10 and item["net"] is None and not item["windows"]
            assert first["kind"] == "unresolved"
            assert (first["equity"] is None) == (item["path"] == "unknown")
            assert first["remaining"] == close["remaining"]
            assert first["reserved"] == close["reserved"]


@pytest.mark.parametrize("field,value", [
    ("order_id", "other"), ("remaining", "0.060"), ("received_ms", FIRST + 1),
    ("at_ms", FIRST - 1), ("filled", "0.061"), ("cancelled", "0.000"),
    ("status", "cancelled"),
])
def test_relinked_reply_cannot_settle_a_different_quantity_or_time(field, value):
    plan = Plan("partial")
    items = [json.loads(r) for r in record(plan)]
    items[10]["reply"][field] = value
    changed = [wire(items[0])]
    for row in items[1:]:
        changed.append(wire(dict(row, previous=digest(changed[-1]))))
    db = make_engine("sqlite://")
    try:
        tape = tuple(changed)
        result = run(db, plan, tape, mode="new")
        pending = result["state"]["pending"]
        assert result["status"] == "unresolved" and pending["invalidated"]
        assert pending["order"] == asdict(plan.requests()[0])
        assert Decimal(result["state"]["account"]["cash_aud"]) == 50
        assert result["state"]["limits"]["equity"] is None
        report = measure_orders(db, plan, tape, expected_receipt=result["receipt"])
        assert report["net_aud"] is None and report["windows"] == []
    finally:
        db.dispose()


@pytest.mark.parametrize("insert", [8, 9, 10, 14])
def test_redelivery_does_not_double_charge_or_earn_a_return(insert):
    plan = Plan("sale")
    original = record(plan)
    changed = (*original[:insert+1], original[insert], *original[insert+1:])
    db = make_engine("sqlite://")
    try:
        result = run(db, plan, changed, mode="new")
        report = measure_orders(db, plan, changed, expected_receipt=result["receipt"])
        assert not report["complete"] and not report["windows"]
        cash = result["state"]["account"]["cash_aud"]
        assert cash == ("40.98199100" if insert < 10 else "49.96609040")
    finally:
        db.dispose()


def test_only_closed_offline_inputs_are_accepted():
    for bad in (dict(path="live"), dict(asset="BTC"), dict(stress=1), dict(path=True)):
        with pytest.raises(ValueError):
            Plan(**bad)
    result = subprocess.run(
        [sys.executable, "-B", "-m", "scripts.midnight_orders", "extra"],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode and not result.stdout and "takes no arguments" in result.stderr
