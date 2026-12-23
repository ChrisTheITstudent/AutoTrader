"""Deterministic transport faults using a simulated clock and local SQLite."""

import asyncio
from unittest.mock import AsyncMock

import httpx
import pytest

from app.db import Base, make_engine
from app.market_data import aud_reference as worker
from app.market_data.aud_reference import AudRate, AudReference, KrakenPublicAudSource
from app.market_data.models import FeedError

T = 1798015542771


def test_timeout_schedule_and_reconfirmation(tmp_path, monkeypatch):
    clock = 0.0
    waits = []
    starts = []
    receipts = []
    errors = [
        httpx.ReadTimeout("startup"),
        None,
        httpx.ReadTimeout("isolated"),
        None,
        httpx.ReadTimeout("first"),
        httpx.ReadTimeout("persistent"),
        None,
        FeedError("limited", 180),
        None,
        httpx.ConnectTimeout("connect"),
        None,
        httpx.ReadTimeout("slow read"),
    ]

    class Source:
        async def fetch(self):
            nonlocal clock
            starts.append(clock)
            error = errors[len(starts) - 1]
            if error:
                clock += 29 if len(starts) == len(errors) else 10
                raise error
            return AudRate(4934591, T - 131, T + int(clock * 1000), "1.5382")

    engine = make_engine(f"sqlite:///{tmp_path / 'rest.db'}")
    Base.metadata.create_all(engine)
    service = AudReference(engine, Source(), True)
    audit = AsyncMock()
    monkeypatch.setattr(service, "_audit", audit)

    async def sleep(delay):
        nonlocal clock
        waits.append(delay)
        receipts.append(service.rate.received_ms if service.rate else None)
        if errors[len(starts) - 1]:
            assert service.state == "reconnecting"
            assert not service.snapshot([], T + int(clock * 1000))["trade_fresh"]
        else:
            # A new receipt of a five-minute-old trade cannot reset event time.
            assert service.snapshot([], T + int(clock * 1000))["trade_fresh"] is (
                clock * 1000 + 131 <= 300000
            )
        if len(waits) == len(errors):
            raise asyncio.CancelledError
        clock += delay

    monkeypatch.setattr(worker, "monotonic", lambda: clock)
    monkeypatch.setattr(asyncio, "sleep", sleep)
    try:
        with pytest.raises(asyncio.CancelledError):
            asyncio.run(service.run())
        assert waits == [30, 30, 20, 30, 20, 30, 30, 180, 30, 30, 30, 5]
        assert all(b - a >= 30 for a, b in zip(starts, starts[1:], strict=False))
        assert receipts[1] == receipts[2] and receipts[3] > receipts[2]
        assert service.state == "stopped"
        details = [c.args[1] for c in audit.await_args_list if c.args[0] == "aud_reference.retry"]
        assert [d["retry_seconds"] for d in details] == [30, 20, 20, 30, 180, 30, 5]
        assert details[1]["reason"] == "ReadTimeout"
    finally:
        engine.dispose()


@pytest.mark.parametrize(
    ("status", "retry", "delay"),
    [
        (429, "180", 180),
        (503, "Fri, 15 Jan 2027 08:07:00 GMT", 420),
        (403, "10", 300),
        (429, "bad header", 60),
    ],
)
def test_respect_backoff_before_reading_body(monkeypatch, status, retry, delay):
    from app.market_data import aud_venues

    class Stalled(httpx.AsyncByteStream):
        async def __aiter__(self):
            raise AssertionError("Error response body should not be read")
            yield b""

    def respond(request):
        return httpx.Response(status, headers={"Retry-After": retry}, stream=Stalled())

    monkeypatch.setattr(aud_venues.time, "time", lambda: 1800000000)
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(respond), base_url="https://example.test"
    )
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: client)
    with pytest.raises(FeedError) as caught:
        asyncio.run(KrakenPublicAudSource().fetch())
    assert caught.value.retry_after == delay


def test_reject_oversized_body(monkeypatch):
    transport = httpx.MockTransport(lambda _: httpx.Response(200, content=b"x" * 262145))
    client = httpx.AsyncClient(transport=transport, base_url="https://example.test")
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: client)
    with pytest.raises(FeedError, match="oversized_aud_response"):
        asyncio.run(KrakenPublicAudSource().fetch())


def test_valid_streamed_response_keeps_trade_time_and_price(monkeypatch):
    def respond(request):
        assert request.method == "GET" and request.url.path == "/0/public/Trades"
        assert dict(request.url.params) == {"pair": "USDTAUD", "count": "10"}
        return httpx.Response(
            200,
            content=b'{"error":[],"result":{"USDTAUD":[["1.5382","1",1798015542.640,"b","m","",4934591]]}}',
        )

    client = httpx.AsyncClient(
        transport=httpx.MockTransport(respond), base_url="https://example.test"
    )
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: client)
    monkeypatch.setattr(worker, "now_ms", lambda: T)
    result = asyncio.run(KrakenPublicAudSource().fetch())
    assert result == AudRate(4934591, T - 131, T, "1.5382")
