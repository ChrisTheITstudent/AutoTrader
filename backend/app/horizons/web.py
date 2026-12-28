"""Serve a projection of the last verified record. Never call advance on a browser request."""

from pathlib import Path

from starlette.datastructures import Headers
from starlette.responses import JSONResponse, Response
from starlette.types import Scope

from app.access import ReadAccess
from app.horizons.lab import PROFILES, Lab
from app.horizons.reader import Publishing
from app.market_data.source import now_ms
from app.observer.web import Display
from app.watch_replay.comparison import ACCOUNTS

ADDRESS = ("127.0.0.1", 8766)
HOST = f"{ADDRESS[0]}:{ADDRESS[1]}"
ORIGIN = "http://"+HOST
ROUTES = {f"/api/lab/{p}/{a}": (p, a) for p in PROFILES for a in ACCOUNTS}


class Viewer(Display):
    def __init__(self, lab: Lab):
        self.lab = lab
        self.access = ReadAccess()
        root = Path(__file__).parent
        self.assets = {
            "/": ((root/"index.html").read_bytes(), "text/html"),
            "/lab.js": ((root/"lab.js").read_bytes(), "text/javascript"),
            "/lab.css": ((root/"lab.css").read_bytes(), "text/css"),
        }

    def read(self, scope: Scope) -> Response:
        headers = Headers(scope=scope)
        path = scope["path"]
        if (scope["method"] != "GET" or scope["query_string"]
                or headers.getlist("host") != [HOST]
                or headers.getlist("origin") not in ([], [ORIGIN])
                or headers.getlist("sec-fetch-site") not in ([], ["same-origin"], ["none"])):
            return Response(status_code=403)
        if path in self.assets:
            data, mime = self.assets[path]
            return Response(data, media_type=mime)
        if path not in ROUTES:
            return Response(status_code=404)
        if not self.access.accepts(headers):
            return Response(status_code=401)
        if not self.lab.ready:
            return Response(status_code=503)
        try:
            return JSONResponse(self.lab.snapshot(*ROUTES[path], now_ms()))
        except Publishing:
            return Response(status_code=503)
        except Exception:
            self.access.revoke()
            self.lab.reader.failed = True
            return Response(status_code=503)
