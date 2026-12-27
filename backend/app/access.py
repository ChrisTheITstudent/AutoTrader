"""Ephemeral, read-only access to one local diagnostics process."""

import math
import secrets
import time
from hashlib import sha256

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

_LIFETIME = 3600
_LOCAL = ("127.0.0.1", "localhost")
_HOSTS = {f"{host}{port}" for host in _LOCAL for port in ("", ":5173", ":8000")}
_ORIGINS = {f"http://{host}:{port}" for host in _LOCAL for port in (5173, 8000)}


class ReadAccess:
    """The process holds a verifier. Codes never come from requests or configuration."""

    def __init__(self) -> None:
        self._digest: bytes | None = None
        self._start = 0.0
        self._wall = 0.0

    def issue(self) -> str:
        code = secrets.token_urlsafe(32)
        self._start = time.monotonic()
        self._wall = time.time()
        self._digest = sha256(f"Bearer {code}".encode("ascii")).digest()
        return code

    def revoke(self) -> None:
        self._digest = None

    def remaining(self) -> int:
        if self._digest is None:
            return 0
        # Account for sleep on platforms whose monotonic clock pauses during suspend.
        elapsed = max(time.monotonic() - self._start, time.time() - self._wall)
        if elapsed >= _LIFETIME or elapsed < 0:
            self.revoke()
            return 0
        return math.ceil(_LIFETIME - elapsed)

    def accepts(self, headers: Headers) -> bool:
        values = headers.getlist("authorization")
        if len(values) != 1 or len(values[0]) != 50 or self.remaining() == 0:
            return False
        digest = self._digest
        return digest is not None and secrets.compare_digest(
            digest, sha256(values[0].encode("latin-1")).digest()
        )


class LocalReads:
    """Protect every HTTP route apart from the fixed, minimal liveness probe."""

    def __init__(self, app: ASGIApp, access: ReadAccess) -> None:
        self.app = app
        self.access = access

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def private(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["cache-control"] = "no-store"
                headers["referrer-policy"] = "no-referrer"
                headers["x-content-type-options"] = "nosniff"
                headers["content-security-policy"] = "default-src 'none'; frame-ancestors 'none'"
            await send(message)

        headers = Headers(scope=scope)
        hosts, origins = headers.getlist("host"), headers.getlist("origin")
        if (len(hosts) != 1 or hosts[0].lower() not in _HOSTS
                or len(origins) > 1 or (origins and origins[0] not in _ORIGINS)
                or headers.get("sec-fetch-site") == "cross-site"):
            await JSONResponse({"detail": "Local access only"}, 403)(scope, receive, private)
            return
        probe = scope["method"] == "GET" and scope["path"] == "/api/health"
        if not probe and not self.access.accepts(headers):
            await JSONResponse(
                {"detail": "Local access required"}, 401, headers={"WWW-Authenticate": "Bearer"}
            )(scope, receive, private)
            return
        await self.app(scope, receive, private)
