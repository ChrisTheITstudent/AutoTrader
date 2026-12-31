"""Static presentation boundaries for the read-only horizon lab."""

import re
from html.parser import HTMLParser
from pathlib import Path

ASSETS = Path(__file__).parents[1] / "app" / "horizons"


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
            assert settings.get("src") == "/lab.js"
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
            if name == "data-view":
                assert value
                self.tabs.add(value)


def test_horizon_lab_controls_and_private_code():
    layout = _Layout()
    layout.feed((ASSETS / "index.html").read_text("utf-8"))
    layout.close()
    assert sorted(layout.links) == ["/lab.css", "/lab.js"]
    assert {"tracker", "access", "code", "lock", "account", "profile", "range", "forecast",
            "balance", "inspect", "seconds", "model", "symbol", "progress"} <= layout.ids
    assert layout.tabs == {"learning", "accounts", "strategies", "costs", "health"}
    js = (ASSETS / "lab.js").read_text("utf-8")
    generated = {"due", "screen", "routes", "charges", "turnover"}
    assert set(re.findall(r'(?:\$|set|stats|table|legend|plot)\("([A-Za-z]+)"', js)) <= (
        layout.ids | generated
    )
    css = (ASSETS / "lab.css").read_text("utf-8")
    assert not re.search(r"@import|url\s*\(", css, re.I)


def test_strategy_results_use_separate_verified_rows_and_show_loss_and_fee_information():
    html = (ASSETS / "index.html").read_text("utf-8")
    js = (ASSETS / "lab.js").read_text("utf-8")
    assert '<section id="strategies" aria-labelledby="strategyHeading" hidden>' in html
    assert "Do not deduct fees again" in html and "can cause a larger loss" in html
    assert '["accountControl","rangeControl","tracker"]' in js
    assert "checkStrategies(d);" in js and "row.id === research[i][0]" in js
    render = js.split("function strategies() {")[1].split("function costs() {")[0]
    assert "selectedAccount()" not in render and "data.accounts" not in render
    assert 'table("strategyResults"' in render and '$("strategyCards").replaceChildren' in render
    for field in ("budget_aud", "exit_floor_aud", "position_net_aud", "peak_aud", "exit_reason",
                  "worst_overrun_aud", "triggers", "loss_breaches", "fees_aud", "net_aud",
                  "horizon_s"):
        assert field in render


def test_lab_reads_only_fixed_origin_without_persisting_private_evidence():
    js = (ASSETS / "lab.js").read_text("utf-8")
    assert js.count("fetch(") == 1 and 'fetch("/api/lab/"+profile+"/"+id' in js
    assert 'mode:"same-origin"' in js and 'cache:"no-store"' in js and 'redirect:"error"' in js
    assert "127.0.0.1:8766" in js and "127.0.0.1:8765" not in js
    for api in ("localStorage", "sessionStorage", "document.cookie", "indexedDB", "innerHTML",
                "outerHTML", "WebSocket", "sendBeacon", "XMLHttpRequest", "eval("):
        assert api not in js
