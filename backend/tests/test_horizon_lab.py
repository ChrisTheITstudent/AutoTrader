"""The read-only app follows the paired M13 trial. All observations are invented."""

import asyncio
import json
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from test_forward_accounts import T, tape
from test_horizon_reader import PIN, append, files

from app.forward.store import Journal
from app.horizons import web
from app.horizons.lab import PROFILES, TIERS, Lab, Trace
from app.horizons.reader import Publishing
from app.observer.prices import INTERVAL
from app.watch_replay.comparison import ACCOUNTS
from scripts import horizon_lab, windows_forward, windows_lab

API = "/api/lab/Baseline/adaptive"


@pytest.fixture(scope="module")
def prices():
    return tape([100]*5+[101]*8+[102]*5+[101]*6+[100]*10)


@pytest.fixture
def active(tmp_path):
    (tmp_path/"RUN.lock").write_bytes(windows_forward._pin(PIN))
    with closing(Journal(tmp_path, PIN, T)) as j:
        j.begin()
        for file in ("market.db", "depth.db"):
            (tmp_path/file).write_bytes(b"fixture")
        yield j


def test_tick_replay_matches_including_all_fills_profiles_and_original_ten_seconds(active, prices):
    lab = Lab(active.root, T, PIN)
    for row in prices[:30]:
        append(active, row)
    now = prices[29]["at_ms"]
    before = files(active)
    assert not lab.advance(now) and not lab.ready
    assert lab.advance(now)
    for name, profile in zip(PROFILES, active.run.profiles, strict=True):
        snapshot = lab.snapshot(name, "adaptive", now)
        assert snapshot["credit"] == 0 and snapshot["eligible"] == snapshot["samples"] == 30
        assert snapshot["status"] == "following"
        assert len(snapshot["history"]) == 30 and len(snapshot["accounts"]) == len(ACCOUNTS)
        for a, cost in zip(snapshot["accounts"], snapshot["costs"]["accounts"], strict=True):
            expected = profile.accounts[a["id"]].view({})
            assert a["summary"] == expected["summary"] and a["point"] == expected["points"][-1]
            assert cost["net_aud"] == float(a["summary"]["net_aud"])
            assert cost["fills"] == len(expected["trades"])
        for i, model in enumerate(profile.signals.study.summary()):
            subset = [m for m in snapshot["learning"]["rows"] if m["seconds"] == 10]
            assert sum(r["updates"] for r in subset) == model["updates"]
            assert sum(r["models"][i]["scored"] for r in subset) == model["scored"]
            for r in subset:
                expected = model["assets"][r["symbol"]]["latest"]["predicted_net"]
                assert r["models"][i]["forecast_bps"] == pytest.approx(expected*10000)
        assert lab.snapshot(name, "cash", now+6001)["status"] == "stale"
    assert files(active) == before


def test_live_continuation_paused_and_interrupted_windows_never_invent_an_outcome(active, prices):
    lab = Lab(active.root, T, PIN)
    for raw in prices[:10]:
        append(active, raw)
    now = prices[-1]["at_ms"]
    assert lab.advance(now)
    append(active, prices[11])
    assert lab.advance(now)
    report = lab.snapshot("Baseline", "btc", now)
    assert report["samples"] == 11 and report["eligible"] == 10
    assert report["history"][-1]["equity"] is None
    assert report["history"][-1]["asset_aud"] is None
    assert all(not r["pending"] for r in report["learning"]["rows"])
    assert any(r["discarded"] for r in report["learning"]["rows"])
    active.pause()
    assert lab.advance(now)
    assert lab.snapshot("Stress", "cash", now)["status"] == "paused"
    active.close()
    with closing(Journal(active.root, PIN, prices[12]["at_ms"])) as again:
        again.begin()
        append(again, prices[12])
        append(again, prices[13])
        assert lab.advance(now)
        result = lab.snapshot("Baseline", "btc", now)
        assert result["run_id"] == report["run_id"]
        assert result["history"][-1]["segment"] > report["history"][-1]["segment"]
        assert result["costs"]["accounts"][1]["fills"] == 1
        fresh = Lab(active.root, T, PIN)
        while not fresh.advance(now):
            pass
        replayed = fresh.snapshot("Baseline", "btc", now)
        # Free space is measured at request time, outside the saved history.
        assert replayed.pop("free_bytes") >= 0 and result.pop("free_bytes") >= 0
        assert replayed == result


