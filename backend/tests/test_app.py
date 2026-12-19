from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.config import Settings
from app.main import create_app


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    url = f"sqlite:///{tmp_path / 'test.db'}"
    monkeypatch.setenv("AUTOTRADER_DATABASE_URL", url)
    monkeypatch.setenv("AUTOTRADER_MODE", "paper")
    monkeypatch.setenv("AUTOTRADER_MARKET_DATA_ENABLED", "false")
    monkeypatch.setenv("AUTOTRADER_MICRO_DATA_ENABLED", "false")
    monkeypatch.setenv("AUTOTRADER_STARTING_CAPITAL_AUD", "50.00")
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    command.upgrade(config, "head")
    with TestClient(create_app(Settings())) as test_client:
        yield test_client


def test_health(client: TestClient) -> None:
    assert client.get("/api/health").json() == {"status": "ok", "database": "ok"}


def test_status_is_paper_only(client: TestClient) -> None:
    status = client.get("/api/status").json()
    assert status["mode"] == "paper"
    assert status["starting_capital_aud"] == "50.00"
    assert status["capital_is_configured_not_funded"] is True
    assert status["live_execution_enabled"] is False
    assert status["paper_execution_enabled"] is False
    assert status["learning_enabled"] is False


def test_live_mode_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTOTRADER_MODE", "live")
    with pytest.raises(ValidationError):
        Settings()


@pytest.mark.parametrize("value", ["0", "-1", "1.001"])
def test_invalid_capital_rejected(value: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTOTRADER_STARTING_CAPITAL_AUD", value)
    with pytest.raises(ValidationError):
        Settings()


def test_startup_audit(client: TestClient) -> None:
    events = client.get("/api/audit?limit=1").json()
    assert len(events) == 1
    assert events[0]["event_type"] == "system.started"
    assert events[0]["details"] == {"mode": "paper", "live_execution": False}
    assert events[0]["occurred_at"].endswith("+00:00")


@pytest.mark.parametrize("limit", [0, 101])
def test_invalid_audit_limit(client: TestClient, limit: int) -> None:
    assert client.get(f"/api/audit?limit={limit}").status_code == 422


def test_no_order_submission_endpoint(client: TestClient) -> None:
    assert client.post("/api/orders", json={"side": "buy"}).status_code == 404


def test_missing_migration_fails_closed(tmp_path: Path) -> None:
    app = create_app(Settings(database_url=f"sqlite:///{tmp_path / 'empty.db'}"))
    with pytest.raises(Exception, match="audit_events"):
        with TestClient(app):
            pass


def test_market_data_disabled_and_empty_history(client: TestClient) -> None:
    feed = client.get("/api/market-data/status").json()
    assert feed["enabled"] is False
    assert feed["connected"] is False
    assert feed["state"] == "disabled"
    assert client.get("/api/market-data/candles?symbol=BTCUSDT").json() == []
    assert client.get("/api/market-data/candles?symbol=../orders").status_code == 422
    assert client.get("/api/market-data/candles?symbol=BTCUSDT&limit=1001").status_code == 422


def test_micro_disabled_and_read_only(client: TestClient) -> None:
    status = client.get("/api/market-data/micro/status").json()
    assert status["state"] == "disabled"
    assert status["enabled"] is False
    assert status["connected"] is False
    assert client.get("/api/market-data/micro/trades?symbol=BTCUSDT").json() == []
    assert client.get("/api/market-data/micro/quotes?symbol=BTCUSDT").json() == []
    assert client.get("/api/market-data/micro/trades?symbol=BTCUSDT&limit=1001").status_code == 422
    assert client.get("/api/market-data/micro/other?symbol=BTCUSDT").status_code == 422
    assert client.post("/api/market-data/micro/trades?symbol=BTCUSDT", json={}).status_code == 405
