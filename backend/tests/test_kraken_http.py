"""Offline lifecycle and isolation checks for public-only Kraken transports."""

import asyncio
from pathlib import Path

import httpx
import pytest

from app import main
from app.config import Settings
from app.db import Base, make_engine
from app.market_data.aud_reference import KrakenPublicAudSource
from app.market_data.kraken_reference import KrakenPublicPriceSource
from app.market_data.models import FeedError


@pytest.fixture
def clients(monkeypatch):
    original = httpx.AsyncClient
    opened = []
    calls = []

    def respond(request):
        calls.append(request)
        assert request.method == "GET" and request.url.host == "api.kraken.com"
        assert request.url.scheme == "https"
        assert "cookie" not in request.headers and "authorization" not in request.headers
        assert request.url.path == "/0/public/Trades"
        pair = request.url.params["pair"]
        assert pair in {"XBTUSDT", "ETHUSDT", "USDTAUD"}
        rows = [["1.5382", "1", 1700000000, "b", "m", "", 4934591]]
        result = {pair: rows}
        if pair != "USDTAUD":
            result["last"] = "4934591"
        return httpx.Response(
            200, json={"error": [], "result": result}, headers={"Set-Cookie": "example=1; Path=/"}
        )

    def make(**kwargs):
        assert kwargs["timeout"] == 10 and kwargs["follow_redirects"] is False
        assert kwargs.get("verify", True) is True
        assert kwargs["limits"] == httpx.Limits(
            max_connections=4, max_keepalive_connections=2, keepalive_expiry=45
        )
        client = original(**kwargs, transport=httpx.MockTransport(respond))
        opened.append(client)
        return client

    monkeypatch.setattr(httpx, "AsyncClient", make)
    return opened, calls


def test_public_sources_share_only_their_own_transports(clients):
    opened, calls = clients
    aud, price = KrakenPublicAudSource(), KrakenPublicPriceSource()

    async def exercise():
        async with aud.lifespan(), price.lifespan():
            with pytest.raises(RuntimeError, match="already open"):
                async with aud.lifespan():
                    pytest.fail("opened the same session twice")
            for _ in range(3):
                rate, btc, eth = await asyncio.gather(
                    aud.fetch(), price.fetch("BTCUSDT"), price.fetch("ETHUSDT")
                )
                assert rate.trade_id == 4934591
                assert (btc.symbol, eth.symbol) == ("BTCUSDT", "ETHUSDT")
            assert len(opened) == 2 and len(calls) == 9
            assert all(not c.is_closed and not c.cookies for c in opened)
        assert all(c.is_closed for c in opened)
        # Standalone calls own a short-lived client even after a prior lifespan.
        await aud.fetch()
        assert len(opened) == 3 and opened[-1].is_closed

    asyncio.run(exercise())


@pytest.mark.parametrize("failure", [httpx.ReadTimeout, httpx.RemoteProtocolError])
def test_bad_reply_and_transport_failure_keep_backoff_and_recovery(monkeypatch, failure):
    attempts = 0

    def respond(request):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(429, headers={"Retry-After": "180"})
        if attempts == 2:
            raise failure("offline test")
        return httpx.Response(200, json={"error": [], "result": {
            "USDTAUD": [["1.5382", "1", 1700000000, "b", "m", "", 4934591]],
        }})

    client = httpx.AsyncClient(
        base_url="https://api.kraken.com", transport=httpx.MockTransport(respond)
    )
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: client)

    async def exercise():
        source = KrakenPublicAudSource()
        async with source.lifespan():
            with pytest.raises(FeedError) as exc:
                await source.fetch()
            assert exc.value.retry_after == 180 and attempts == 1
            with pytest.raises(failure):
                await source.fetch()
            assert attempts == 2
            assert (await source.fetch()).trade_id == 4934591
            assert attempts == 3
        assert client.is_closed

    asyncio.run(exercise())


@pytest.mark.parametrize("aud,prices", [(False, False), (True, False), (False, True), (True, True)])
def test_app_closes_clients_after_workers(tmp_path: Path, clients, monkeypatch, aud, prices):
    opened, calls = clients
    url = f"sqlite:///{tmp_path / 'kraken.db'}"
    engine = make_engine(url)
    Base.metadata.create_all(engine)
    engine.dispose()
    settings = Settings(
        database_url=url, market_data_enabled=True, micro_data_enabled=True,
        aud_reference_enabled=aud, redundant_reference_enabled=prices,
    )
    stopped = []

    async def idle(self):
        try:
            await asyncio.Event().wait()
        finally:
            stopped.append(sum(not item.is_closed for item in opened) == int(aud) + int(prices))

    for cls in (main.MarketFeed, main.MicroFeed, main.AudReference, main.RedundantReferenceFeed):
        monkeypatch.setattr(cls, "run", idle)
    app = main.create_app(settings)

    async def session():
        async with app.router.lifespan_context(app):
            await asyncio.sleep(0)
            assert sum(not item.is_closed for item in opened) == int(aud) + int(prices)
        assert all(item.is_closed for item in opened)

    asyncio.run(session())
    asyncio.run(session())
    assert len(opened) == 2 * (int(aud) + int(prices))
    assert not calls and len(stopped) == 4 + len(opened) and all(stopped)


def test_shutdown_after_worker_failure_drains_siblings(tmp_path, clients, monkeypatch):
    opened, _ = clients
    url = f"sqlite:///{tmp_path / 'cleanup.db'}"
    engine = make_engine(url)
    Base.metadata.create_all(engine)
    engine.dispose()
    stopped = []

    async def fail(self):
        raise RuntimeError("offline failure")

    async def drain(self):
        try:
            await asyncio.Event().wait()
        finally:
            await asyncio.sleep(0)
            stopped.append(not opened[0].is_closed)

    monkeypatch.setattr(main.MarketFeed, "run", fail)
    monkeypatch.setattr(main.AudReference, "run", drain)
    app = main.create_app(Settings(
        database_url=url, market_data_enabled=True, aud_reference_enabled=True,
    ))

    async def exercise():
        async with app.router.lifespan_context(app):
            await asyncio.sleep(0)

    with pytest.raises(RuntimeError, match="offline failure"):
        asyncio.run(exercise())
    assert stopped == [True] and opened[0].is_closed
