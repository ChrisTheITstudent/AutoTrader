"""One authenticated local data route. The three fixed assets contain no private data."""

from pathlib import Path

from starlette.datastructures import Headers
from starlette.responses import JSONResponse, Response
from starlette.types import Receive, Scope, Send

from app.access import ReadAccess
from app.market_data.source import now_ms
from app.observer.session import Session

HOST = "127.0.0.1:8765"
ORIGIN = f"http://{HOST}"
_HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
        "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    ),
}


class Display:
    def __init__(self, access: ReadAccess) -> None:
        self.access = access
        self.session: Session | None = None
        root = Path(__file__).parent
        self.assets = {
            "/": ((root / "index.html").read_bytes(), "text/html"),
            "/observer.css": ((root / "observer.css").read_bytes(), "text/css"),
            "/observer.js": ((root / "observer.js").read_bytes(), "text/javascript"),
        }

    def read(self, scope: Scope) -> Response:
        headers = Headers(scope=scope)
        path = scope["path"]
        if (headers.getlist("host") != [HOST] or headers.getlist("origin") not in ([], [ORIGIN])
                or headers.get("sec-fetch-site") not in (None, "same-origin", "none")
                or scope["method"] != "GET" or scope["query_string"]):
            return Response(status_code=403)
        if path in self.assets:
            data, mime = self.assets[path]
            return Response(data, media_type=mime)
        if path != "/api/observation":
            return Response(status_code=404)
        if not self.access.accepts(headers):
            return Response(status_code=401)
        if self.session is None:
            return Response(status_code=503)
        return JSONResponse(self.session.view(now_ms()))

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        if scope["type"] != "http":
            return
        response = self.read(scope)
        response.headers.update(_HEADERS)
        await response(scope, receive, send)
