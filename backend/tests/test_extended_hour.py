"""Exercise orchestration without external requests or real time delays."""

import json
import subprocess
from types import SimpleNamespace

import httpx
import pytest

from scripts import extended_hour as hour

SHA = "a" * 40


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
        if url == hour.BTC_BASE:
            return [dict(marketId="USDT-AUD", baseAssetName="USDT",
                         quoteAssetName="AUD", status="Online")]
        return [dict(id="1", price="1.50", amount="2", timestamp="2026-01-01T00:00:00Z")]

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
    assert calls == [SHA, hour.BTC_BASE, hour.BTC_BASE + "/USDT-AUD/trades?limit=10", SHA]
    assert (folder / "market.exit").read_text() == "0"
    assert json.loads((folder / "hour-summary.json").read_bytes())["passed"] is True
    with pytest.raises(FileExistsError):
        hour.run(SHA)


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
