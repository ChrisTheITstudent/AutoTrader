"""Synthetic provider and archive clocks. No collector or external requests."""

import asyncio
from dataclasses import replace

import pytest
from provider_rig import BTC, Rig, T

from app.market_data.aud_quote import save_quote
from app.market_data.aud_venues import IR
from app.market_data.depth_storage import save_depth
from app.risk.recording import Feeds, Recorder
from scripts.m4_coverage import timing
from scripts.review_risk_recording import compare


@pytest.fixture
def inputs():
    rig = Rig()
    try:
        yield rig, Recorder(Feeds(rig.candles, rig.reference, rig.aud, rig.depth))
    finally:
        rig.close()


def test_synchronous_depth_capture_cannot_repair_a_separate_quote_gap(inputs, monkeypatch):
    rig, recorder = inputs
    rig.tick(T)
    recorder.sample(T, orders_known=True)
    # The independent quote arrives between samples. Preserve its original receipt.
    save_quote(rig.db, replace(rig.aud.quotes.quote, event_ms=T + 100, received_ms=T + 180), IR)
    monkeypatch.setattr("provider_rig.save_depth", lambda *_: None)
    rig.tick(T + 300)
    recorder.sample(T + 300, orders_known=True)
    raw, periodic = recorder.export(), rig.segments()
    assert compare(raw, periodic)["mismatches"] == {"depth_mismatch": 1}
    # The recorder saw both books even though the periodic archive missed an update.
    assert timing(raw, periodic) == {
        "frames": 2, "both_books": 2, "complete_inputs": 2,
        "depth_instants": 1, "quote_instants": 3, "simultaneous_instants": 1,
        "missing_depth_instants": 0, "missing_quote_instants": 1,
        "missing_simultaneous_instants": 0, "missing_frames": 1,
    }
    for worker in rig.depth.workers:
        save_depth(rig.db, worker.snapshot(T + 300)["book"], T + 300)
    exact = rig.segments()
    comparison = compare(raw, exact)
    counts = timing(raw, exact)
    assert comparison["mismatches"] == {} and comparison["status"] == "differences"
    assert counts["depth_instants"] == counts["simultaneous_instants"] == 2
    assert counts["missing_quote_instants"] == counts["missing_frames"] == 1
    assert counts["missing_frames"] == comparison["missing_frames"]


def test_quote_clock_uses_the_later_of_receipt_and_exchange_time(inputs):
    rig, recorder = inputs
    rig.tick(T)
    recorder.sample(T, orders_known=True)
    for event_ms, received_ms in ((T + 50, T + 100), (T + 400, T + 350)):
        quote = replace(rig.aud.quotes.quote, event_ms=event_ms, received_ms=received_ms)
        rig.aud.book.quote = save_quote(rig.db, quote, IR)
        rig.aud.book.state = "observing"
        recorder.sample(max(event_ms, received_ms), orders_known=True)
    rig.tick(T + 600)
    recorder.sample(T + 600, orders_known=True)
    raw, segments = recorder.export(), rig.segments()
    counts = timing(raw, segments)
    assert counts["quote_instants"] == counts["complete_inputs"] == 4
    assert counts["missing_frames"] == counts["missing_quote_instants"] == 0
    assert compare(raw, segments)["status"] == "consistent"


def test_depth_only_quote_only_and_shared_gaps_count_once_each(inputs, monkeypatch):
    rig, recorder = inputs
    rig.tick(T)
    recorder.sample(T, orders_known=True)
    with monkeypatch.context() as patch:
        patch.setattr("provider_rig.save_quote", lambda db, quote: quote)
        rig.tick(T + 100)  # Two books and no retained quote.
    quote = rig.aud.quotes.quote
    for venue in ("kraken_spot", IR):
        save_quote(rig.db, replace(quote, event_ms=T + 110, received_ms=T + 200), venue)
    # The delayed older event cannot displace the later quote in History.
    save_quote(rig.db, replace(quote, event_ms=T + 105, received_ms=T + 250), IR)
    rig.tick(T + 300)  # Both books and one quote.
    rig.tick(T + 600)
    recorder.sample(T + 600, orders_known=True)
    raw, segments = recorder.export(), rig.segments()
    counts = timing(raw, segments)
    assert counts == {
        "frames": 2, "both_books": 2, "complete_inputs": 2,
        "depth_instants": 4, "quote_instants": 4, "simultaneous_instants": 3,
        "missing_depth_instants": 2, "missing_quote_instants": 2,
        "missing_simultaneous_instants": 1, "missing_frames": 3,
    }
    assert counts["missing_frames"] == compare(raw, segments)["missing_frames"]


@pytest.mark.parametrize("fault", ["book", "primary", "quote", "alignment", "orders", "veto"])
def test_missing_inputs_are_distinct_from_missing_frames(inputs, fault):
    rig, recorder = inputs
    rig.tick(T)
    if fault == "book":
        rig.depth.workers[0].state = "synchronising"
    elif fault == "primary":
        rig.micro.state = "reconnecting"
        asyncio.run(rig.reference.step(T))
    elif fault == "quote":
        rig.aud.quotes.state = "reconnecting"
    elif fault == "alignment":
        rig.candles.prices.pop(BTC)
    elif fault == "veto":
        rig.aud.conflict_id = rig.aud.highest.trade_id
    recorder.sample(T, orders_known=fault != "orders")
    counts = timing(recorder.export(), rig.segments())
    assert counts["frames"] == 1 and counts["both_books"] == int(fault != "book")
    assert counts["complete_inputs"] == counts["missing_frames"] == 0