def test_bounded_history_avoids_bridging_a_decimated_gap_or_duplicate_times():
    trace = Trace()
    for i in range(44000):
        trace.add(dict(action="wait", reason=f"ridge BTCUSDT estimated net -{i}%",
                       slot=i, at_ms=T+INTERVAL*i, available_aud="50", asset_aud="0",
                       equity="50"), i == 12003)
    rows = trace.history()
    assert len(rows) <= sum(length for _, length in TIERS)
    assert rows[0]["slot"] >= 800 and rows[-1]["slot"] == 43999
    assert [r["slot"] for r in rows[-120:]] == list(range(43880, 44000))
    assert [r["slot"] for r in rows] == sorted({r["slot"] for r in rows})
    assert rows[0]["segment"] != rows[-1]["segment"]
    assert trace.report() == [
        dict(reason="ridge BTCUSDT estimated no net gain", count=44000, action="wait")
    ]


def test_fixed_loopback_viewer_only_authorises_projections(active, prices, monkeypatch):
    append(active, prices[0])
    lab = Lab(active.root, T, PIN)
    view = web.Viewer(lab)
    client = TestClient(view, base_url=web.ORIGIN)
    stamp = prices[0]["at_ms"]
    monkeypatch.setattr(web, "now_ms", lambda: stamp)
    code = view.access.issue()
    auth = ("Authorization", "Bearer "+code)
    for asset in ["/", "/lab.js", "/lab.css"]:
        response = client.get(asset)
        assert response.status_code == 200 and code not in response.text
        assert response.headers["cache-control"] == "no-store"
        assert "connect-src 'self'" in response.headers["content-security-policy"]
    for headers in [[], [auth, auth], [("Authorization", "Bearer "+"x"*43)]]:
        assert client.get(API, headers=headers).status_code == 401
    for headers in [[("Host", "bad.invalid")], [("Host", web.HOST)]*2,
                    [("Origin", "http://127.0.0.1:8765")], [("Origin", web.ORIGIN)]*2,
                    [("Sec-Fetch-Site", "cross-site")]]:
        assert client.get(API, headers=[auth, *headers]).status_code == 403
    for path in ["/api/forward", "/api/lab/Test/btc", "/api/lab/Baseline/other",
                 "/ledger.db", "/api/orders", "/STOP", "/docs"]:
        assert client.get(path, headers=[auth]).status_code == 404
    assert client.get(API+"?code=invalid", headers=[auth]).status_code == 403
    assert client.post(API, headers=[auth]).status_code == 403
    with pytest.raises(WebSocketDisconnect) as closed, client.websocket_connect(API):
        pytest.fail("Websocket accepted")
    assert closed.value.code == 1008
    assert client.get(API, headers=[auth]).status_code == 503
    assert lab.reader.seq == 0 and lab.advance(stamp)
    assert len(web.ROUTES) == 24
    before = files(active)
    for path in (API, "/api/lab/Stress/btc"):
        data = client.get(path, headers=[auth]).json()
        assert data["samples"] == 1 and data["credit"] == 0
        assert data["profile"]+"/"+data["id"] == path.removeprefix("/api/lab/")
    assert files(active) == before
    active.next.touch()
    assert client.get(API, headers=[auth]).status_code == 503
    active.next.unlink()
    assert client.get(API, headers=[auth]).status_code == 200
    (active.root/"STOP").touch()
    assert client.get(API, headers=[auth]).status_code == 503
    assert client.get(API, headers=[auth]).status_code == 401
    assert lab.reader.failed


