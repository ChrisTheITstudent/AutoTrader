"""Independent synthetic receipt ordering, rejection and trace integrity."""

import hashlib
import json
from dataclasses import replace

import pytest
from provider_rig import SYMBOLS, Rig, T

from app.market_data.archive import capture
from app.market_data.aud_reference import AudRate
from app.market_data.models import FeedError
from app.paper.history import encode
from app.risk.recording import Feeds, Recorder
from scripts import m4_receipts, risk_evidence
from scripts.m4_pilot_review import _diagnose
from scripts.m4_receipts import ReceiptTrace, review_saved
from scripts.review_risk_recording import compare

RATE = AudRate(1, T, T, "1.4995")
ACTIVE = {"rest_observing": True, "stream_observing": True}


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


@pytest.fixture
def case(tmp_path, monkeypatch):
    monkeypatch.setattr(risk_evidence, "DATA_DIR", tmp_path / "data")
    market = Rig()
    try:
        market.tick(T)
        recorder = Recorder(Feeds(market.candles, market.reference, market.aud, market.depth))
        recorder.sample(T, orders_known=True)
        recorder.sample(T + 1, orders_known=True)
        raw = recorder.export()
        segments = [capture(market.db, symbol, T, T + 2) for symbol in SYMBOLS]
    finally:
        market.close()

    def save(run="x", source="synthetic", revision="a" * 40):
        report = risk_evidence.save(run, raw, segments, source=source, revision=revision)
        return report["manifest_sha256"]

    return save


def report(trace, pin):
    raw = trace.export(pin)
    return review_saved("x", pin, raw, digest(raw))


def test_later_publication_at_identical_millisecond_never_backfills_first_sample(case):
    pin = case()
    trace = ReceiptTrace()
    trace.sample(T, **ACTIVE)
    trace.publish(T, RATE, "rest")
    trace.sample(T + 1, **ACTIVE)
    result = report(trace, pin)
    assert result["archive_comparison"] == "consistent"
    assert result["selected"] == 2 and result["published"] == 1
    assert result["exact_publications"] == result["unproven"] == 1
    assert all(k not in json.dumps(result) for k in (pin, RATE.aud_per_usdt, str(T), "trade_id"))


@pytest.mark.parametrize("stream_first", [False, True])
def test_active_transport_and_rest_tie_break_preserve_exact_text(case, stream_first):
    trace = ReceiptTrace()
    publications = [(RATE, "rest"), (replace(RATE, aud_per_usdt="1.499500"), "stream")]
    for rate, transport in publications[::(-1 if stream_first else 1)]:
        trace.publish(T, rate, transport)
    trace.sample(T, **ACTIVE)
    trace.sample(T + 1, rest_observing=False, stream_observing=True)
    result = report(trace, case())
    assert result["exact_publications"] == 1 and result["unproven"] == 1


@pytest.mark.parametrize("fault", ["absent", "spelling", "disabled", "superseded", "price"])
def test_price_or_id_alone_cannot_explain_a_claim(case, fault):
    trace = ReceiptTrace()
    if fault != "absent":
        rate = {"price": "1.5", "spelling": "1.499500"}.get(fault, RATE.aud_per_usdt)
        trace.publish(T, replace(RATE, aud_per_usdt=rate), "rest")
    if fault == "superseded":
        trace.publish(T, replace(RATE, trade_id=2), "stream")
    for t in (T, T + 1):
        trace.sample(t, rest_observing=fault != "disabled", stream_observing=False)
    result = report(trace, case())
    assert result["exact_publications"] == 0 and result["unproven"] == 2


def complete():
    trace = ReceiptTrace()
    trace.publish(T, RATE, "rest")
    trace.sample(T, **ACTIVE)
    trace.sample(T + 1, **ACTIVE)
    return trace


def test_synthetic_log_cannot_explain_a_historical_declaration(case):
    pin = case(source="historical")
    with pytest.raises(ValueError, match="invalid synthetic receipt evidence"):
        report(complete(), pin)


def test_trace_cannot_move_between_saved_pairs_with_identical_market_bytes(case):
    pin = case()
    raw = complete().export(pin)
    other = case("other", revision="b" * 40)
    with pytest.raises(ValueError):
        review_saved("other", other, raw, digest(raw))


