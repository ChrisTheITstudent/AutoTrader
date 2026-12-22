"""Exercise cancelled CONNECT and late responses without external traffic."""

import asyncio
from unittest.mock import AsyncMock, Mock

import pytest
from websockets.exceptions import InvalidProxyStatus
from websockets.proxy import parse_proxy
from websockets.uri import parse_uri

from app.market_data.ws_client import Tunnel, connect

URL = "wss://feed.invalid/v2"
PROXY = "http://proxy.invalid:8080"
OK = b"HTTP/1.1 200 Connection established\r\n\r\n"


def test_tunnel_settles_once():
    async def exercise():
        def tunnel():
            return Tunnel(parse_uri(URL), parse_proxy(PROXY), None)

        accepted = tunnel()
        accepted.data_received(OK)
        accepted.connection_lost(ConnectionResetError())
        assert (await accepted.response).status_code == 200
        rejected = tunnel()
        rejected.data_received(b"HTTP/1.1 407 Proxy Authentication Required\r\n\r\n")
        with pytest.raises(InvalidProxyStatus):
            await rejected.response
        lost = tunnel()
        lost.connection_lost(None)
        with pytest.raises(EOFError):
            await lost.response

    asyncio.run(exercise())


@pytest.mark.parametrize("cancel", [False, True])
def test_pending_proxy_aborted(monkeypatch, cancel):
    async def exercise():
        loop = asyncio.get_running_loop()
        transport = Mock()
        started = asyncio.Event()
        tunnels = []

        async def opening(factory, host, port, ssl):
            assert (host, port, ssl) == ("proxy.invalid", 8080, False)
            tunnels.append(factory())
            started.set()
            return transport, tunnels[0]

        monkeypatch.setattr(loop, "create_connection", opening)
        monkeypatch.setattr(loop, "start_tls", AsyncMock())
        client = connect(URL, proxy=PROXY, open_timeout=1 if cancel else 0.05)
        task = asyncio.ensure_future(client)
        await asyncio.wait_for(started.wait(), 2)
        if cancel:
            task.cancel()
        with pytest.raises(asyncio.CancelledError if cancel else TimeoutError):
            await task
        transport.abort.assert_called_once()
        tunnel = tunnels[0]
        assert tunnel.response.cancelled()
        tunnel.data_received(OK)
        tunnel.connection_lost(ConnectionResetError())
        tunnel.eof_received()
        loop.start_tls.assert_not_called()

    asyncio.run(exercise())


@pytest.mark.parametrize("scheme", ["http", "https"])
def test_tunnel_verifies_destination_and_aborts_failed_tls(monkeypatch, scheme):
    import ssl

    async def exercise():
        loop = asyncio.get_running_loop()
        transport = Mock()

        async def opening(factory, host, port, ssl):
            assert ssl == (scheme == "https")
            tunnel = factory()
            tunnel.data_received(OK)
            return transport, tunnel

        async def handshake(raw, connection, context, server_hostname):
            assert raw is transport
            assert server_hostname == "feed.invalid"
            assert context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED
            raise ssl.SSLCertVerificationError()

        monkeypatch.setattr(loop, "create_connection", opening)
        monkeypatch.setattr(loop, "start_tls", handshake)
        with pytest.raises(ssl.SSLCertVerificationError):
            await connect(URL, proxy=f"{scheme}://proxy.invalid:8080")
        transport.abort.assert_called_once()

    asyncio.run(exercise())
