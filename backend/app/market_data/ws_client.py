"""Cancellation-safe HTTP CONNECT for the locked websockets 16.1.1 client."""

import asyncio
import ssl

from websockets.asyncio.client import ClientConnection, HTTPProxyConnection
from websockets.asyncio.client import connect as WebSocketClient
from websockets.proxy import get_proxy, parse_proxy
from websockets.uri import parse_uri


class Tunnel(HTTPProxyConnection):
    """Late callbacks must never settle an already completed response twice."""

    def run_parser(self) -> None:
        if not self.response.done():
            super().run_parser()

    def connection_lost(self, exc: Exception | None) -> None:
        if not self.response.done():
            self.response.set_exception(exc or EOFError("proxy closed during CONNECT"))


class connect(WebSocketClient):
    """Keep normal proxy discovery, redirects and opening deadline for public feeds."""

    async def create_connection(self) -> ClientConnection:
        uri = parse_uri(self.uri)
        address = get_proxy(uri) if self.proxy is True else self.proxy
        if not address or not uri.secure:
            return await super().create_connection()
        proxy = parse_proxy(address)
        if proxy.scheme not in {"http", "https"}:
            return await super().create_connection()
        # Only the default verified TLS configuration is used by these four adapters.
        if self.connection_kwargs:
            raise ValueError("unsupported tunnel options")
        loop = asyncio.get_running_loop()
        transport, tunnel = await loop.create_connection(
            lambda: Tunnel(uri, proxy, self.user_agent_header),
            proxy.host, proxy.port, ssl=proxy.scheme == "https",
        )
        try:
            await tunnel.response
            connection = self.protocol_factory(uri)
            transport.set_protocol(connection)
            secure = await loop.start_tls(
                transport, connection, ssl.create_default_context(), server_hostname=uri.host
            )
            if secure is None:
                raise ConnectionError("proxy closed during TLS setup")
            connection.connection_made(secure)
            return connection
        except BaseException:
            # CancelledError isn't an Exception. Abort even during task shutdown.
            transport.abort()
            raise
