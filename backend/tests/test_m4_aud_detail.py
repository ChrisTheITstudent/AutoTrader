"""Synthetic selected trades and immutable local USDTAUD archives. No provider connections."""

import asyncio
import json
from dataclasses import replace
from uuid import UUID

import pytest
from provider_rig import SYMBOLS, Rig, T

from app.market_data.archive import capture
from app.market_data.aud_reference import FX_PAIR, FX_SOURCE, AudRate
from app.market_data.aud_venues import IR, MAX_RECEIPT_AGE_MS, VenueTrade, save_trade
from app.risk.reconcile import trade_index
from app.risk.recording import Feeds, Recorder, read_tape
from scripts.m4_aud_detail import trade_details
from scripts.review_risk_recording import compare


@pytest.fixture
def market():
    rig = Rig()
    try:
        yield rig, Recorder(Feeds(rig.candles, rig.reference, rig.aud, rig.depth))
    finally:
        rig.close()


def test_kraken_reconfirmation_does_not_mask_price_text_or_restore_receipts(market):
    rig, recorder = market
    recorder.sample(T - 1, orders_known=True)
    rig.tick(T)
    recorder.sample(T, orders_known=True)
    # One identity, four decisions. SQL retains only the first receipt and spelling.
    for offset, value in ((1, "1.4995"), (2, "1.499500"), (3, "1.499500")):
        asyncio.run(rig.aud.accept(AudRate(1, T, T + offset, value), "rest"))
        recorder.sample(T + offset, orders_known=True)
    raw = recorder.export()
    segments = [capture(rig.db, symbol, T - 1, T + 4) for symbol in SYMBOLS]
    before = compare(raw, segments)
    assert before["mismatches"] == {"aud_trade_mismatch": 2, "aud_receipt_mismatch": 1}
    trades = trade_index(segments)
    row = trades[FX_SOURCE, FX_PAIR, 1]
    assert row["received_ms"] == T and row["aud_per_usdt"] == "1.4995"
    result = trade_details(read_tape(raw).frames, trades)
    assert result == {
        "exact": 1, "receipt_only": 1, "trade_mismatch": 2, "unselected": 1,
        "distinct_trades": 1, "distinct_mismatched_trades": 1, "absent_key": 0,
        "trade_time_changed": 0, "rate_value_changed": 0, "rate_text_only": 2,
        "quantity_changed": 0, "trade_and_receipt": 2, "rate_text_and_receipt": 2,
        "recorded_receipt_later": 3, "recorded_receipt_earlier": 0,
        "archived_receipt_expired": 0,
        "by_source": {FX_SOURCE: {
            "exact": 1, "receipt_only": 1, "trade_mismatch": 2, "distinct_trades": 1,
        }},
    }
    assert compare(raw, segments) == before and recorder.export() == raw


def test_same_receipt_with_only_decimal_spelling_different_is_still_a_mismatch(market):
    rig, recorder = market
    rig.tick(T)
    asyncio.run(rig.aud.accept(AudRate(1, T, T, "1.499500"), "rest"))
    recorder.sample(T, orders_known=True)
    raw = recorder.export()
    assert compare(raw, rig.segments())["mismatches"] == {"aud_trade_mismatch": 1}
    counts = trade_details(read_tape(raw).frames, trade_index(rig.segments()))
    assert counts["rate_text_only"] == counts["trade_mismatch"] == 1
    assert counts["rate_text_and_receipt"] == counts["trade_and_receipt"] == 0


def test_receipt_age_uses_inclusive_provider_boundary(market):
    rig, recorder = market
    rig.tick(T)
    asyncio.run(rig.aud.accept(AudRate(1, T, T + 1, "1.4995"), "rest"))
    for offset in (0, 1):
        recorder.sample(T + MAX_RECEIPT_AGE_MS + offset, orders_known=True)
    frames = read_tape(recorder.export()).frames
    trades = trade_index(rig.segments())
    assert trade_details(frames[:1], trades)["archived_receipt_expired"] == 0
    counts = trade_details(frames, trades)
    assert counts["receipt_only"] == 2 and counts["archived_receipt_expired"] == 1


