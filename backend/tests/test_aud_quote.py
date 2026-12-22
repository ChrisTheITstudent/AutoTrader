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


def test_expired_opening_snapshot_waits_for_fresh_update(quote_engine, monkeypatch):
    service = AudReference(quote_engine, KrakenPublicAudSource(), True, True)
    feed = service.quotes
    stored = []
    monkeypatch.setattr(aud_quote, "save_quote", lambda engine, q: stored.append(q))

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
