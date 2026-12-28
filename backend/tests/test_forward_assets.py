"""Static presentation boundaries for the read-only forward dashboard."""

import re
from html.parser import HTMLParser
from pathlib import Path

ASSETS = Path(__file__).parents[1] / "app" / "forward"


class _Layout(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.ids: set[str] = set()
        self.links: list[str] = []
        self.tabs: set[str] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        assert tag not in {"form", "iframe", "object", "base", "style"}
        settings = dict(attrs)
        if tag == "script":
            assert settings.get("src") == "/forward.js"
        if settings.get("id") == "code":
            assert settings.get("type") == "password" and settings.get("autocomplete") == "off"
        for name, value in attrs:
            assert not name.startswith("on") and name != "style"
            if name == "id":
                assert value and value not in self.ids
                self.ids.add(value)
            if name in {"href", "src"}:
                assert value
                self.links.append(value)
            if name == "data-tab":
                assert value
                self.tabs.add(value)


def test_only_local_assets_and_named_controls() -> None:
    layout = _Layout()
    layout.feed((ASSETS / "index.html").read_text("utf-8"))
    layout.close()
    assert sorted(layout.links) == ["/forward.css", "/forward.js"]
    assert {"access", "code", "lock", "tracker", "dashboard"} <= layout.ids
    assert layout.tabs == {"trades", "decisions", "comparison", "markets", "models"}
    js = (ASSETS / "forward.js").read_text("utf-8")
    assert set(re.findall(r'(?:byId|put)\("([A-Za-z]+)"', js)) <= layout.ids
    css = (ASSETS / "forward.css").read_text("utf-8")
    assert not re.search(r"@import|url\s*\(", css, re.I)


def test_session_code_stays_in_memory_and_on_one_read_route() -> None:
    js = (ASSETS / "forward.js").read_text("utf-8")
    assert js.count("fetch(") == 1 and 'fetch("/api/forward"' in js
    assert 'mode:"same-origin"' in js and 'redirect:"error"' in js and 'cache:"no-store"' in js
    for api in ("localStorage", "sessionStorage", "document.cookie", "indexedDB", "innerHTML",
                "outerHTML", "WebSocket", "sendBeacon", "XMLHttpRequest", "eval("):
        assert api not in js
