import asyncio
import json
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest

from app.config import Settings
from app.db import Base, make_engine
from app.market_data import aud_stream as stream
from app.market_data.aud_reference import AudRate, AudReference, KrakenPublicAudSource, recent_rates
from app.market_data.aud_venues import OKX, latest, verify_okx
from app.market_data.models import FeedError

TS = 1800000000000
ROW = dict(
    symbol="USDT/AUD",
    trade_id=42,
    price=Decimal("1.520"),
    qty=2,
    side="sell",
    timestamp="2027-01-15T08:00:00.000000Z",
)
RATE = AudRate(42, TS, TS + 100, "1.520")


def frame(*rows, kind="update"):
    return {"channel": "trade", "type": kind, "data": list(rows)}


@pytest.mark.parametrize(
    "change",
    [
        {"symbol": "USD/AUD"},
        {"price": 0},
        {"qty": -1},
        {"side": "bid"},
        {"trade_id": True},
        {"timestamp": "2027-01-15T08:00:06Z"},
        {"price": Decimal("1.7")},
        {"trade_id": 43, "timestamp": "2027-01-15T07:59:59Z"},
    ],
)
def test_reject_entire_bad_batch(change):
    with pytest.raises(FeedError):
        stream.parse_frame(frame(ROW, ROW | change), TS)


def test_trade_alias_preserves_first_decimal_text():
    rows = frame(ROW, ROW | {"price": Decimal("1.52")})
    assert stream.parse_frame(rows, TS + 100) == [RATE]


def test_handshake_and_heartbeat(monkeypatch):
    ack = {
        "method": "subscribe",
        "success": True,
        "result": {"channel": "trade", "symbol": stream.PAIR, "snapshot": True},
    }
    online = {"channel": "status", "data": [{"system": "online"}]}
    snapshot = frame(ROW | {"price": 1.52}, kind="snapshot")
    update = frame(ROW | {"price": 1.52, "trade_id": 43})

    class Socket:
        closed = False

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            self.closed = True

        async def send(self, message):
            assert json.loads(message)["params"] == {
                "channel": "trade",
                "symbol": [stream.PAIR],
                "snapshot": True,
            }

        async def recv(self):
            return json.dumps(self.messages.pop(0))

    socket = Socket()
    monkeypatch.setattr(stream, "connect", lambda *a, **k: socket)
    monkeypatch.setattr(stream, "now_ms", lambda: TS + 100)

    async def exercise():
        socket.messages = [online, ack, snapshot, {"channel": "heartbeat"}, update]
        events = stream.stream_trades()
        assert await anext(events) == (replace(RATE, aud_per_usdt="1.52"), True)
        assert await anext(events) == (replace(RATE, trade_id=43, aud_per_usdt="1.52"), False)
        await events.aclose()
        assert socket.closed
        for messages in (
            [online, snapshot],
            [online, ack, update],
            [online, ack | {"success": False}],
            [ack, snapshot],
            [{"channel": "status", "data": [{"system": "maintenance"}]}],
        ):
            socket.messages = messages
            with pytest.raises(FeedError):
                await anext(stream.stream_trades())

    asyncio.run(exercise())


def test_one_venue_two_transports(tmp_path: Path):
    engine = make_engine(f"sqlite:///{tmp_path / 'rates.db'}")
    Base.metadata.create_all(engine)
    service = AudReference(engine, KrakenPublicAudSource(), True, stream_enabled=True)
    service.stream_state = service.state = "observing"

    async def exercise():
        await service.accept(RATE, "stream", snapshot=True)
        await service.accept(replace(RATE, received_ms=TS + 200), "rest")
        newer = replace(RATE, trade_id=43, trade_ms=TS + 500, received_ms=TS + 620)
        await service.accept(newer, "stream")
        await service.accept(replace(RATE, received_ms=TS + 800), "rest")
        assert service.snapshot([], TS + 900)["trade_transport"] == "stream"
        service.stream_state = "retry"
        assert not service.snapshot([], TS + 900)["fresh"]
        await service.accept(replace(newer, received_ms=TS + 1000, aud_per_usdt="1.52"), "rest")
        assert service.snapshot([], TS + 1100)["trade_transport"] == "rest"
        assert recent_rates(engine, 5)[0]["received_ms"] == TS + 620
        await service.accept(replace(newer, received_ms=TS + 301000), "rest")
        assert not service.snapshot([], TS + 301000)["fresh"]
        report = service.detection.report()
        assert report["updates"] == report["matched"] == report["stream_first"] == 1
        assert report["stream_age_p95_ms"] == 120
        assert report["rest_minus_stream_p50_ms"] == 380
        with pytest.raises(FeedError):
            await service.accept(RATE, "rest")
        with pytest.raises(FeedError):
            await service.accept(replace(newer, aud_per_usdt="1.8"), "stream")
        assert service.snapshot([], TS + 301000)["basis"] == "disagreement"
        assert service.snapshot([], TS + 301000)["conflict_key"] == "kraken_trade_identity"

    try:
        asyncio.run(exercise())
    finally:
        engine.dispose()


def test_signed_lead_and_memory_bound():
    d = stream.Detection()
    assert d.report()["rest_minus_stream_p50_ms"] is None
    d.record(RATE, "rest")
    d.record(replace(RATE, received_ms=TS + 130), "stream")
    assert d.report()["rest_minus_stream_p50_ms"] == -30
    for i in range(43, 4200):
        d.record(replace(RATE, trade_id=i), "stream")
    assert len(d.pending) == d.report()["updates"] == 4096


def test_stream_requires_reference():
    with pytest.raises(ValueError, match="AUD stream"):
        Settings(aud_stream_enabled=True)


def test_okx_product_and_trade():
    product = dict(instId="USDT-AUD", baseCcy="USDT", quoteCcy="AUD", instType="SPOT", state="live")
    verify_okx({"code": "0", "data": [product]})
    for change in ({"instType": "SWAP"}, {"state": "suspend"}, {"baseCcy": "USD"}):
        with pytest.raises(FeedError):
            verify_okx({"code": "0", "data": [product | change]})
    trade = dict(
        instId="USDT-AUD",
        tradeId="93475",
        px="1.5481",
        sz="2345",
        ts=str(TS),
        side="sell",
        source="0",
    )
    assert latest(OKX, {"code": "0", "data": [trade]}, TS).native_id == "93475"
    for change in (
        {"ts": str(TS + 6000)},
        {"instId": "AUD-USDT"},
        {"tradeId": "-2"},
        {"sz": "0"},
        {"source": "1"},
        {"side": "x"},
    ):
        with pytest.raises(FeedError):
            latest(OKX, {"code": "0", "data": [trade | change]}, TS)
