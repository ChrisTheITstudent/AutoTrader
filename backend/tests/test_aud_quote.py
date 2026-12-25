import asyncio
import json
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest

from app.config import Settings
from app.db import Base, make_engine
from app.market_data import aud_quote
from app.market_data.aud_quote import PAIR, SUBSCRIBE, QuoteFeed, parse_quote
from app.market_data.aud_reference import AudRate, AudReference, KrakenPublicAudSource
from app.market_data.models import FeedError

TS = 1800000000000


def message(**changes: Any) -> dict[str, Any]:
    row = {
        "symbol": PAIR,
        "bid": "1.50",
        "ask": "1.501",
        "bid_qty": 1,
        "ask_qty": 2,
        "timestamp": datetime.fromtimestamp(TS / 1000, UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        **changes,
    }
    return {"channel": "ticker", "type": "update", "data": [row]}


@pytest.mark.parametrize(
    "change",
    [
        {"symbol": "USD/AUD"},
        {"bid": "NaN"},
        {"ask_qty": 0},
        {"bid_qty": -1},
        {"bid": "1.502"},
        {"ask": "1.55"},
        {"timestamp": "bad"},
        {"bid": True},
    ],
)
def test_invalid_quote(change: dict[str, Any]) -> None:
    with pytest.raises(FeedError):
        parse_quote(message(**change), TS)


def test_opt_in_and_time_boundaries() -> None:
    assert not Settings().aud_quote_enabled
    with pytest.raises(ValueError):
        Settings(aud_quote_enabled=True, aud_reference_enabled=False)
    sample = parse_quote(message(), TS)
    assert sample.midpoint == Decimal("1.5005")
    assert sample.fresh(TS + 15000)
    assert not sample.fresh(TS + 15001)
    for receipt in [TS - 5001, TS + 15001]:
        with pytest.raises(FeedError):
            parse_quote(message(), receipt)


def test_selection_and_fail_closed() -> None:
    engine = make_engine("sqlite://")
    service = AudReference(engine, KrakenPublicAudSource(), True, True)
    service.quotes.state = "observing"
    service.quotes.quote = parse_quote(message(), TS)
    prices = [{"symbol": "BTCUSDT", "fresh": True, "price": "10", "event_ms": TS}]
    result = service.snapshot(prices, TS)
    assert result["basis"] == "quote_midpoint" and result["rate"] is None
    assert result["symbols"][0]["indicative_aud"] == "15.0050"
    assert not service.snapshot(prices, TS + 15001)["fresh"]
    service.state = "observing"
    service.rate = AudRate(1, TS, TS, "1.501")
    assert service.snapshot(prices, TS)["basis"] == "last_trade"
    service.rate = AudRate(2, TS, TS, "1.8")
    conflict = service.snapshot(prices, TS)
    assert conflict["basis"] == "disagreement" and not conflict["fresh"]
    assert conflict["symbols"][0]["indicative_aud"] is None
    assert conflict["conflict_key"] == "low=kraken_spot/quote,high=kraken_spot/trade"
    detail = conflict["conflict_detail"]
    assert detail["prices"][detail["high"]] == "1.8"
    assert float(detail["range_bps"]) > 100
    service.rate = AudRate(3, TS, TS, "1.501")
    recovered = service.snapshot(prices, TS)
    assert recovered["fresh"] and recovered["conflict_detail"] is None
    service.rate = AudRate(4, TS - 300001, TS, "1.50")
    assert service.snapshot(prices, TS)["basis"] == "quote_midpoint"
    service.quotes.state = "retry"
    assert not service.snapshot(prices, TS)["fresh"]
    engine.dispose()


def test_subscription_and_regression(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'quote.db'}")
    Base.metadata.create_all(engine)
    feed = QuoteFeed(engine, True)
    frames = iter(
        [
            {"method": "subscribe", "result": {**SUBSCRIBE, "symbol": PAIR}, "success": True},
            message(),
            {"channel": "heartbeat"},
            message(),
            message(timestamp="2027-01-15T07:59:59.999Z"),
        ]
    )

    class Socket:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def send(self, raw):
            assert json.loads(raw)["params"] == {**SUBSCRIBE, "symbol": [PAIR]}

        async def recv(self):
            return json.dumps(next(frames))

    monkeypatch.setattr(aud_quote, "connect", lambda *args, **kwargs: Socket())
    monkeypatch.setattr(aud_quote, "now_ms", lambda: TS)
    with pytest.raises(FeedError, match="regressed_quote"):
        asyncio.run(feed.stream())
    assert feed.quote is None and feed.last_event == TS
    engine.dispose()


ACK = {"method": "subscribe", "result": {**SUBSCRIBE, "symbol": PAIR}, "success": True}
EXPIRED = message(timestamp="2027-01-15T07:59:44.999Z") | {"type": "snapshot"}


class Frames:
    def __init__(self, *frames):
        self.frames = iter(frames)

    async def send(self, data):
        assert json.loads(data)["params"]["symbol"] == [PAIR]

    async def recv(self):
        item = next(self.frames)
        if callable(item):
            item = item()
        if isinstance(item, Exception):
            raise item
        return json.dumps(item)


@pytest.fixture
def quote_engine(tmp_path, monkeypatch):
    engine = make_engine(f"sqlite:///{tmp_path / 'quotes.db'}")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(aud_quote, "now_ms", lambda: TS)
    try:
        yield engine
    finally:
        engine.dispose()


def test_same_millisecond_updates_keep_first_sample_on_open_feed(quote_engine):
    feed = QuoteFeed(quote_engine, True)
    frames = Frames(ACK, message(), message(bid="1.499"), FeedError("stop"))
    with pytest.raises(FeedError, match="stop"):
        asyncio.run(feed.receive(frames))
    assert feed.quote == parse_quote(message(), TS)
    assert feed.frames["published"] == feed.frames["duplicate"] == 1


def test_restarted_quote_feed_keeps_first_receipt_and_decimal_text(quote_engine):
    first = parse_quote(message(), TS - 1000)
    assert aud_quote.save_quote(quote_engine, first) == first
    feed = QuoteFeed(quote_engine, True)
    snapshot = message(bid="1.500", ask="1.5010", bid_qty="1.00", ask_qty="2.0")
    with pytest.raises(FeedError, match="stop"):
        asyncio.run(feed.receive(Frames(ACK, snapshot | {"type": "snapshot"}, FeedError("stop"))))
    assert feed.quote == first
    assert feed.quote.fresh(TS + 14000)
    assert not feed.quote.fresh(TS + 14001)


def test_restarted_quote_feed_rechecks_original_age(quote_engine, monkeypatch):
    aud_quote.save_quote(quote_engine, parse_quote(message(), TS - 1000))
    monkeypatch.setattr(aud_quote, "now_ms", lambda: TS + 14001)
    feed = QuoteFeed(quote_engine, True)
    with pytest.raises(FeedError, match="quote_expired_during_save"):
        asyncio.run(feed.receive(Frames(ACK, message() | {"type": "snapshot"})))
    assert feed.quote is None and feed.frames["published"] == 0


@pytest.mark.parametrize(
    "change", [{"bid": "1.499"}, {"ask": "1.502"}, {"bid_qty": 2}, {"ask_qty": 3}]
)
def test_restarted_quote_feed_rejects_durable_conflict(quote_engine, change):
    first = parse_quote(message(), TS - 1000)
    aud_quote.save_quote(quote_engine, first)
    feed = QuoteFeed(quote_engine, True)
    with pytest.raises(FeedError, match="conflicting_aud_quote") as exc:
        asyncio.run(feed.receive(Frames(ACK, message(**change) | {"type": "snapshot"})))
    assert feed.retry_cause(exc.value) == "invalid_frame"
    assert feed.quote is None and feed.frames["published"] == 0
    assert aud_quote.save_quote(quote_engine, parse_quote(message(), TS)) == first


def test_expired_opening_snapshot_waits_for_fresh_update(quote_engine, monkeypatch):
    service = AudReference(quote_engine, KrakenPublicAudSource(), True, True)
    feed = service.quotes
    stored = []

    def save(engine, q):
        stored.append(q)
        return q

    monkeypatch.setattr(aud_quote, "save_quote", save)

    def waiting():
        status = service.snapshot([], TS)
        assert status["quote_state"] == "awaiting_update"
        assert not status["fresh"] and status["quote"] is None
        assert not stored and feed.last_event == -1
        return message()

    with pytest.raises(FeedError, match="stop"):
        asyncio.run(
            feed.receive(Frames(ACK, EXPIRED, {"channel": "heartbeat"}, waiting, FeedError("stop")))
        )
    assert stored == [parse_quote(message(), TS)]
    status = service.snapshot([], TS)
    assert status["quote_fresh"]
    assert status["quote_recovery"] == dict(
        expired_snapshots=1, same_socket_recoveries=1, retries=0
    )
    assert not service.snapshot([], TS + 15001)["fresh"]


@pytest.mark.parametrize(
    "frames,reason",
    [
        ([EXPIRED], "unconfirmed_quote"),
        ([ACK, EXPIRED, EXPIRED], "unexpected_quote_snapshot"),
        ([ACK, EXPIRED | {"type": "update"}], "invalid_quote_age"),
        (
            [ACK, message(timestamp="2027-01-15T08:00:05.001Z") | {"type": "snapshot"}],
            "invalid_quote_age",
        ),
        (
            [ACK, message(timestamp="2027-01-15T07:59:40Z", ask="1.49") | {"type": "snapshot"}],
            "invalid_quote_spread",
        ),
        ([ACK, EXPIRED, {"channel": "status", "data": [{"system": "offline"}]}], "venue_offline"),
    ],
)
def test_only_old_opening_snapshot_can_wait(quote_engine, frames, reason):
    feed = QuoteFeed(quote_engine, True)
    with pytest.raises(FeedError, match=reason):
        asyncio.run(feed.receive(Frames(*frames)))
    assert feed.quote is None and feed.recovered_snapshots == 0


def test_heartbeat_and_expired_snapshot_do_not_extend_deadline(quote_engine, monkeypatch):
    feed = QuoteFeed(quote_engine, True)
    deadlines = []
    original = asyncio.timeout_at

    def observe(when):
        deadlines.append(when)
        return original(when)

    monkeypatch.setattr(asyncio, "timeout_at", observe)
    with pytest.raises(TimeoutError):
        asyncio.run(feed.receive(Frames(ACK, EXPIRED, {"channel": "heartbeat"}, TimeoutError())))
    assert len(deadlines) == 4 and len(set(deadlines)) == 1
    assert feed.quote is None


def test_recheck_quote_after_slow_storage(quote_engine, monkeypatch):
    feed = QuoteFeed(quote_engine, True)

    def slow(engine, q):
        monkeypatch.setattr(aud_quote, "now_ms", lambda: TS + 15001)
        return q

    monkeypatch.setattr(aud_quote, "save_quote", slow)
    with pytest.raises(FeedError, match="expired_during_save"):
        asyncio.run(feed.receive(Frames(ACK, message())))
    assert feed.quote is None and feed.state != "observing"


def test_expired_sample_does_not_block_replacement(quote_engine):
    feed = QuoteFeed(quote_engine, True)
    feed.quote = parse_quote(message(timestamp="2027-01-15T07:59:44.999Z"), TS - 100)
    with pytest.raises(FeedError, match="stop"):
        asyncio.run(feed.receive(Frames(ACK, message(), FeedError("stop"))))
    assert feed.quote.event_ms == TS


def test_sampled_out_frame_never_refreshes_quote(quote_engine, monkeypatch):
    service = AudReference(quote_engine, KrakenPublicAudSource(), True, True)
    feed = service.quotes

    def burst():
        monkeypatch.setattr(aud_quote, "now_ms", lambda: TS + 1000)
        return message(timestamp="2027-01-15T08:00:01Z", bid="1.499")

    frames = Frames(ACK, message(), message(), burst, {"channel": "heartbeat"}, FeedError("end"))
    with pytest.raises(FeedError, match="end"):
        asyncio.run(feed.receive(frames))
    row = service.snapshot([], TS + 15001)
    assert row["quote_diagnostics"]["frames"] == {
        "ack": 1, "published": 1, "duplicate": 1, "sampled_out": 1, "heartbeat": 1,
    }
    assert row["quote_diagnostics"]["skipped_fresh"]
    assert row["quote"]["event_ms"] == TS
    assert not row["quote_fresh"] and not row["quote_usable"] and row["quote_source"] is None
    assert not feed.diagnostics(TS + 16001)["skipped_fresh"]


def test_quote_retry_categories_and_shutdown_in_backoff(quote_engine, monkeypatch):
    feed = QuoteFeed(quote_engine, True)
    failures = iter([
        ("connecting", TimeoutError()),
        ("receiving", TimeoutError()),
        ("receiving", FeedError("quote_stream_stalled")),
        ("saving", RuntimeError("private")),
        ("receiving", FeedError("invalid_quote_age")),
    ])
    delays = []

    async def stream():
        feed.phase, error = next(failures)
        raise error

    async def wait(seconds):
        delays.append(seconds)
        assert feed.state == "retry" and feed.phase == "backoff"
        if len(delays) == 5:
            raise asyncio.CancelledError

    monkeypatch.setattr(feed, "stream", stream)
    monkeypatch.setattr(asyncio, "sleep", wait)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(feed.run())
    diag = feed.diagnostics(TS)
    assert diag["phase"] == feed.state == "stopped" and feed.quote is None
    assert delays == [5, 10, 20, 40, 80]
    assert diag["last_retry"] == "invalid_frame" and diag["last_delay_s"] == 80
    assert diag["retry_causes"] == dict.fromkeys(
        ["connection_timeout", "read_timeout", "no_progress", "storage", "invalid_frame"], 1
    )
    assert "private" not in json.dumps(diag)
    assert feed.retries == sum(diag["retry_causes"].values())


def test_retry_after_recovery_retains_failure_history(quote_engine, monkeypatch):
    feed = QuoteFeed(quote_engine, True)
    delays = []

    async def stream():
        if len(delays) == 2:
            await feed.receive(Frames(ACK, message(), FeedError("venue_offline")))
        raise ConnectionError()

    async def wait(seconds):
        delays.append(seconds)
        assert feed.quote is None
        if len(delays) == 3:
            raise asyncio.CancelledError

    monkeypatch.setattr(feed, "stream", stream)
    monkeypatch.setattr(asyncio, "sleep", wait)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(feed.run())
    assert delays == [5, 10, 5]
    assert feed.diagnostics(TS)["retry_causes"] == {"connection": 2, "offline": 1}