def test_lost_supervisor_stops_the_lab(monkeypatch):
    monkeypatch.setattr(horizon_lab, "_supervised", lambda: False)
    with pytest.raises(ValueError):
        horizon_lab._monitor()


def test_reader_uses_only_the_verified_trial_path_and_revision(active, monkeypatch, capsys):
    listener = MagicMock()
    transport = SimpleNamespace(socket=Mock(return_value=listener), AF_INET=2, SOCK_STREAM=1,
                                SOL_SOCKET=1, SO_EXCLUSIVEADDRUSE=4)
    preflight = Mock(return_value=(active.root, PIN))
    # End at the handoff to Lab without starting a server or touching the network.
    factory = Mock(side_effect=ValueError("private"))
    monkeypatch.setattr(windows_lab, "preflight", preflight)
    monkeypatch.setattr(horizon_lab, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(horizon_lab, "socket", transport)
    monkeypatch.setattr(horizon_lab, "logging", Mock())
    monkeypatch.setattr(horizon_lab, "now_ms", lambda: T)
    monkeypatch.setattr(horizon_lab, "Lab", factory)
    monkeypatch.setattr(horizon_lab, "_monitor", lambda: None)
    monkeypatch.setenv("LOCALAPPDATA", str(active.root.parent/"untrusted"))
    assert horizon_lab.main() == 2
    preflight.assert_called_once_with()
    factory.assert_called_once_with(active.root, T, PIN)
    assert "private" not in capsys.readouterr().out


@pytest.mark.parametrize("mode", ["follow", "busy", "clock", "exit"])
def test_worker_exits_without_any_writer_control(mode, monkeypatch, capsys):
    server = SimpleNamespace(started=mode != "exit", should_exit=False)
    view = Mock()
    codes = view.access
    codes.remaining.return_value = 0
    codes.issue.return_value = "private"
    now = iter([T, T-1 if mode == "clock" else T, T+1])
    monkeypatch.setattr(horizon_lab, "now_ms", lambda: next(now))
    monkeypatch.setattr(horizon_lab, "_monitor", lambda: None)
    if mode == "busy":
        view.lab.advance.side_effect = Publishing()
        clocks = iter([100, 131])
        monkeypatch.setattr(horizon_lab, "monotonic", lambda: next(clocks))

    async def finish(_):
        server.should_exit = True

    monkeypatch.setattr(horizon_lab.asyncio, "sleep", finish)
    task = horizon_lab.follow(view, server)
    if mode in ("clock", "busy"):
        with pytest.raises(ValueError):
            asyncio.run(task)
    else:
        asyncio.run(task)
    codes.revoke.assert_called_once()
    assert server.should_exit
    assert ("private" in capsys.readouterr().out) == (mode in ("follow", "busy"))
    assert view.lab.advance.called == (mode in ("follow", "busy"))


def test_new_trial_leaves_an_interrupted_run_intact_and_starts_independently(tmp_path, prices):
    old = tmp_path/"AutoTrader-M13-Forward-v1"
    old.mkdir()
    previous = "b"*40
    (old/"RUN.lock").write_bytes(windows_forward._pin(previous))
    with closing(Journal(old, previous, T)) as history:
        history.begin()
        for row in prices[:30]:
            append(history, row)
        for profile in history.run.profiles:
            assert min(m["updates"] for m in profile.signals.study.summary()) > 0
        assert any(a.trades for p in history.run.profiles for a in p.accounts.values())
    before = files(history)

    fresh = tmp_path/windows_forward.STATE
    fresh.mkdir()
    (fresh/"RUN.lock").write_bytes(windows_forward._pin(PIN))
    start = T+30*INTERVAL
    with closing(Journal(fresh, PIN, start)) as j:
        assert j.identity != history.identity and j.run.start == start
        assert not j.restart and not j.active and j.run.count == j.run.eligible == 0
        assert len(j.run.profiles) == 2
        for p in j.run.profiles:
            assert len(p.accounts) == 12
            assert all(m["updates"] == m["pending"] == 0 for m in p.signals.study.summary())
            for a in p.accounts.values():
                assert a.paper.account.cash_aud == 50
                assert not a.trades and not a.paper.pending and not a.plan.asset
        j.begin()
        append(j, prices[30])
        lab = Lab(fresh, start, PIN)
        assert lab.advance(prices[30]["at_ms"])
        assert lab.reader.identity == j.identity and lab.reader.run.count == 1
    assert files(history) == before


@pytest.mark.parametrize("mode", ["no_tick", "stale", "earlier_stop", "pause", "catch_up"])
def test_companion_does_not_wait_forever_for_dead_writer(mode, monkeypatch, tmp_path):
    root = tmp_path/windows_forward.TRIAL_D
    server = SimpleNamespace(started=True, should_exit=False)
    view = Mock()
    view.access.remaining.return_value = 1
    view.lab.reader = SimpleNamespace(seq=2, tail=2, active=mode != "pause", at=T)
    view.lab.advance.return_value = mode not in ("no_tick", "catch_up")
    clock = iter((T, T, T+31_000))
    monkeypatch.setattr(horizon_lab, "now_ms", lambda: next(clock))
    monkeypatch.setattr(horizon_lab, "_monitor", lambda: None)
    monkeypatch.setattr(horizon_lab, "stopped", lambda path: mode == "earlier_stop")
    sleeps = []

    async def advance(_):
        if mode == "catch_up":
            view.lab.reader.seq += 1
            view.lab.reader.tail = 20
        if sleeps:
            server.should_exit = True
        sleeps.append(1)

    monkeypatch.setattr(horizon_lab.asyncio, "sleep", advance)
    task = horizon_lab.follow(view, server, paired_root=root)
    if mode in ("pause", "catch_up"):
        asyncio.run(task)
    else:
        with pytest.raises(ValueError):
            asyncio.run(task)
    assert server.should_exit
    view.access.revoke.assert_called_once()
    if mode == "earlier_stop":
        view.lab.advance.assert_not_called()


@pytest.mark.parametrize("trial", [windows_forward.TRIAL_D, windows_forward.TRIAL_E])
def test_paired_dispatch_loads_all_horizons_in_reader_only(tmp_path, monkeypatch, trial):
    root = tmp_path/trial
    factory = Mock(side_effect=ValueError("no socket"))
    monkeypatch.setattr(horizon_lab, "Lab", factory)
    monkeypatch.setattr(horizon_lab, "now_ms", lambda: T)
    with pytest.raises(ValueError):
        asyncio.run(horizon_lab.serve(root, Mock(), PIN))
    factory.assert_called_once_with(root, T, PIN, fixed=True)


def test_e_companion_reconstructs_all_accounts_from_same_published_tick(
    tmp_path, monkeypatch, prices,
):
    root = tmp_path/windows_forward.TRIAL_E
    root.mkdir()
    (root/"RUN.lock").write_bytes(windows_forward._pin(PIN))
    now = prices[0]["at_ms"]
    reports = []

    async def observe(view, server, *, paired_root, state):
        assert paired_root == root
        assert view.lab.advance(now)
        for profile in PROFILES:
            reports.append(view.lab.snapshot(profile, "cash", now))

    async def idle(*, sockets):
        pass

    monkeypatch.setattr(horizon_lab, "now_ms", lambda: now)
    monkeypatch.setattr(horizon_lab, "follow", observe)
    monkeypatch.setattr(horizon_lab.uvicorn, "Server", lambda _: SimpleNamespace(serve=idle))
    with closing(Journal(root, PIN, T)) as writer:
        writer.begin()
        append(writer, prices[0])
        before = files(writer)
        asyncio.run(horizon_lab.serve(root, Mock(), PIN))
        assert files(writer) == before
        assert [r["profile"] for r in reports] == list(PROFILES)
        for report in reports:
            assert report["run_id"] == writer.identity and report["samples"] == 1
            assert report["at_ms"] == now and report["credit"] == 0
            assert len(report["accounts"]) == 12 and len(report["strategies"]) == 4
            assert len(report["fixed_strategies"]) == 10
            assert all(len(g["accounts"]) == 4 for g in report["fixed_strategies"])


@pytest.mark.parametrize("case,expected", [
    ("busy", "publication_unavailable"),
    ("stop", "writer_stop"),
    ("stale", "publication_stalled"),
    ("wait", "no_verified_progress"),
    ("clock", "clock_regression"),
    ("filesystem", "access_denied"),
])
def test_lab_stop_keeps_only_last_verified_sample(case, expected, tmp_path, monkeypatch, capsys):
    root = tmp_path/windows_forward.TRIAL_D
    server = SimpleNamespace(started=True, should_exit=False)
    view = Mock()
    view.access.remaining.return_value = 1
    reader = SimpleNamespace(seq=16, tail=16, run=SimpleNamespace(count=14), active=True, at=T)
    view.lab.reader = reader
    state = horizon_lab._Progress()
    first = True
    clock = iter([T, T, T-1 if case == "clock" else T+31_000, T+31_002])
    monkeypatch.setattr(horizon_lab, "now_ms", lambda: next(clock))
    monkeypatch.setattr(horizon_lab, "_monitor", lambda: None)
    monkeypatch.setattr(horizon_lab, "stopped", lambda _: case == "stop" and not first)
    ticks = iter([50, 81])
    monkeypatch.setattr(horizon_lab, "monotonic", lambda: next(ticks))

    def advance(_):
        if first or case == "stale":
            return True
        reader.run.count, reader.at = 15, T+25_000  # Unverified, partial read.
        if case == "busy":
            raise Publishing("PRIVATE")
        if case == "filesystem":
            error = PermissionError(13, "PRIVATE", "Z:/PRIVATE")
            error.winerror = 5
            raise error
        return False

    async def sleep(_):
        nonlocal first
        assert first
        first = False

    view.lab.advance.side_effect = advance
    monkeypatch.setattr(horizon_lab.asyncio, "sleep", sleep)
    with pytest.raises((ValueError, PermissionError)) as caught:
        asyncio.run(horizon_lab.follow(view, server, paired_root=root, state=state))
    view.access.revoke.assert_called_once()
    assert server.should_exit and not capsys.readouterr().out
    exc = ExceptionGroup("PRIVATE", [caught.value])
    line = horizon_lab._stop_line("follow", exc, state)
    assert line.isascii() and len(line) < 512 and "PRIVATE" not in line
    data = json.loads(line)
    assert data["reason"] == expected and data["last_verified"] == 14
    assert data["release"] == "M13-72"
    assert data["sample_age_ms"] == 31_002 and data["incident_aest"].endswith("+10:00")
    assert data["restart_authorised"] is False and data["scope"] == "m13_lab_stop"
    if case == "filesystem":
        assert data["winerror"] == 5 and data["errno"] == 13


def test_lab_stop_unavailable_clock_and_untrusted_metadata_still_return_safe_json(monkeypatch):
    monkeypatch.setattr(horizon_lab, "now_ms", Mock(side_effect=ValueError("PRIVATE")))
    state = horizon_lab._Progress(count="PRIVATE")
    line = horizon_lab._stop_line("PRIVATE", RuntimeError("PRIVATE"), state)
    assert "PRIVATE" not in line
    data = json.loads(line)
    assert data["incident_aest"] is data["sample_age_ms"] is data["last_verified"] is None
    assert data["stage"] == data["reason"] == "unknown"
    assert not data["restart_authorised"]
