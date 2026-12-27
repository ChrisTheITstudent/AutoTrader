"""Offline diagnostics and application lifecycle. Only synthetic SQLite fixtures."""

import os
import re
import sqlite3
from datetime import datetime
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import access, local
from app.config import Settings
from app.db import Base, make_engine
from app.main import create_app, require_practice

_ENDPOINT = "/api/diagnostics?symbol=BTCUSDT"
_LOCAL = "http://127.0.0.1:5173"


@pytest.fixture
def practice(tmp_path, monkeypatch):
    for name in list(os.environ):
        if name.upper().startswith("AUTOTRADER_"):
            monkeypatch.delenv(name)
    path = tmp_path / "sandbox.db"
    settings = Settings(database_url=f"sqlite:///{path}")
    engine = make_engine(settings.database_url)
    try:
        Base.metadata.create_all(engine)
    finally:
        engine.dispose()
    guard = access.ReadAccess()
    return create_app(settings, access=guard), guard, path


def auth(code):
    return {"Authorization": f"Bearer {code}"}


def test_every_route_excluding_minimal_health_is_private(practice):
    app, guard, _ = practice
    with TestClient(app, base_url=_LOCAL) as client:
        assert client.get("/api/health").json() == {"status": "ok", "database": "ok"}
        assert client.get("/api/audit").status_code == 401
        code = guard.issue()
        assert re.fullmatch(r"[A-Za-z0-9_-]{43}", code)
        for path in [r.path for r in app.routes if r.path != "/api/health"] + [
            "/docs", "/openapi.json", "/api/status/", "/api/unknown",
        ]:
            response = client.get(path)
            assert response.status_code == 401
            assert response.headers["cache-control"] == "no-store"
            assert response.headers["www-authenticate"] == "Bearer"
        assert client.post("/api/health").status_code == 401
        assert client.get("/docs", headers=auth(code)).status_code == 404
        assert client.post("/api/orders", headers=auth(code)).status_code == 404
        assert client.get("/api/status", headers=auth(code)).status_code == 200
    assert guard.remaining() == 0


def test_only_one_header_accepted_and_no_reflection(practice, caplog):
    app, guard, _ = practice
    with TestClient(app, base_url=_LOCAL) as client:
        code = guard.issue()
        data = auth(code)
        wrong = guard.issue()
        for headers in (data, {"authorization": wrong}, list(auth(wrong).items()) * 2):
            response = client.get(_ENDPOINT, headers=headers)
            assert response.status_code == 401
            assert wrong not in response.text and code not in response.text
        assert client.get("/api/status", headers={"Cookie": f"session={wrong}"}).status_code == 401
        response = client.get(_ENDPOINT, headers=auth(wrong))
        assert response.status_code == 200 and wrong not in str(response.headers)
        assert wrong not in response.text and code not in response.text
        assert wrong not in caplog.text and code not in caplog.text
        # No raw validation detail in responses.
        response = client.get("/api/diagnostics?symbol=discard-this", headers=auth(wrong))
        assert response.status_code == 422 and "discard-this" not in response.text
        assert client.get("/api/status?token=discard-this").status_code == 401
        guard.revoke()
        assert client.get(_ENDPOINT, headers=auth(wrong)).status_code == 401


@pytest.mark.parametrize("headers", [
    {"Host": "external.invalid"}, {"Origin": "https://external.invalid"},
    {"Origin": "null"}, {"Sec-Fetch-Site": "cross-site"}, {"Host": "localhost:9090"},
])
def test_local_boundary(practice, headers):
    app, guard, _ = practice
    with TestClient(app, base_url=_LOCAL) as client:
        response = client.get(_ENDPOINT, headers={**auth(guard.issue()), **headers})
        assert response.status_code == 403 and "access-control-allow-origin" not in response.headers


@pytest.mark.parametrize("clock", ["wall", "steady"])
def test_access_expires_after_one_hour_including_suspend(practice, monkeypatch, clock):
    app, guard, _ = practice
    t = {"wall": 0, "steady": 0}
    monkeypatch.setattr(access, "time", SimpleNamespace(
        monotonic=lambda: t["steady"], time=lambda: t["wall"]
    ))
    with TestClient(app, base_url=_LOCAL) as client:
        headers = auth(guard.issue())
        t[clock] = 3599.1
        assert client.get(_ENDPOINT, headers=headers).json()["monitor"]["expires_in_seconds"] == 1
        t[clock] = 3600
        assert client.get(_ENDPOINT, headers=headers).status_code == 401
        t[clock] = 0
        assert client.get(_ENDPOINT, headers=headers).status_code == 401