@pytest.mark.parametrize("fault", [
    "pin", "encoding", "format", "extra", "type", "unknown", "dropped", "advanced", "outside",
])
def test_malformed_trace_or_sample_sequence_rejected(case, fault):
    pin = case()
    raw = complete().export(pin)
    original = digest(raw)
    payload = json.loads(raw)
    events = payload["events"]
    if fault == "extra":
        events[0]["PRIVATE"] = 1
    elif fault == "type":
        events[1]["stream_observing"] = 1
    elif fault == "format":
        payload["format"] = "PRIVATE"
    elif fault == "unknown":
        events[1]["kind"] = "PRIVATE"
    elif fault == "dropped":
        events.pop()
    elif fault == "advanced":
        events[1], events[2] = events[2], events[1]
    elif fault == "outside":
        events[-1]["at_ms"] += 1
    raw = encode(payload).encode("ascii")
    if fault in ("pin", "encoding"):
        raw += b" "
    with pytest.raises(ValueError, match="^invalid synthetic receipt evidence$"):
        review_saved("x", pin, raw, original if fault == "pin" else digest(raw))


@pytest.mark.parametrize("fault", [
    "earlier", "transport", "snapshot", "duplicate", "future", "conflict", "state", "limit",
])
def test_failed_capture_poisoning_prevents_export(fault, monkeypatch):
    trace = ReceiptTrace()
    trace.publish(T, RATE, "stream", snapshot=True)
    trace.sample(T, **ACTIVE)
    if fault == "limit":
        monkeypatch.setattr(m4_receipts, "MAX_EVENTS", 2)
    with pytest.raises((ValueError, FeedError)):
        if fault == "state":
            trace.sample(T + 1, rest_observing=1, stream_observing=False)
        elif fault == "earlier":
            trace.publish(T - 1, replace(RATE, received_ms=T - 1), "rest")
        elif fault == "transport":
            trace.publish(T, RATE, "PRIVATE")
        elif fault == "snapshot":
            trace.publish(T, RATE, "rest", snapshot=True)
        elif fault == "duplicate":
            trace.publish(T, RATE, "stream")
        elif fault == "future":
            trace.publish(T, replace(RATE, received_ms=T + 1), "rest")
        elif fault == "conflict":
            trace.publish(T, replace(RATE, aud_per_usdt="1.5"), "rest")
        else:
            trace.sample(T + 1, **ACTIVE)
    with pytest.raises(ValueError):
        trace.export("b" * 64)


def test_equal_marginal_counts_need_not_describe_the_same_decisions():
    market = Rig()
    try:
        recorder = Recorder(Feeds(market.candles, market.reference, market.aud, market.depth))
        market.tick(T)
        recorder.sample(T, orders_known=True)
        recorder.sample(T + 1, orders_known=True)
        market.tick(T + 2)
        recorder.sample(T + 2, orders_known=False)
        raw, segments = recorder.export(), market.segments()
    finally:
        market.close()
    result = _diagnose(raw, segments, compare(raw, segments))
    assert result["matched_frames"] == 3
    assert result["complete_and_matched"] == result["matched_archive_instants"] == 2
    assert result["complete_matched_archive_instants"] == 1


@pytest.mark.parametrize(("delay", "expected"), [(1, 0), (2, 1), (3, 1)])
def test_publication_follows_first_durable_input(tmp_path, monkeypatch, delay, expected):
    from app.market_data.aud_reference import save_rate

    monkeypatch.setattr(risk_evidence, "DATA_DIR", tmp_path / "data")
    market = Rig()
    try:
        # A slower callback carries an earlier receipt for the same trade.
        market.tick(T, include_aud=False)
        save_rate(market.db, replace(RATE, received_ms=T + 2))
        market.aud.stream_state = "observing"
        market.aud.stream_rate = market.aud.highest = RATE
        recorder = Recorder(Feeds(market.candles, market.reference, market.aud, market.depth))
        recorder.sample(T + 4, orders_known=True)
        raw = recorder.export()
        segments = [capture(market.db, symbol, T, T + 5) for symbol in SYMBOLS]
    finally:
        market.close()
    pin = risk_evidence.save("x", raw, segments, source="synthetic", revision="d" * 40)
    trace = ReceiptTrace()
    trace.publish(T + delay, RATE, "stream")
    trace.sample(T + 4, rest_observing=False, stream_observing=True)
    result = report(trace, pin["manifest_sha256"])
    assert result["archive_comparison"] == "differences"
    assert result["exact_publications"] == expected
    assert result["unproven"] == 1 - expected
