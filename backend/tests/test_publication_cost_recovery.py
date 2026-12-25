"""Recover a synthetic IOC cancellation and its shared conversion budget exactly once."""

import json
from decimal import Decimal

import pytest
from paper_sql_probe import _interrupt_write
from provider_rig import BTC, ETH, T
from publication_probe import partial_case
from saved_risk_probe import read_ledger

from app.db import make_engine
from app.market_data.aud_reference import FX_SOURCE
from app.risk.engine import run
from app.risk.publications import PublishedEvidence, scenario_pin


@pytest.mark.parametrize("cancel,capacity,btc,eth", [
    (49, "12.01199999", False, True),
    (50, "12.01199999", True, False),
    (50, "12.01200000", True, True),
    (51, "12.01200000", True, True),
])
def test_cancel_or_partial_buy_survives_rollback_and_lost_reply(
    tmp_path, cancel, capacity, btc, eth,
):
    raw, segments, orders, options = partial_case(cancel, capacity)
    evidence = PublishedEvidence(raw, scenario_pin(raw, segments, orders, **options))
    db = make_engine(f"sqlite:///{tmp_path / 'recovery.db'}")

    def replay(mode):
        return run(db, segments, evidence, orders, mode=mode, **options)

    try:
        _interrupt_write(db, lambda: replay("new"), 2, after_commit=False)
        pending, prefix = read_ledger(db)
        assert len(prefix) == 1 and json.loads(pending.state)["pending"]["debit"] == "9.16830915"
        _interrupt_write(db, lambda: replay("resume"), 2, after_commit=True)
        _, committed = read_ledger(db)
        assert len(committed) == 2 and committed[:1] == prefix
        result = replay("resume")
        final = read_ledger(db)
        assert replay("verify") == replay("resume") == result
        assert read_ledger(db) == final
    finally:
        db.dispose()

    assert result["status"] == "complete" and result["sequence"] == 3
    assert final[1][:2] == committed
    boundary, last = (json.loads(row.record) for row in final[1][1:])
    fill = boundary["outcome"]
    assert fill["cancel_effective_ms"] == T + cancel + 250
    if btc:
        assert fill["status"] == "partial" and fill["cancel_outcome"] == "too_late"
        assert fill["filled_quantity"] == "0.06" and fill["cancelled_quantity"] == "0.001"
    else:
        assert fill["status"] == "cancelled" and fill["reasons"] == ["cancelled_in_flight"]
    if eth:
        assert last["outcome"]["status"] == "filled"
        assert last["outcome"]["prior_fx_consumption_usdt"] == ("6.00600000" if btc else "0")
    else:
        assert boundary["decision"]["reasons"] == ["insufficient_fx_depth"]
        assert "outcome" not in last
    state = result["state"]
    count = btc + eth
    assert state["pending"] is None
    used = "6.00600000" if count == 1 else "12.01200000"
    assert state["fx_used"] == [[FX_SOURCE, T, "buy", used]]
    account = state["account"]
    assert Decimal(account["cash_aud"]) == 50 - count * Decimal("9.018009")
    assert Decimal(account["fees_aud"]) == count * Decimal("0.018009")
    for symbol, filled in ((BTC, btc), (ETH, eth)):
        position = account["positions"][symbol]
        assert position["quantity"] == ("0.06" if filled else "0")
        assert position["basis_aud"] == ("9.01800900" if filled else "0")
