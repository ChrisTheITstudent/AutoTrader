"""Lifespan-scoped, cookie-free clients for fixed Kraken public endpoints."""

from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager, nullcontext
from http.cookiejar import CookieJar, DefaultCookiePolicy

import httpx


def _public_client() -> httpx.AsyncClient:
    # Retain the transport between polls, never a provider session cookie.
    return httpx.AsyncClient(
        base_url="https://api.kraken.com",
        timeout=10,
        follow_redirects=False,
        # Allow idle sockets to survive the 30-second polling interval.
        limits=httpx.Limits(max_connections=4, max_keepalive_connections=2, keepalive_expiry=45),
        cookies=CookieJar(policy=DefaultCookiePolicy(allowed_domains=())),
    )


class KrakenPublicHTTP:
    def __init__(self) -> None:
        self._shared: httpx.AsyncClient | None = None

    @asynccontextmanager
    async def lifespan(self) -> AsyncIterator[None]:
        if self._shared is not None:
            raise RuntimeError("Kraken public client already open")
        async with _public_client() as client:
            self._shared = client
            try:
                yield
            finally:
                self._shared = None

    def client(self) -> AbstractAsyncContextManager[httpx.AsyncClient]:
        # Standalone diagnostics own their client. App workers borrow one scoped to
        # the same event loop, closed by the lifespan after all workers stop.
        if self._shared is None:
            return _public_client()
        return nullcontext(self._shared)
