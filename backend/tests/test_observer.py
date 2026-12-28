"""Exercise the observation boundary with invented readings and no provider connections."""

import asyncio
import json
from copy import deepcopy
from time import monotonic

import pytest
from provider_rig import Rig, T
from starlette.testclient import TestClient
from test_m4_public_feeds import isolated  # noqa: F401

from app.access import ReadAccess
from app.market_data.aud_venues import IR
from app.market_data.micro_feed import MicroFeed
from app.market_data.reference_models import SECONDARY
from app.observer.prices import DURATION, project, sample
from app.observer.session import Session
from app.observer.web import ORIGIN, Display
from scripts import live_observer as live


@pytest.fixture
def rig():
    r = Rig()
    r.tick(T)
    try:
        yield r
    finally:
        r.close()


@pytest.fixture
def raw(rig):
    return sample(rig.reference, rig.aud, T)


def test_project_exact_reference_and_aud(rig, raw):
    frame = project(raw, T)
    assert frame["slot"] == 0
    assert frame["btc"]["source"] == "binance_spot"
    assert frame["eth"]["value"] == "100"
    assert frame["eth"]["indicative_aud"] == "149.9500"
    assert frame["aud"]["reason"] == "last_trade"
    assert frame["aud"]["valid_until_ms"] == T + 65_000
    rig.tick(T + 2000, backup_quote=True)
    rig.aud.state = "reconnecting"
    middle = project(sample(rig.reference, rig.aud, T + 2000), T)
    assert middle["aud"]["source"] == IR
    assert middle["aud"]["reason"] == "quote_midpoint"
    assert middle["aud"]["value"] == "1.4995"
    assert middle["aud"]["valid_until_ms"] == T + 17_000


def test_only_selected_qualified_fallback_can_supply_an_indication(raw):
    row = raw["reference"]["symbols"][0]
    row.update(state="fallback", primary_fresh=False)
    row["selected"].update(source=SECONDARY, venue_symbol="XBTUSDT", kind="trade",
                           trade_ms=T-26_000, price="102")
    assert project(raw, T)["btc"]["value"] is None
    row["backup_venues"][0].update(eligible=True, qualification="qualified")
    item = project(raw, T)["btc"]
    assert item["value"] == "102" and item["source"] == SECONDARY
    assert item["valid_until_ms"] == T + 2_500
    assert item["indicative_aud"] == "152.9490"


@pytest.mark.parametrize("kind", [
    "future", "receipt", "decision", "receipt_late", "conflict", "recovering", "stale",
])
def test_no_substitution_or_expired_reference(raw, kind):
    row = raw["reference"]["symbols"][1]
    if kind == "decision":
        raw["evaluated"]["ETHUSDT"] -= 2501
    elif kind == "recovering":
        row["state"] = "recovering"
    elif kind == "conflict":
        row["backup_venues"][0]["qualification"] = "venue_disagreement"
    else:
        row["selected"].update({
            "future": {"trade_ms": T+1}, "receipt": {"received_ms": T+1},
            "stale": {"trade_ms": T-15_001}, "receipt_late": {"received_ms": T-15_001},
        }[kind])
    data = project(raw, T)
    assert data["eth"]["value"] is data["eth"]["indicative_aud"] is None
    assert data["btc"]["value"] == "100"


@pytest.mark.parametrize("what", ["trade", "receipt", "conflict", "future", "amount"])
def test_aud_unavailable_keeps_only_native_prices(raw, what):
    fx = raw["conversion"]
    if what == "conflict":
        fx["conflict_key"] = "kraken_trade_identity"
    elif what == "amount":
        fx["selected_aud_per_usdt"] = "1.5"
    elif what == "receipt":
        fx["rate"]["received_ms"] = T - 65_001
    else:
        fx["rate"]["trade_ms"] = fx["selected_event_ms"] = T + (1 if what == "future" else -300_001)
    data = project(raw, T)
    assert data["aud"]["value"] is data["btc"]["indicative_aud"] is None
    assert data["eth"]["value"] == "100" and not data["eth"]["indicative_aud"]


def test_reopen_exact_frames_with_missed_slot_and_repeated_trade(tmp_path, raw):
    path = tmp_path / "history"
    with path.open("xb") as f:
        session = Session(T, "1"*40, f)
        session.record(raw)
        later = deepcopy(raw)
        later["at_ms"] = T+4001
        later["conversion"]["rate"]["received_ms"] = T+3500
        session.record(later)
        assert session.frames[-1]["aud"]["received_ms"] == T+3500
        assert [x["slot"] for x in session.frames] == [0, 2]
        assert session.frames[-1]["btc"]["value"] is None
        assert session.summary()["all_three"] == 1
        assert session.summary()["coverage"] == "partial"
        assert session.summary()["unsampled_slots"] == 898
        for item in (raw, later, dict(raw, at_ms=T+DURATION)):
            with pytest.raises(ValueError):
                session.record(item)
    session.review(path)
    original = path.read_bytes()
    for changed in (original[:-1], original + b"\n", original.replace(b'1.4995', b'1.4996')):
        path.write_bytes(changed)
        with pytest.raises(ValueError):
            session.review(path)


