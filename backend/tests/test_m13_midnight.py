"""M13 continued-account evidence at Brisbane midnight. Synthetic, no credit."""

import json
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest
from paper_sql_probe import _interrupt_write
from saved_risk_probe import read_ledger

from app.backtest.design import (
    BASE,
    BTC,
    DAY,
    ETH,
    FX_TICK,
    START,
    STRESS,
    Probe,
    Window,
    instruments,
)
from app.backtest.replay import prepare
from app.backtest.returns import measure
from app.backtest.tape import Tick
from app.db import make_engine
from app.risk.engine import run
from app.risk.journal import JournalStopped
from app.risk.publications import PublishedEvidence, scenario_pin

MIDNIGHT = START + DAY
CASES = ("normal", "partial", "unknown", "depth", "loss", "stop", "pending_buy", "pending_sell")


def _scenario(case: str) -> Window:
    ticks = tuple(Tick(
        MIDNIGHT + ms,
        btc="86.00" if case == "loss" and ms == -1000 else "100.00",
        ask_qty="0.060" if case == "partial" and ms in (-2000, -1500) else "1",
        orders_known=not (case == "unknown" and ms == 3000),
        depth=not (case == "depth" and ms == 0),
    ) for ms in range(-4000, 6500, 500))
    buy = Probe(MIDNIGHT - 2500)
    if case == "partial":
        buy = replace(buy, quantity="0.061", policy="IOC")
    if case == "pending_buy":
        buy = replace(buy, at_ms=MIDNIGHT - 500)
    sale = Probe(MIDNIGHT + (-500 if case == "pending_sell" else 2500), BTC, "sell")
    requests = [buy, Probe(MIDNIGHT + 2000, ETH), sale, Probe(MIDNIGHT + 4500, ETH)]
    return Window(case, ticks, tuple(sorted(requests, key=lambda p: p.at_ms)),
                  MIDNIGHT if case == "stop" else None)


@pytest.mark.parametrize("case", CASES)
@pytest.mark.parametrize("costs", (BASE, STRESS), ids=["baseline", "stress"])
def test_preserve_midnight_evidence_across_restarts(tmp_path: Path, case, costs) -> None:
    data = prepare(_scenario(case))
    assert len(data.orders) == 4
    segments = list(data.segments)
    options = dict(rules=instruments(), costs=costs, fx_tick=FX_TICK, stop_ms=data.window.stop_ms)
    pin = scenario_pin(data.publications, segments, data.orders, **options)
    evidence = PublishedEvidence(data.publications, pin)

    def replay(db, mode):
        return run(db, segments, evidence, data.orders, mode=mode, **options)

    reference = make_engine(f"sqlite:///{tmp_path / 'reference.db'}")
    attempt = make_engine(f"sqlite:///{tmp_path / 'retry.db'}")
    try:
        expected = replay(reference, "new")
        assert expected["status"] == ("stopped" if case == "stop" else "complete")
        tip, rows = read_ledger(reference)
        manifest = json.loads(tip.manifest)
        assert manifest["start_aud"] == "50.00" and manifest["source"] == "synthetic"
        assert manifest["scenario_sha256"] == pin
        assert manifest["day"] == "Australia/Brisbane UTC+10"
        # Lose the last pre-midnight reply. Roll back the boundary transaction,
        # then commit it but lose its reply. Each interrupt closes the pool.
        for sequence, committed in ((8, True), (9, False), (9, True)):
            mode = "new" if sequence == 8 else "resume"
            _interrupt_write(attempt, lambda mode=mode: replay(attempt, mode), sequence,
                             after_commit=committed)
            checkpoint, prefix = read_ledger(attempt)
            assert checkpoint.manifest == tip.manifest
            assert prefix == rows[:sequence if committed else sequence - 1]
        if case == "stop":
            with pytest.raises(JournalStopped):
                replay(attempt, "resume")
        else:
            assert replay(attempt, "resume") == expected
        assert replay(attempt, "verify") == expected
        assert read_ledger(attempt) == (tip, rows)
    finally:
        reference.dispose()
        attempt.dispose()

    history = [(json.loads(row.record), json.loads(row.state)) for row in rows]
    before, during = history[7], history[8]
    assert before[0]["observation"]["qualified_until_ms"] == MIDNIGHT - 500
    assert during[0]["at_ms"] == MIDNIGHT and during[0]["boundary_equity"] is None
    for _, state in history[8:]:
        assert state["limits"]["boundary_missing"]
        assert state["limits"]["opening"] == state["limits"]["peak"] == "50.00"
        assert state["limits"]["suspended"] == (case == "loss")
    performance = measure(history, start_ms=data.window.ticks[0].at_ms,
                          end_ms=data.window.ticks[-1].at_ms, status=expected["status"])
    assert "unverified_midnight" in performance["reasons"]
    assert not performance["complete"] and performance["days"] == []
    assert performance["net_aud"] is performance["return_pct"] is None
    assert bool(performance["missing_marks"]) == (case in ("depth", "unknown"))
    last = history[-1][1]
    assert last["pending"] is None
    fills = [event["outcome"] for event, _ in history
             if event.get("outcome", {}).get("status") in ("partial", "filled")]
    assert len({f["order_id"] for f in fills}) == len(fills)
    account = last["account"]
    assert Decimal(account["positions"][ETH]["quantity"]) == 0
    assert Decimal(account["cash_aud"]) == Decimal("50") + sum(
        Decimal(f["candidate_cash_delta_aud"]) for f in fills
    )
    held = case in ("stop", "unknown")
    assert Decimal(account["positions"][BTC]["quantity"]) == (Decimal("0.060") if held else 0)
    balance = Decimal(account["cash_aud"])
    basis = sum(Decimal(p["basis_aud"]) for p in account["positions"].values())
    assert balance + basis == Decimal("50") + Decimal(account["realized_aud"])
    assert Decimal(account["fees_aud"]) == sum(
        Decimal(f["exchange_fee_usdt"]) * Decimal(f["fx_aud"]) + Decimal(f["fx_fee_aud"])
        for f in fills
    )
    if held:
        assert balance == Decimal("40.98199100" if costs == BASE else "40.97297975")
    elif case == "pending_buy":
        assert balance == 50
    else:
        assert balance == Decimal("49.95711438" if costs == BASE else "49.93912127")
    if case == "stop":
        assert last["limits"]["stop_reason"] == "emergency"
        assert len(history) == 9 and len(fills) == 1
        return
    purchases = [event["decision"] for event, _ in history
                 if event.get("request", {}).get("symbol") == ETH]
    assert len(purchases) == 2
    for decision in purchases:
        assert decision["status"] == "rejected"
        assert "unknown_risk_state" in decision["reasons"]
        assert ("daily_suspension" in decision["reasons"]) == (case == "loss")
    if case == "pending_buy":
        assert during[0]["outcome"]["status"] == "rejected"
        assert "unknown_risk_state" in during[0]["outcome"]["reasons"]
        assert not fills
    elif case == "unknown":
        assert history[14][0]["outcome"]["status"] == "unresolved"
        assert history[15][0]["outcome"]["reasons"] == ["prior_uncertainty"]
        assert len(fills) == 1
    else:
        assert len(fills) == 2
        assert fills[0]["status"] == ("partial" if case == "partial" else "filled")
        assert all(Decimal(f["filled_quantity"]) == Decimal("0.060") for f in fills)
        if case == "partial":
            assert fills[0]["cancelled_quantity"] == "0.001"
        if case == "pending_sell":
            assert before[1]["pending"]["order"]["side"] == "sell"
            assert fills[1]["available_ms"] >= MIDNIGHT
