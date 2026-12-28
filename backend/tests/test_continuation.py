"""Protect the single handover, sealed outcomes and distinction between the two intervals."""

import json
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from threading import Event

import pytest
from sqlalchemy import update

from app.backtest.continuation import measure
from app.backtest.design import BTC, ETH
from app.db import make_engine
from app.midnight.continuation import TIMES, Case
from app.midnight.late_orders import confirmation
from app.midnight.orders import Plan, record
from app.midnight.tape import digest
from app.risk import continuation, journal, late_orders, midnight_orders
from scripts.continuation import example

PIN = "ec2c68e7c5100614e4d2e27eb50f7785192ae587b7cb6bc6d13885626e2b364a"


def _bundle():
    raw = (Path(__file__).resolve().parents[2] / "frontend/src/continuation.json").read_bytes()
    raw = raw.replace(b"\r\n", b"\n")
    assert digest(raw) == PIN
    return json.loads(raw)


def test_every_account_keeps_the_gap_and_no_authority():
    data = _bundle()
    assert data["source"] == "synthetic" and data["initial_aud"] == "50.00" and not data["credit"]
    rows = data["cases"]
    assert len(rows) == len({r["receipt"] for r in rows}) == 32
    assert len({r["parent"] for r in rows}) == 4 and len({r["late"] for r in rows}) == 8
    assert sum(len(r["points"]) for r in rows) == 112
    for r in rows:
        assert r["gap"] is True and r["path"] in Case.paths(r["outcome"])
        assert (r["net"] is None) == (r["path"] != "ordinary")
        assert tuple(p["at"] for p in r["points"]) == TIMES[:len(r["points"])]
        assert all(a["seq"] == i+1 for i, a in enumerate(r["points"]))
        if r["outcome"] == "cancelled":
            assert (r["cash"], r["quantity"], r["fees"]) == ("50.00", "0", "0")
        else:
            assert Decimal(r["cash"]) + Decimal(r["fees"]) == 41
            assert r["quantity"] == "0.060"


@pytest.mark.parametrize("asset,stress,outcome,path", [
    (BTC, False, "filled", "ordinary"), (ETH, True, "cancelled", "ordinary"),
    (BTC, True, "filled", "suspension"), (ETH, False, "filled", "drawdown"),
    (ETH, True, "filled", "gap"), (BTC, False, "cancelled", "emergency"),
])
def test_rebuild_representative_cases(asset, stress, outcome, path):
    case = example(Plan("unknown", asset, stress), outcome, path)
    assert case in _bundle()["cases"]
    last = case["points"][-1]
    if path == "ordinary":
        assert case["net"] == ("0.26928063" if outcome == "filled" else "0.00000000")
    elif path in ("gap", "emergency"):
        assert last["equity"] is None and last["status"] == path
    elif path == "suspension":
        assert last["status"] == "suspended" and Decimal(last["equity"]) <= 49
    else:
        assert last["status"] == "drawdown" and Decimal(last["equity"]) > 49
        assert Decimal(last["equity"]) <= Decimal(last["peak"]) * Decimal("0.90")


@pytest.fixture
def handover(tmp_path):
    db, source, late = [make_engine(f"sqlite:///{tmp_path}/{name}.db")
                        for name in ("continuation", "source", "late")]
    try:
        plan = Plan("unknown")
        tape = record(plan)
        parent = midnight_orders.run(source, plan, tape, mode="new")["receipt"]
        proof = confirmation(plan, parent, "filled")
        linked = late_orders.run(late, source, plan, tape, proof, mode="new",
                                 expected_receipt=parent)["receipt"]
        yield (db, source, late), Case(plan, parent, linked, "filled")
    finally:
        for engine in (db, source, late):
            engine.dispose()


def test_forbid_swapped_receipts_order_costs_and_destination(handover, tmp_path):
    engines, case = handover
    for change in (dict(linked="0"*64), dict(parent="a"*64), dict(outcome="cancelled"),
                   dict(plan=Plan("unknown", ETH)), dict(plan=Plan("unknown", stress=True))):
        with pytest.raises(ValueError):
            continuation.run(*engines, replace(case, **change), mode="new")
    for change in (dict(plan=Plan("sale")), dict(path="live"), dict(outcome="partial"),
                   dict(outcome="cancelled", path="suspension")):
        with pytest.raises(ValueError):
            replace(case, **change)
    assert not (tmp_path / "continuation.claim").exists()
    assert not (tmp_path / "continuation.db").exists()


def test_independent_checkpoint_and_altered_child_do_not_supply_a_result(handover):
    engines, case = handover
    result = continuation.run(*engines, case, mode="new")
    with pytest.raises(ValueError, match="receipt"):
        measure(*engines, case, expected_receipt=case.linked)
    with engines[0].begin() as conn:
        conn.execute(update(journal.entries).where(journal.entries.c.sequence == 2)
                     .values(record="{}"))
    with pytest.raises(ValueError):
        measure(*engines, case, expected_receipt=result["receipt"])


def test_failure_before_checkpoint_leaves_no_automatic_fallback(handover, tmp_path, monkeypatch):
    engines, case = handover
    real = journal.run

    def interrupted(target, *args, **kwargs):
        if target is engines[0]:
            raise InterruptedError
        return real(target, *args, **kwargs)

    with monkeypatch.context() as m:
        m.setattr(journal, "run", interrupted)
        with pytest.raises(InterruptedError):
            continuation.run(*engines, case, mode="new")
    assert (tmp_path / "continuation.claim").is_file()
    assert not (tmp_path / "continuation.db").exists()
    with pytest.raises(ValueError):
        continuation.run(*engines, case, mode="new")
    with pytest.raises(ValueError):
        continuation.run(*engines, case, mode="resume", expected_sequence=0)


def test_claim_binds_the_variant_and_cannot_be_recreated_on_replay(handover, tmp_path):
    engines, case = handover
    pause = Event()
    pause.set()
    result = continuation.run(*engines, case, mode="new", shutdown=pause)
    initial = result["state"]
    assert result["sequence"] == 0 and initial["limits"]["equity"] is None
    assert initial["account"]["cash_aud"] == "40.98199100"
    assert result["prior_gap"] and not result["orders_allowed"] and result["credit"] == 0
    with pytest.raises(ValueError):
        continuation.run(*engines, replace(case, path="gap"), mode="resume", expected_sequence=0)
    marker = tmp_path / "continuation.claim"
    marker.write_bytes(marker.read_bytes()[:-1])
    with pytest.raises(ValueError):
        continuation.run(*engines, case, mode="resume", expected_sequence=0)
    marker.unlink()
    with pytest.raises(ValueError):
        continuation.run(*engines, case, mode="new")
    assert not marker.exists()