def test_no_frame_after_write_failure(tmp_path, raw, monkeypatch):
    with (tmp_path/"history").open("xb") as f:
        session = Session(T, "1"*40, f)
        monkeypatch.setattr("app.observer.session.os.fsync", lambda _: 1/0)
        with pytest.raises(ZeroDivisionError):
            session.record(raw)
        assert session.frames == []


def test_only_fixed_assets_and_authorised_local_reads(tmp_path, raw):
    access = ReadAccess()
    app = Display(access)
    path = "/api/observation"
    client = TestClient(app, base_url=ORIGIN)
    for url in ("/", "/observer.css", "/observer.js"):
        response = client.get(url)
        assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
        assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
    auth = {"Authorization": "Bearer " + access.issue()}
    assert client.get(path).status_code == 401
    assert client.get(path, headers=auth).status_code == 503
    with (tmp_path/"history").open("xb") as f:
        app.session = Session(T, "1"*40, f)
        app.session.record(raw)
    for bad in ({"host": "elsewhere"}, {"origin": "https://example.org"},
                {"sec-fetch-site": "cross-site"}):
        assert client.get(path, headers={**auth, **bad}).status_code == 403
    assert client.get(path+"?key=1", headers=auth).status_code == 403
    assert client.post(path, headers=auth).status_code == 403
    for route in ("/docs", "/api/practice-tracker", "/api/orders", "/samples.ndjson"):
        assert client.get(route, headers=auth).status_code == 404
    view = client.get(path, headers=auth).json()
    assert set(view) == {"start_ms", "end_ms", "now_ms", "frames", "status"}
    assert view["frames"] == app.session.frames and "trade_id" not in json.dumps(view)
    access.revoke()
    assert client.get(path, headers=auth).status_code == 401


@pytest.mark.parametrize("fault", ["deadline", "stop", "clock"])
def test_no_backfill_beyond_deadline_or_after_stop(tmp_path, rig, monkeypatch, fault):
    async def check():
        ticks = iter([T, T+6500, T+DURATION if fault == "deadline" else T-1])
        monkeypatch.setattr(live, "now_ms", lambda: next(ticks))
        stop = asyncio.Event()

        async def jump(wait, timeout):
            wait.close()
            if fault == "stop":
                stop.set()
            raise TimeoutError

        monkeypatch.setattr(asyncio, "wait_for", jump)
        with (tmp_path/"history").open("xb") as f:
            s = Session(T, "1"*40, f)
            task = live._collect(s, (rig.reference, rig.aud), monotonic()+1800, stop)
            if fault == "clock":
                with pytest.raises(ValueError, match="regression"):
                    await task
            else:
                await task
                assert s.status == ("stopped" if fault == "stop" else "complete")
                assert [r["slot"] for r in s.frames] == ([0] if fault == "stop" else [0, 3])
    asyncio.run(check())


@pytest.mark.parametrize("failure", [False, True])
def test_only_public_reference_workers_and_no_restart(isolated, monkeypatch, failure):  # noqa: F811
    async def early(_):
        return

    if failure:
        monkeypatch.setattr(MicroFeed, "run", early)

    async def check():
        async with live._sources(isolated.engines[0]) as (ref, aud):
            assert ref.primary_stale_ms == 15_000 and ref.max_deviation_bps == 100
            assert ref.symbols == ("BTCUSDT", "ETHUSDT")
            assert aud.enabled and aud.stream_enabled
            await asyncio.sleep(0.01)
            assert len(isolated.started) == 11
    if failure:
        with pytest.raises(ExceptionGroup):
            asyncio.run(check())
    else:
        asyncio.run(check())


def test_unexpected_local_server_exit_stops_all_workers(tmp_path, isolated, monkeypatch):  # noqa: F811
    async def serve(self, sockets):
        self.started = True
        await asyncio.sleep(0.08)
        assert isolated.started

    monkeypatch.setattr(live._Reader, "serve", serve)
    monkeypatch.setattr(live, "now_ms", lambda: T)
    monkeypatch.setattr("builtins.print", lambda *a, **kw: None)
    display = Display(ReadAccess())
    with (tmp_path/"history").open("xb") as f:
        session = Session(T, "1"*40, f)
        with pytest.raises(ExceptionGroup) as error:
            asyncio.run(live._run(display, None, isolated.engines[0], session, monotonic()+30))
    assert "display closed unexpectedly" in str(error.value.exceptions[0])
    assert len(isolated.started) == len(isolated.stopped) == 11
    assert not display.access.remaining()


def test_evaluation_expires_before_the_trade(raw):
    raw["at_ms"] = T + 2490
    view = project(raw, T)
    assert view["btc"]["valid_until_ms"] == T + 2500
    raw["at_ms"] = T + 2501
    assert project(raw, T)["btc"]["value"] is None
