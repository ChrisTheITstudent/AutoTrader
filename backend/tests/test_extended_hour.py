"""Exercise orchestration without external requests or real time delays."""

import json
import subprocess
from types import SimpleNamespace

import httpx
import pytest

from scripts import extended_hour as hour

SHA = "a" * 40
ROUTES = {
    "btc_markets_product": hour.BTC_BASE,
    "btc_markets_trades": hour.BTC_BASE + "/USDT-AUD/trades?limit=10",
    "coinjar_product": hour.CJ_MARKET,
    "coinjar_trades": hour.CJ_TRADES,
}


def response(url):
    stamp = "2026-01-01T00:00:00Z"
    return {
        hour.BTC_BASE: [dict(marketId="USDT-AUD", baseAssetName="USDT",
                             quoteAssetName="AUD", status="Online")],
        ROUTES["btc_markets_trades"]: [dict(id="1", price="1.50", amount="2", timestamp=stamp)],
        hour.CJ_MARKET: dict(id="USDT-AUD", name="USDT/AUD", base_currency={"iso_code": "USDT"},
                             counter_currency={"iso_code": "AUD"}),
        hour.CJ_TRADES: [dict(tid=2, price="1.50", size="2", timestamp=stamp)],
    }[url]


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    monkeypatch.setattr(hour, "ROOT", tmp_path)
    monkeypatch.setenv("AUTOTRADER_MODE", "ignored")
    monkeypatch.setenv("PYTHONPATH", "ignored")
    calls = []
    monkeypatch.setattr(hour, "verify_checkout", calls.append)
    return tmp_path / "logs", calls


def test_fixed_commands_and_recheck(checkout, monkeypatch):
    folder, calls = checkout

    async def fetch(client, url):
        assert not client.follow_redirects
        calls.append(url)
        return response(url)

    def collect(cmd, **kwargs):
        assert cmd[5:] == ["scripts.market_data_soak", "--seconds", "3600",
                           "--warmup-seconds", "60", "--journal", "--shadow-journal"]
        env = kwargs["env"]
        assert "PYTHONPATH" not in env and "AUTOTRADER_MODE" not in env
        assert env["AUTOTRADER_DEPTH_SAMPLE_MS"] == "250"
        assert kwargs["timeout"] == 4200
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(hour, "fetch", fetch)
    monkeypatch.setattr(subprocess, "run", collect)
    monkeypatch.setattr(hour, "review", lambda f, c: {"passed": f == folder and c == 0})
    assert hour.run(SHA) == 0
    assert calls == [SHA, *ROUTES.values(), SHA]
    assert (folder / "market.exit").read_text() == "0"
    assert json.loads((folder / "hour-summary.json").read_bytes())["passed"] is True
    with pytest.raises(FileExistsError):
        hour.run(SHA)


@pytest.mark.parametrize("label", ROUTES)
@pytest.mark.parametrize("fault", ["connection", "timeout", "invalid"])
def test_blocked_or_invalid_route_stops_before_collection(
    checkout, monkeypatch, capsys, label, fault
):
    folder, calls = checkout

    async def fetch(client, url):
        calls.append(url)
        if url == ROUTES[label]:
            if fault == "connection":
                raise httpx.ConnectError("private address")
            if fault == "timeout":
                raise TimeoutError("private timeout")
            return {"private": "malformed response"}
        return response(url)

    monkeypatch.setattr(hour, "fetch", fetch)
    monkeypatch.setattr(hour, "collect", lambda _: pytest.fail("unexpected collection"))
    assert hour.run(SHA) == 1
    assert calls == [SHA, *list(ROUTES.values())[:list(ROUTES).index(label) + 1]]
    text = (folder / "hour-summary.json").read_text()
    result = json.loads(text)
    assert result["failed_check"] == label and result["stage"] == "preflight"
    assert result["passed"] is False and "evidence" not in result
    assert not (folder / "market.exit").exists()
    assert "private" not in text + capsys.readouterr().out


@pytest.mark.parametrize("stage", ["preflight", "collection", "review", "revision"])
def test_failure_keeps_diagnostics_private(checkout, monkeypatch, stage):
    folder, calls = checkout

    async def check():
        if stage == "preflight":
            raise httpx.ConnectError("private")

    def collect(_):
        assert stage != "preflight"
        if stage == "collection":
            raise subprocess.TimeoutExpired("private", 4200)
        return 0

    def review(*args):
        if stage == "review":
            raise ValueError("private")
        return {"passed": True}

    def verify(commit):
        if calls and stage == "revision":
            raise ValueError("private")
        calls.append(commit)

    monkeypatch.setattr(hour, "verify_checkout", verify)
    monkeypatch.setattr(hour, "preflight", check)
    monkeypatch.setattr(hour, "collect", collect)
    monkeypatch.setattr(hour, "review", review)
    assert hour.run(SHA) == 1
    text = (folder / "hour-summary.json").read_text()
    result = json.loads(text)
    assert not result["passed"] and result["stage"] == stage
    assert "private" not in text and "evidence" not in result
