"""Check the portable comparison report without requiring a browser installation."""

import base64
import hashlib
import json
import re
from html.parser import HTMLParser
from pathlib import Path

from app.horizons.learning import HORIZONS
from app.horizons.strategies import NAMES

HTML = (Path(__file__).parents[1] / "app/horizons/report.html").read_text(encoding="utf-8")


class Layout(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = set()
        self.metrics = set()
        self.sources = {}
        self.active = None
        self.policy = None

    def handle_starttag(self, tag, attrs):
        assert tag not in {"form", "iframe", "object", "base", "link", "img"}
        fields = dict(attrs)
        for key in fields:
            assert not key.startswith("on")
            assert key not in {"style", "href", "src", "srcset", "action"}
        if "id" in fields:
            assert fields["id"] not in self.ids
            self.ids.add(fields["id"])
        if tag == "meta" and "http-equiv" in fields:
            assert fields["http-equiv"] == "Content-Security-Policy"
            assert self.policy is None and not self.sources
            self.policy = fields["content"]
        if tag in {"script", "style"}:
            self.active = fields.get("id", tag)
            if self.active == "results":
                assert fields["type"] == "application/json"
            assert self.active not in self.sources
            self.sources[self.active] = ""
        if tag == "option":
            self.metrics.add(fields["value"])

    def handle_data(self, data):
        if self.active:
            self.sources[self.active] += data

    def handle_endtag(self, tag):
        if tag in {"script", "style"}:
            self.active = None


def layout():
    page = Layout()
    page.feed(HTML)
    page.close()
    return page


def test_only_pinned_code_and_style_can_run_without_any_external_resources():
    page = layout()
    assert page.sources.keys() == {"results", "script", "style"}
    assert page.sources["results"] == "__REPORT_JSON__" and HTML.count("__REPORT_JSON__") == 1
    required = {"default-src 'none'", "base-uri 'none'", "form-action 'none'"}
    for tag in ("script", "style"):
        digest = hashlib.sha256(page.sources[tag].encode()).digest()
        required.add(f"{tag}-src 'sha256-{base64.b64encode(digest).decode()}'")
    assert set(page.policy.split("; ")) == required
    assert not re.search(r"@import|url\s*\(", page.sources["style"], re.I)
    for api in ("fetch(", "XMLHttpRequest", "WebSocket", "sendBeacon", "eval(", "innerHTML",
                "outerHTML", "document.write", "localStorage", "sessionStorage", "indexedDB",
                "document.cookie"):
        assert api not in page.sources["script"]


def test_report_has_the_same_horizons_and_policies_as_the_backend():
    page = layout()
    script = page.sources["script"]
    assert set(re.findall(r'\$\("(\w+)"\)', script)) <= page.ids
    assert {"matrix", "baseline", "stress", "forecast", "controls", "detail"} <= page.ids
    assert {"net_aud", "fees_aud", "drawdown_pct", "triggers", "loss_breaches"} <= page.metrics
    for key, expected in (("durations", HORIZONS), ("keys", NAMES), ("names", NAMES.values())):
        declaration = re.search(rf"const {key} = (\[.*?\]);", script)
        assert declaration and json.loads(declaration[1]) == list(expected)
