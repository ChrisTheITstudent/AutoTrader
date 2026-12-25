"""Shared conversion capacity and stressed partial fills on saved synthetic evidence."""

import json
from dataclasses import replace
from decimal import Decimal

import pytest
from provider_rig import BTC, ETH, Rig, T
from sqlalchemy import select

from app.db import make_engine
from app.market_data.aud_quote import AudQuote, save_quote
from app.market_data.depth_models import DepthSnapshot
from app.market_data.micro_models import BookQuote
from app.paper.history import LimitDecision
from app.paper.venue import Limit
from app.risk.engine import run
from app.risk.journal import entries
from app.risk.recording import Feeds, Recorder
from scripts import risk_evidence
from scripts.risk_demo import rules


def replay(tmp_path, monkeypatch, orders, btc_rules):
    monkeypatch.setattr(risk_evidence, "DATA_DIR", tmp_path / "data")
    rig = Rig()
    try:
        recording = Recorder(Feeds(rig.candles, rig.reference, rig.aud, rig.depth))
        for t in (T, T + 300, T + 600):
            rig.tick(t)
            recording.sample(t, orders_known=True)
        saved = risk_evidence.save(
            "costs", recording.export(), rig.segments(), source="synthetic", revision="a" * 40
        )
    finally:
        rig.close()
    raw, segments, report = risk_evidence.load_pair("costs", saved["manifest_sha256"])
    assert report == saved and report["comparison"]["status"] == "consistent"
    db = make_engine(f"sqlite:///{tmp_path / 'ledger.db'}")
    try:
        options = dict(rules={BTC: btc_rules, ETH: rules(ETH)}, fx_tick=Decimal(".00001"))
        result = run(db, segments, raw, orders, mode="new", **options)
        db.dispose()
        assert run(db, segments, raw, orders, mode="verify", **options) == result
        assert result["status"] == "complete" and result["state"]["pending"] is None
        with db.connect() as conn:
            query = select(entries.c.record).order_by(entries.c.sequence)
            return result["state"], [json.loads(record) for record in conn.scalars(query)]
    finally:
        db.dispose()


@pytest.mark.parametrize("cancel_ms,capacity,btc,eth", [
    (49, "12.01199999", False, True),
    (50, "12.01199999", True, False),
    (50, "12.01200000", True, True),
])
def test_same_quote_and_cancel_at_the_fill_boundary(
    tmp_path, monkeypatch, cancel_ms, capacity, btc, eth
):
    # One unchanged ask across three books. Each purchase needs 6 USDT plus 0.006 in fees.
    quote = AudQuote(T, T, "1.499", "1.500", "100", capacity)
    monkeypatch.setattr("provider_rig.save_quote", lambda db, _: save_quote(db, quote))
    orders = (
        LimitDecision("first", BTC, "buy", "0.06", T, Limit("100", "FOK", T + cancel_ms)),
        LimitDecision("next", ETH, "buy", "0.06", T + 300, Limit("100", "FOK")),
    )
    state, (opening, boundary, final) = replay(tmp_path, monkeypatch, orders, rules(BTC))
    assert opening["decision"]["reserved_aud"] == "9.01800900"
    first = boundary["outcome"]
    assert first["cancel_effective_ms"] == T + cancel_ms + 250
    if btc:
        assert first["status"] == "filled" and first["cancel_outcome"] == "too_late"
    else:
        assert first["status"] == "cancelled" and first["reasons"] == ["cancelled_in_flight"]
    if eth:
        assert boundary["decision"]["status"] == "reserved"
        assert final["outcome"]["status"] == "filled"
        assert final["outcome"]["prior_fx_consumption_usdt"] == ("6.00600000" if btc else "0")
    else:
        assert boundary["decision"] == {"status": "rejected", "reasons": ["insufficient_fx_depth"]}
        assert "outcome" not in final
    count = sum((btc, eth))
    used = "12.01200000" if count == 2 else "6.00600000"
    assert state["fx_used"] == [["kraken_spot", T, "buy", used]]
    account = state["account"]
    assert Decimal(account["cash_aud"]) == 50 - count * Decimal("9.018009")
    assert Decimal(account["fees_aud"]) == count * Decimal("0.018009")
    for symbol, filled in ((BTC, btc), (ETH, eth)):
        assert account["positions"][symbol]["quantity"] == ("0.06" if filled else "0")


@pytest.mark.parametrize("minimum", ["0.05051", "0.05052"])
def test_partial_exit_one_lot_either_side_of_five_usdt(tmp_path, monkeypatch, minimum):
    # At the stressed 98.99 bid, 0.05051 yields 4.9999849 USDT. One more lot clears five.
    def thin_book(symbol, last_id, bids, asks):
        return DepthSnapshot(symbol, last_id, bids, ((asks[0][0], "0.05052"), *asks[1:]))

    monkeypatch.setattr("provider_rig.DepthSnapshot", thin_book)
    monkeypatch.setattr(
        "provider_rig.BookQuote", lambda *args: replace(BookQuote(*args), ask_quantity="0.05052")
    )
    venue = replace(rules(BTC), min_qty=Decimal(minimum), step=Decimal("0.00001"))
    order = LimitDecision("partial", BTC, "buy", "0.05054", T, Limit("100", "IOC"))
    state, (opening, execution, _) = replay(tmp_path, monkeypatch, (order,), venue)
    decision = opening["decision"]
    if minimum == "0.05051":
        assert decision == {"status": "rejected", "reasons": ["venue_notional"]}
        assert state["account"] == opening["before"] and not state["fx_used"]
        assert "outcome" not in execution
        return
    assert decision["reserved_aud"] == "7.59616959"
    fill = execution["outcome"]
    for assessment in (decision["assessment"], fill["assessment"]):
        assert assessment["outcomes"] == 3 and assessment["worst_quantity"] == "0.05054"
        assert assessment["loss"] == "0.18657640"
    assert fill["status"] == "partial" and fill["filled_quantity"] == "0.05052"
    assert fill["cancelled_quantity"] == "0.00002"
    assert state["account"]["cash_aud"] == "42.40683642"
    assert Decimal(state["account"]["fees_aud"]) == Decimal("0.01516358")
