"""Read-only, local display. Browsing cannot advance accounts or control a worker."""

from pathlib import Path

from starlette.datastructures import Headers
from starlette.responses import JSONResponse, Response
from starlette.types import Scope

from app.access import ReadAccess
from app.forward.inputs import Row
from app.market_data.source import now_ms
from app.observer.web import HOST, ORIGIN, Display


class Dashboard(Display):
    def __init__(self) -> None:
        self.access = ReadAccess()
        self.current: Row | None = None
        root = Path(__file__).parent
        self.assets = {
            "/": ((root/"index.html").read_bytes(), "text/html"),
            "/forward.css": ((root/"forward.css").read_bytes(), "text/css"),
            "/forward.js": ((root/"forward.js").read_bytes(), "text/javascript"),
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
        if path != "/api/forward":
            return Response(status_code=404)
        if not self.access.accepts(headers):
            return Response(status_code=401)
        now = now_ms()
        if not self.current or not 0 <= now-self.current["at_ms"] <= 6000:
            return Response(status_code=503)
        return JSONResponse(dict(self.current, now_ms=now))
