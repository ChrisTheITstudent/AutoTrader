"""Invented five-trade scenario. Aggregates cannot reconstruct the owner's event order."""

import asyncio
import hashlib
from decimal import Decimal

import pytest
from provider_rig import BTC, SYMBOLS, Rig, T
from sqlalchemy import inspect

from app.db import make_engine
from app.market_data.archive import capture
from app.market_data.aud_quote import AudQuote, save_quote
from app.market_data.aud_reference import AudRate
from app.risk.engine import run
from app.risk.publications import PublicationRecorder, PublishedEvidence, scenario_pin
from app.risk.recording import Feeds, Recorder
from scripts import risk_evidence
from scripts.m4_coverage import timing
from scripts.m4_pilot_review import _diagnose
from scripts.m4_receipts import ReceiptTrace, review_saved
from scripts.risk_demo import rules


def synthetic_run(market):
    aud = market.aud
    feeds = Feeds(market.candles, market.reference, aud, market.depth)
    recorder, publications = Recorder(feeds), PublicationRecorder(feeds)
    trace = ReceiptTrace()

    def sample(now):
        recorder.sample(now, orders_known=True)
        publications.sample(now, orders_known=True)
        trace.sample(now, rest_observing=aud.state == "observing",
                     stream_observing=aud.stream_state == "observing")

    sample(T)
    sample(T + 2000)
    # Each group starts with a new stream trade. REST confirms that trade
    # after the initial samples, then every 30 seconds. Two slots go unused.
    groups = [(70, 5, "1.499500"), (30, 4, "1.4995"), (25, 3, "1.499500"),
              (20, 2, "1.4995"), (1, 1, "1.4995")]
    i = 0
    for identity, (length, initial, spelling) in enumerate(groups, start=1):
        traded = T + 4000 + 2000 * i - 50
        for offset in range(length):
            now = T + 4000 + 2000 * i
            if not offset or (offset >= initial and (offset - initial) % 15 == 0):
                transport = "rest" if offset else "stream"
                rate = AudRate(identity, traded, now - 40, spelling if offset else "1.4995")
                asyncio.run(aud.accept(rate, transport))
                if transport == "stream":
                    assert aud.stream_rate is rate
                    aud.stream_state = "observing"
                else:
                    assert aud.rate is rate
                    aud.state = "observing"
                trace.publish(now - 30, rate, transport)
                publications.trade(now - 30, rate, transport)
            # Independent quote clock. In two cases publication completes
            # after the decision despite an earlier archived receipt.
            if i % 10 != 9:
                stamp = now if i >= 144 else now - 20
                quote = save_quote(market.db, AudQuote(stamp, stamp, "1.499", "1.500", "10", "10"))
                ref = publications.arrival('kraken_spot', quote)
                if i not in (10, 11):
                    publications.publish(stamp, ref)
                    aud.quotes.quote = quote
                    aud.quotes.state = "observing"
            market.tick(now, include_aud=False, depth_available=i not in (0, 5))
            if i in (0, 5, 6, 7, 8):
                market.candles.prices.pop(BTC)
            sample(now)
            if i in (10, 11):
                publications.publish(now, ref)
                aud.quotes.quote = quote
            i += 1
    segments = [capture(market.db, symbol, T, T + 300_000) for symbol in SYMBOLS]
    return recorder.export(), segments, trace, publications.export()


def test_later_receipts_can_be_logged_without_changing_a_single_rejection(tmp_path, monkeypatch):
    monkeypatch.setattr(risk_evidence, "DATA_DIR", tmp_path / "data")
    market = Rig()
    try:
        raw, segments, trace, current = synthetic_run(market)
    finally:
        market.close()
    result = risk_evidence.save("invented", raw, segments, source="synthetic", revision="d" * 40)
    comparison = result["comparison"]
    assert comparison["mismatches"] == {"aud_trade_mismatch": 87, "aud_receipt_mismatch": 44}
    assert comparison["missing_frames"] == 130 and comparison["unmatched_frames"] == 131
    assert timing(raw, segments) == {
        "frames": 148, "complete_inputs": 141, "both_books": 144, "depth_instants": 144,
        "quote_instants": 132, "simultaneous_instants": 2, "missing_depth_instants": 0,
        "missing_quote_instants": 130, "missing_simultaneous_instants": 0, "missing_frames": 130,
    }
    details = _diagnose(raw, segments, comparison)
    assert "original_summary_reproduced" not in details
    assert details["matched_frames"] == 17 and details["complete_and_matched"] == 14
    assert details["matched_archive_instants"] == 14 and details["archive_instants"] == 274
    assert details["trades"]["distinct_trades"] == 5
    assert details["trades"]["distinct_mismatched_trades"] == 4
    assert details["trades"]["exact"] == 15 and details["trades"]["unselected"] == 2
    assert details["quotes"]["exact"] == 144 and details["quote_failures_hidden_by_trade"] == 2
    pin = result["manifest_sha256"]
    log = trace.export(pin)
    explanation = review_saved("invented", pin, log, hashlib.sha256(log).hexdigest())
    assert explanation["archive_comparison"] == "differences"
    assert explanation["published"] == 16
    assert explanation["selected"] == explanation["exact_publications"] == 146
    assert explanation["unproven"] == 0 and explanation["later_receipts"] == 131
    assert explanation["archived_receipt_expired"] == 37
    assert explanation["rate_text_and_receipt"] == 87
    assert risk_evidence.load_pair("invented", pin) == (raw, segments, result)

    # There is no path from the separate explanation to an authorised ledger.
    ledger = make_engine("sqlite://")
    try:
        # Even independently captured v2 receipts cannot repair missing quote samples.
        settings = dict(rules={s: rules(s) for s in SYMBOLS}, fx_tick=Decimal(".00001"))
        pinned = PublishedEvidence(current, scenario_pin(current, segments, (), **settings))
        for evidence in (raw, log, pinned):
            with pytest.raises(ValueError):
                run(ledger, segments, evidence, (), mode="new", **settings)
            assert inspect(ledger).get_table_names() == []
    finally:
        ledger.dispose()
