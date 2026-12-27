"""Pending synthetic exits across SQLite restarts, separate from any model scores."""

import json
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest
from paper_sql_probe import _interrupt_write
from saved_risk_probe import read_ledger

from app.backtest.design import BTC, FX_TICK, STRESS, instruments
from app.backtest.replay import prepare
from app.backtest.returns import measure
from app.db import make_engine
from app.exits.paths import window
from app.risk.engine import run
from app.risk.publications import PublishedEvidence, scenario_pin


@pytest.mark.parametrize("outage", [False, True], ids=["confirmed", "unknown-orders"])
def test_pending_sale_reconciles_once_after_restart(tmp_path: Path, outage: bool) -> None:
    # Reuse only the opening five seconds of the M12.1 Rise and fade diagnostic.
    # At 4 s the sale is in flight. The first eligible stressed book is at 4.5 s.
    path = window(8)
    ticks = list(path.ticks[:11])
    ticks[8] = replace(ticks[8], orders_known=not outage)
    data = prepare(replace(path, ticks=tuple(ticks), probes=path.probes[:2]))
    segments = list(data.segments)
    options = dict(rules=instruments(), fx_tick=FX_TICK, costs=STRESS)
    pin = scenario_pin(data.publications, segments, data.orders, **options)
    evidence = PublishedEvidence(data.publications, pin)

    def replay(db, mode):
        return run(db, segments, evidence, data.orders, mode=mode, **options)

    clean = make_engine(f"sqlite:///{tmp_path / 'uninterrupted.db'}")
    db = make_engine(f"sqlite:///{tmp_path / 'interrupted.db'}")
    try:
        expected = replay(clean, "new")
        reference = read_ledger(clean)
        # Lose the reservation and in-flight replies. Roll back the resolution,
        # then lose its committed reply. Each helper disposes the connection pool.
        for seq, committed in ((8, True), (9, True), (10, False), (10, True)):
            mode = "new" if seq == 8 else "resume"
            _interrupt_write(db, lambda mode=mode: replay(db, mode), seq, after_commit=committed)
            tip, rows = read_ledger(db)
            assert tip.manifest == reference[0].manifest
            assert rows == reference[1][:seq if committed else seq - 1]

        assert replay(db, "resume") == replay(db, "verify") == expected
        recovered = read_ledger(db)
        assert recovered == reference
    finally:
        db.dispose()
        clean.dispose()

    history = [(json.loads(row.record), json.loads(row.state)) for row in recovered[1]]
    assert [event["at_ms"] for event, _ in history] == [t.at_ms for t in ticks]
    (request, held), (review, waiting), (resolution, resolved), (_, final) = history[7:]
    assert request["decision"]["status"] == "reserved"
    assert held["pending"]["order"]["side"] == "sell"
    sale = held["pending"]["order"]["order_id"]
    assert waiting["pending"]["order"] == held["pending"]["order"]
    assert waiting["pending"]["invalidated"] is outage
    assert resolved["pending"] is final["pending"] is None
    account = held["account"]
    assert account["positions"][BTC] == {"basis_aud": "9.02882566", "quantity": "0.060"}
    assert account["cash_aud"] == "40.97117434"
    assert account["fees_aud"] == "0.02702566000"
    assert Decimal(account["realized_aud"]) == 0
    assert waiting["account"] == account
    assert resolved["account"] == final["account"]
    outcome = resolution["outcome"]
    assert review["outcome"]["order_id"] == outcome["order_id"] == sale
    fills = [event["outcome"]["order_id"] for event, _ in history
             if event.get("outcome", {}).get("status") == "filled"]
    assert fills == [data.orders[0].order_id] + ([] if outage else [sale])
    assert expected["status"] == "complete"
    performance = measure(
        history, start_ms=ticks[0].at_ms, end_ms=ticks[-1].at_ms, status=expected["status"]
    )
    if outage:
        assert review["outcome"]["status"] == "unresolved"
        assert review["outcome"]["reasons"] == ["unknown_orders"]
        assert waiting["limits"]["equity"] is None
        assert outcome["status"] == "cancelled" and outcome["reasons"] == ["prior_uncertainty"]
        assert final["account"] == account
        assert final["limits"]["equity"] == "50.05388736"
        # A later mark cannot fill the earlier gap or turn a held lot into a sale.
        assert performance["missing_marks"] == [
            {"at_ms": ticks[8].at_ms, "phase": "before", "reason": "unknown_equity"}
        ]
        assert not performance["complete"] and performance["net_aud"] is None
    else:
        assert review["outcome"]["status"] == "pending"
        assert waiting["limits"]["equity"] == "49.98125435"
        assert outcome["status"] == "filled" and outcome["filled_quantity"] == "0.060"
        assert Decimal(final["account"]["positions"][BTC]["quantity"]) == 0
        assert final["account"]["cash_aud"] == "49.98035765"
        assert final["account"]["fees_aud"] == "0.05411414770"
        assert final["account"]["realized_aud"] == "-0.01964235"
        assert performance["complete"] and performance["net_aud"] == "-0.01964235"
