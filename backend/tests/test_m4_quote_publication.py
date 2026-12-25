"""Synthetic quote receipt, durable storage and publication on a controlled clock."""

import asyncio
import json
import threading
from datetime import UTC, datetime

import pytest
from provider_rig import SYMBOLS, Rig, T

from app.market_data import aud_quote
from app.market_data.archive import capture
from app.market_data.aud_reference import AudRate
from app.paper.history import History
from app.risk.reconcile import archive_times
from app.risk.recording import Feeds, Recorder, read_tape
from scripts.m4_pilot_review import _diagnose
from scripts.review_risk_recording import compare

RECEIVED = T + 2100  # Beyond the 2 s quote sampler, within the 2.5 s reference window.
EVENT = RECEIVED - 20


class EndOfInput(Exception):
    pass


class Socket:
    """No connection. The next read occurs after the preceding update was published."""

    def __init__(self, published):
        self.published = published
        stamp = datetime.fromtimestamp(EVENT // 1000, UTC).replace(
            microsecond=(EVENT % 1000) * 1000
        )
        self.frames = iter([
            {"method": "subscribe", "success": True,
             "result": {**aud_quote.SUBSCRIBE, "symbol": aud_quote.PAIR}},
            {"channel": "ticker", "type": "update", "data": [{
                "symbol": aud_quote.PAIR, "timestamp": stamp.strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
                "bid": "1.499", "ask": "1.500", "bid_qty": "200", "ask_qty": "200",
            }]},
        ])

    async def send(self, data):
        assert json.loads(data)["method"] == "subscribe"

    async def recv(self):
        frame = next(self.frames, None)
        if frame is None:
            self.published()
            raise EndOfInput
        return json.dumps(frame)


@pytest.fixture
def market():
    rig = Rig()
    try:
        yield rig
    finally:
        rig.close()


def exercise(rig, monkeypatch, *, delay, backup=False, repeat=None):
    rig.tick(T, backup_quote=backup)
    feeds = Feeds(rig.candles, rig.reference, rig.aud, rig.depth)
    pending, published, later = (Recorder(feeds) for _ in range(3))
    recorders = (pending, published, later)
    for recorder in recorders:
        recorder.sample(T, orders_known=True)
    save = aud_quote.save_quote
    feed = rig.aud.quotes
    now = T
    monkeypatch.setattr(aud_quote, "now_ms", lambda: now)

    async def deliver():
        nonlocal now
        loop = asyncio.get_running_loop()
        committed = asyncio.Event()
        release = threading.Event()

        def hold_return(db, quote):
            result = save(db, quote)
            loop.call_soon_threadsafe(committed.set)
            if not release.wait(5):
                raise AssertionError("storage barrier expired")
            return result

        def on_publication():
            assert feed.frames["published"] == 1 and feed.quote.event_ms == EVENT
            published.sample(now, orders_known=True)

        if repeat is not None:
            now = RECEIVED - 100
            await rig.aud.accept(AudRate(1, T, now, repeat), "rest")
        monkeypatch.setattr(aud_quote, "save_quote", hold_return)
        now = RECEIVED
        worker = asyncio.create_task(feed.receive(Socket(on_publication)))
        try:
            await asyncio.wait_for(committed.wait(), 5)
            assert feed.phase == "saving" and not feed.frames["published"]
            pending.sample(now, orders_known=True)
            if repeat is not None:
                now += 1
                pending.sample(now, orders_known=True)
            assert now <= RECEIVED + delay
            now = RECEIVED + delay
        finally:
            release.set()
        with pytest.raises(EndOfInput):
            await worker

    asyncio.run(deliver())
    now = RECEIVED + 50
    for recorder in recorders:
        recorder.sample(now, orders_known=True)
    segments = [capture(rig.db, symbol, T, now + 1) for symbol in SYMBOLS]
    assert archive_times(History(segments)) == {T, RECEIVED}
    return [recorder.export() for recorder in recorders], segments


@pytest.mark.parametrize("backup, issue", [
    (False, "quote_mismatch"), (True, "quote_venue_mismatch"),
])
@pytest.mark.parametrize("delay", [0, 1])
def test_one_archive_separates_coverage_from_publication(market, monkeypatch, backup, issue, delay):
    (pending, published, later), segments = exercise(
        market, monkeypatch, delay=delay, backup=backup,
    )
    # The first depth and quote clocks overlap. The second quote has its own instant.
    early = compare(pending, segments)
    assert early["missing_frames"] == 0 and early["mismatches"] == {issue: 1}
    assert early["status"] == "differences"
    late = compare(later, segments)
    assert late["missing_frames"] == 1 and late["unmatched_frames"] == 0
    assert late["status"] == "differences"

    # Never move a late publication back to its receipt. Even 1 ms changes coverage.
    frame = read_tape(published).frames[1]
    assert frame.at_ms == RECEIVED + delay
    assert frame.aud.quote["received_ms"] == RECEIVED
    result = compare(published, segments)
    assert result["unmatched_frames"] == 0 and result["missing_frames"] == int(delay > 0)
    assert result["status"] == ("consistent" if delay == 0 else "differences")


@pytest.mark.parametrize("repeat, issue", [
    ("1.4995", "aud_receipt_mismatch"), ("1.499500", "aud_trade_mismatch"),
])
def test_trade_failure_can_mask_two_quote_differences(market, monkeypatch, repeat, issue):
    (pending, _, _), segments = exercise(market, monkeypatch, delay=2, repeat=repeat)
    comparison = compare(pending, segments)
    assert comparison["mismatches"] == {issue: 3}
    assert comparison["missing_frames"] == 0
    result = _diagnose(pending, segments, comparison)
    assert result["quote_failures_hidden_by_trade"] == result["quotes"]["different_quote"] == 2
    assert result["quotes"]["exact"] == 2
    assert result["trades"]["recorded_receipt_later"] == 3