def test_health_is_not_a_verified_snapshot_and_no_cached_result(practice):
    app, guard, path = practice
    with TestClient(app, base_url=_LOCAL) as client:
        headers = auth(guard.issue())
        for symbol in ("BTCUSDT", "ETHUSDT"):
            response = client.get("/api/diagnostics", params={"symbol": symbol}, headers=headers)
            assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
            data = response.json()
            assert data["monitor"]["events"] == 1 and data["monitor"]["workers"] == 0
            assert datetime.fromisoformat(data["monitor"]["checked_at"]).tzinfo
            assert data["status"]["starting_capital_aud"] == "50.00"
            assert data["coverage"]["symbol"] == symbol
            assert data["candles"] == [] and data["coverage"]["missing_candles"] == 240
        with sqlite3.connect(path) as db:
            db.execute("UPDATE audit_events SET event_type='synthetic.damage'")
        assert client.get("/api/health").status_code == 200
        for url in ("/api/audit", _ENDPOINT):
            refusal = client.get(url, headers=headers)
            assert refusal.status_code == 503
            assert "synthetic.damage" not in refusal.text and "monitor" not in refusal.text


def test_locked_database_recovers_without_repeating_startup(practice):
    app, guard, path = practice
    with TestClient(app, base_url=_LOCAL) as client:
        headers = auth(guard.issue())
        first = client.get(_ENDPOINT, headers=headers).json()
        with sqlite3.connect(path) as writer:
            writer.execute("BEGIN EXCLUSIVE")
            try:
                refusal = client.get(_ENDPOINT, headers=headers)
                assert refusal.status_code == 503
                assert refusal.json() == {"detail": "Diagnostics unavailable"}
            finally:
                writer.rollback()
        restored = client.get(_ENDPOINT, headers=headers).json()
        assert first["audit"] == restored["audit"] and restored["monitor"]["events"] == 1


@pytest.mark.parametrize("kwargs", [
    {"market_data_enabled": True}, {"starting_capital_aud": "51"},
    {"market_data_symbols": ("ETHUSDT",)},
])
def test_offline_profile_required(kwargs):
    with pytest.raises(ValueError, match="offline"):
        require_practice(Settings(**kwargs))


def test_launcher_refuses_ambient_configuration_before_migration(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AUTOTRADER_MARKET_DATA_ENABLED", "true")
    with pytest.raises(RuntimeError, match="clean shell"):
        local._practice(container=False)
    with pytest.raises(ValueError, match="offline"):
        create_app()
    monkeypatch.delenv("AUTOTRADER_MARKET_DATA_ENABLED")
    monkeypatch.setenv("AUTOTRADER_DATABASE_URL", "sqlite:///./other.db")
    with pytest.raises(RuntimeError, match="clean shell"):
        local._practice(container=False)
    assert not list(tmp_path.iterdir())


def test_launcher_refuses_redirected_output(monkeypatch, capsys):
    monkeypatch.setattr(local.sys, "stdin", SimpleNamespace(isatty=lambda: True))
    with pytest.raises(RuntimeError, match="private"):
        local.run()
    assert capsys.readouterr().out == ""


@pytest.mark.skipif(os.name != "posix", reason="Compose volume permissions")
def test_container_rotation_requires_private_directory(tmp_path):
    directory = tmp_path / "runtime"
    directory.mkdir(mode=0o700)
    directory.chmod(0o755)
    guard = access.ReadAccess()
    with pytest.raises(RuntimeError, match="Private runtime"):
        local._publish(directory, guard.issue())
    directory.chmod(0o700)
    local._publish(directory, guard.issue())
    second = guard.issue()
    local._publish(directory, second)
    path = directory / "access"
    assert list(directory.iterdir()) == [path]
    assert path.read_text() == second and path.stat().st_mode & 0o077 == 0