def test_non_kraken_quantity_rate_stamp_and_receipt_can_overlap(market):
    rig, recorder = market
    rig.tick(T)
    original = VenueTrade(IR, FX_PAIR, str(UUID(int=T)), T, T + 1, "1.4995", "10")
    save_trade(rig.db, original)
    rig.aud.state = "reconnecting"
    worker = next(w for w in rig.aud.venues if w.source == IR)
    worker.state = "observing"
    worker.trade = replace(original, received_ms=T, trade_ms=T - 1, quantity="20",
                           aud_per_usdt="1.4994")
    recorder.sample(T + 2, orders_known=True)
    segments = [capture(rig.db, symbol, T, T + 3) for symbol in SYMBOLS]
    raw = recorder.export()
    assert compare(raw, segments)["mismatches"] == {"aud_trade_mismatch": 1}
    counts = trade_details(read_tape(raw).frames, trade_index(segments))
    assert counts["trade_mismatch"] == counts["trade_and_receipt"] == 1
    assert counts["recorded_receipt_earlier"] == counts["quantity_changed"] == 1
    assert counts["rate_value_changed"] == counts["trade_time_changed"] == 1
    assert counts["rate_text_only"] == counts["rate_text_and_receipt"] == 0
    assert counts["by_source"][IR]["trade_mismatch"] == 1
    output = json.dumps(counts)
    for private in (original.native_id, original.aud_per_usdt, str(T)):
        assert private not in output


def test_missing_key_cannot_be_inferred_from_similar_trade(market):
    rig, recorder = market
    rig.tick(T)
    rig.aud.rate = rig.aud.highest = replace(rig.aud.rate, trade_id=2)
    recorder.sample(T, orders_known=True)
    counts = trade_details(read_tape(recorder.export()).frames, trade_index(rig.segments()))
    assert counts["absent_key"] == counts["trade_mismatch"] == 1
    assert counts["trade_and_receipt"] == counts["rate_value_changed"] == 0


@pytest.mark.parametrize("fault", [
    "source", "price", "trade_id", "receipt", "extra", "stored_pair", "stored_id",
    "stored_price", "missing_trade", "basis", "duplicate", "empty",
])
def test_invalid_input_fails_with_fixed_diagnostic(market, fault):
    rig, recorder = market
    rig.tick(T)
    recorder.sample(T, orders_known=True)
    frames = read_tape(recorder.export()).frames
    trades = trade_index(rig.segments())
    row = trades[FX_SOURCE, FX_PAIR, 1]
    frame = frames[0]
    if fault == "source":
        frames[0] = frame.model_copy(update={"aud": frame.aud.model_copy(
            update={"trade_source": "PRIVATE"})})
    elif fault == "price":
        frame.aud.trade["aud_per_usdt"] = "1e500000"
    elif fault == "trade_id":
        frame.aud.trade["trade_id"] = True
    elif fault == "receipt":
        frame.aud.trade["received_ms"] = -1
    elif fault == "extra":
        frame.aud.trade["PRIVATE"] = 1
    elif fault == "stored_pair":
        row["pair"] = "PRIVATE"
    elif fault == "stored_id":
        row["trade_id"] = 2
    elif fault == "stored_price":
        row["aud_per_usdt"] = "NaN"
    elif fault == "missing_trade":
        frame.aud.trade.clear()
    elif fault == "basis":
        frames[0] = frame.model_copy(update={"aud": frame.aud.model_copy(
            update={"basis": "quote_midpoint"})})
    elif fault == "duplicate":
        frames.append(frame)
    else:
        frames.clear()
    with pytest.raises(ValueError, match="^invalid AUD evidence$"):
        trade_details(frames, trades)
