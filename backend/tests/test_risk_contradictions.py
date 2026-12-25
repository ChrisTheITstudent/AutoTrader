"""An exact match for individual archive rows cannot override a provider veto."""

import asyncio
import json
from dataclasses import asdict
from decimal import Decimal
from uuid import UUID

import pytest
from provider_rig import BTC, SYMBOLS, Rig, T
from sqlalchemy import inspect, select

from app.db import make_engine
from app.market_data.aud_quote import AudQuote
from app.market_data.aud_reference import FX_SOURCE
from app.market_data.aud_venues import IR, VenueTrade, save_trade
from app.market_data.reference_models import TERTIARY, PriceObservation
from app.market_data.reference_storage import save_reference
from app.paper.history import LimitDecision, encode
from app.paper.venue import Limit
from app.risk.engine import run
from app.risk.journal import entries
from app.risk.reconcile import EvidenceMismatch
from app.risk.recording import Feeds, Recorder, digest
from scripts.review_risk_recording import compare
from scripts.risk_demo import rules

BUY = LimitDecision("open", BTC, "buy", "0.06", T, Limit("100", "FOK"))
OPTIONS = dict(rules={s: rules(s) for s in SYMBOLS}, fx_tick=Decimal(".00001"))


@pytest.fixture
def scenario():
    rig = Rig()
    try:
        yield rig, Recorder(Feeds(rig.candles, rig.reference, rig.aud, rig.depth))
    finally:
        rig.close()


def assert_rejected_before_write(tape, segments, reason):
    raw = encode(dict(tape=tape, sha256=digest(tape))).encode("ascii")
    report = compare(raw, segments)
    assert report["status"] == "differences" and report["unmatched_frames"] == 1
    assert report["mismatches"] == {reason: 1}
    db = make_engine("sqlite://")
    try:
        with pytest.raises(EvidenceMismatch) as error:
            run(db, segments, raw, (BUY,), mode="new", **OPTIONS)
        assert error.value.reason == reason
        assert not inspect(db).get_table_names()
    finally:
        db.dispose()


@pytest.mark.parametrize("source", [FX_SOURCE, IR])
@pytest.mark.parametrize("over", [False, True], ids=["exactly-one-percent", "just-over"])
def test_selected_trade_must_agree_with_selected_quote(scenario, monkeypatch, source, over):
    rig, recorder = scenario
    rig.tick(T)
    recorder.sample(T, orders_known=True)
    t = T + 300
    if source == FX_SOURCE:
        # Kraken alone measures 1% against its 1.4995 trade, even for a lower midpoint.
        bid = "1.48399" if over else "1.48400"
        quote = AudQuote(t, t, bid, "1.48501", "100", "100")
        monkeypatch.setattr("provider_rig.AudQuote", lambda *args: quote)
    rig.tick(t)
    trade = rig.aud.rate
    if source == IR:
        # With another venue present, 1% uses the lower value (Kraken midpoint 1.4995).
        price = "1.51449501" if over else "1.514495"
        trade = VenueTrade(IR, "USDTAUD", str(UUID(int=t)), t, t, price, "10")
        save_trade(rig.db, trade)
        worker = next(w for w in rig.aud.venues if w.source == IR)
        worker.trade, worker.state = trade, "observing"
        rig.aud.state = "reconnecting"
    recorder.sample(t, orders_known=True)
    raw, segments = recorder.export(), rig.segments()
    report = compare(raw, segments)
    assert report["status"] == "consistent"
    db = make_engine("sqlite://")
    try:
        result = run(db, segments, raw, (BUY,), mode="new", **OPTIONS)
        with db.connect() as conn:
            row = json.loads(conn.scalar(select(entries.c.record).where(entries.c.sequence == 2)))
    finally:
        db.dispose()
    if not over:
        assert row["observation"]["trade_source"] == source
        assert row["outcome"]["status"] == "filled"
        return

    assert report["recorded_conditions"]["aud_disagreement"] == 1
    assert "aud_disagreement" in row["outcome"]["reasons"]
    assert result["state"]["account"] == row["before"]
    # Claim the vetoed pair was selected. Both rows and receipts really exist.
    tape = json.loads(raw)["tape"]
    frame = tape["frames"][1]
    frame["aud"].update(
        basis="last_trade", conflict=None, trade_source=source, trade=asdict(trade),
        quote_source=FX_SOURCE, quote=asdict(rig.aud.quotes.quote), quote_usable=True,
        trade_aligned=True,
    )
    for item in frame["symbols"].values():
        price = item["price"]
        price["indicative_aud"] = format(Decimal(price["price"]) * Decimal(trade.aud_per_usdt), "f")
    assert_rejected_before_write(tape, segments, "aud_selection_conflict")


@pytest.mark.parametrize("fallback", [False, True], ids=["primary", "fallback"])
def test_selected_reference_cannot_claim_a_disagreement_reason(scenario, fallback):
    rig, recorder = scenario
    if fallback:
        okx = rig.reference.tertiary_workers[BTC]
        okx.state = "observing"
        okx.observation = PriceObservation(
            TERTIARY, BTC, "BTC-USDT", "BTC", "USDT", "aggregate_trade", 1, T, T, "100"
        )
        save_reference(rig.db, okx.observation)
    rig.tick(T)
    if fallback:
        rig.micro.state = "reconnecting"
        asyncio.run(rig.reference.step(T))
    recorder.sample(T, orders_known=True)
    raw, segments = recorder.export(), rig.segments()
    assert compare(raw, segments)["status"] == "consistent"
    tape = json.loads(raw)["tape"]
    selected = tape["frames"][0]["symbols"][BTC]
    assert selected["state"] == ("fallback" if fallback else "primary")
    selected["reason"] = "cross_venue_deviation_limit"
    assert_rejected_before_write(tape, segments, "reference_reason_mismatch")


@pytest.mark.parametrize("usable", [False, True])
def test_midpoint_requires_usable_quote_and_unavailable_cannot_have_one(scenario, usable):
    rig, recorder = scenario
    rig.tick(T)
    rig.aud.state = "reconnecting"
    if not usable:
        rig.aud.quotes.state = "reconnecting"
    recorder.sample(T, orders_known=True)
    raw, segments = recorder.export(), rig.segments()
    assert compare(raw, segments)["status"] == "consistent"
    tape = json.loads(raw)["tape"]
    aud = tape["frames"][0]["aud"]
    assert aud["quote_usable"] is usable
    aud["basis"] = "unavailable" if usable else "quote_midpoint"
    assert_rejected_before_write(tape, segments, "aud_basis_mismatch")
