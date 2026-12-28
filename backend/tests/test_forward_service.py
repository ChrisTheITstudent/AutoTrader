"""Offline application boundaries. No sockets, public workers or real Windows session."""

import asyncio
import signal
from contextlib import asynccontextmanager, closing
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, call

import pytest
from provider_rig import Rig, T
from sqlalchemy import event
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.forward import web
from app.observer.web import ORIGIN
from app.risk.recording import Feeds
from app.watch_replay.ledger import RULES
from scripts import forward_paper as paper

REVISION = "a"*40
API = "/api/forward"


def test_dashboard_only_exposes_fixed_assets_and_authorised_reads(monkeypatch):
    display = web.Dashboard()
    client = TestClient(display, base_url=ORIGIN)
    monkeypatch.setattr(web, "now_ms", lambda: T)
    auth = ("Authorization", "Bearer " + display.access.issue())
    display.current = {"at_ms": T, "run_id": "private-run-id"}
    for path in ("/", "/forward.css", "/forward.js"):
        response = client.get(path)
        assert response.status_code == 200
        assert "private-run-id" not in response.text and auth[1] not in response.text
        assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
        assert "connect-src 'self'" in response.headers["content-security-policy"]
    for headers in ([], [("Authorization", "Bearer " + "x"*43)], [auth, auth]):
        response = client.get(API, headers=headers)
        assert response.status_code == 401 and not response.content
        assert response.headers["cache-control"] == "no-store"
    for headers in ([("Host", "example.org")], [("Host", web.HOST)]*2,
                    [("Origin", "https://example.org")], [("Origin", ORIGIN)]*2,
                    [("Sec-Fetch-Site", "cross-site")]):
        assert client.get(API, headers=[auth, *headers]).status_code == 403
    assert client.get(API+"?code=secret", headers=[auth]).status_code == 403
    assert client.post(API, headers=[auth]).status_code == 403
    for path in ("/api/orders", "/api/observation", "/ledger.db", "/STOP", "/docs"):
        assert client.get(path, headers=[auth]).status_code == 404
    with pytest.raises(WebSocketDisconnect) as closed, client.websocket_connect(API):
        pytest.fail("WebSocket accepted")
    assert closed.value.code == 1008
    display.access.revoke()
    assert client.get(API, headers=[auth]).status_code == 401


def test_dashboard_missing_future_and_expired_snapshots_are_unavailable(monkeypatch):
    display = web.Dashboard()
    client = TestClient(display, base_url=ORIGIN)
    client.headers.update({"Authorization": "Bearer " + display.access.issue(), "Origin": ORIGIN})
    monkeypatch.setattr(web, "now_ms", lambda: T)
    assert client.get(API).status_code == 503
    for at in (T+1, T-6001):
        display.current = {"at_ms": at}
        assert client.get(API).status_code == 503
    display.current = {"at_ms": T-6000, "status": "paused"}
    for _ in range(2):
        response = client.get(API)
        assert response.json() == {"at_ms": T-6000, "status": "paused", "now_ms": T}
        assert response.headers["cache-control"] == "no-store"
        assert response.headers["referrer-policy"] == "no-referrer"
    assert "now_ms" not in display.current


@pytest.fixture
def local(monkeypatch, tmp_path):
    guard = Mock()
    monkeypatch.setattr(paper.windows_forward, "guard_state", guard)
    clock = SimpleNamespace(wall=T+100, elapsed=0)
    monkeypatch.setattr(paper, "now_ms", lambda: clock.wall)
    monkeypatch.setattr(web, "now_ms", lambda: clock.wall)
    monkeypatch.setattr(paper, "monotonic", lambda: clock.elapsed)
    with closing(Rig()) as rig, closing(paper.Journal(tmp_path, REVISION, T)) as journal:
        rig.tick(T)
        journal.begin()
        feeds = Feeds(rig.candles, rig.reference, rig.aud, rig.depth)
        watch = Mock()
        watch.rules.return_value = RULES
        watch.snapshot.return_value = [{"symbol": "test"}]
        yield journal, web.Dashboard(), feeds, watch, clock, guard


def test_follow_publishes_committed_samples_without_filling_skipped_slots(local, capsys):
    journal, display, feeds, watch, clock, guard = local
    stop = asyncio.Event()

    async def wake():
        if journal.run.count == 1:
            clock.wall += 4100
            clock.elapsed += 4.1
            raise TimeoutError
        stop.set()

    stop.wait = wake
    asyncio.run(asyncio.wait_for(paper.follow(journal, display, feeds, watch, stop), 2))
    code = capsys.readouterr().out.splitlines()[-1]
    client = TestClient(display, base_url=ORIGIN)
    response = client.get(API, headers={"Authorization": "Bearer "+code})
    view = response.json()
    assert view["status"] == "running" and view["credit"] == 0
    assert view["samples"] == 2 and view["slot"] == 2
    assert "interrupted_window" in view["gap_reasons"]
    assert view["markets"] == [{"symbol": "test"}]
    assert watch.rules.call_args_list == [call(T+100), call(T+4200)]
    assert guard.call_args_list == [call(journal.root)]*4
    assert journal.seq == 4
    for profile in view["profiles"]:
        for account in profile["accounts"]:
            assert [p["slot"] for p in account["points"]] == [0, 2]
            assert Decimal(account["points"][0]["equity"]) == 50


@pytest.mark.parametrize("when", ["before", "during", "between"])
def test_stop_blocks_the_next_publication_even_between_samples(local, when):
    journal, display, feeds, watch, clock, _ = local
    path = journal.root/"STOP"
    if when == "before":
        path.touch()
    if when == "during":
        watch.snapshot.side_effect = lambda _: path.touch()

    async def wake():
        assert when == "between"
        clock.wall += 100
        clock.elapsed += 0.1
        path.touch()
        raise TimeoutError

    stop = SimpleNamespace(is_set=lambda: False, wait=wake)
    with pytest.raises(ValueError, match="emergency stop"):
        asyncio.run(asyncio.wait_for(paper.follow(journal, display, feeds, watch, stop), 2))
    assert journal.failed and not journal.active
    assert watch.rules.call_count == int(when != "before")
    assert (display.current is not None) == (when == "between")
    assert journal.seq == (4 if when == "between" else 3)


@pytest.mark.parametrize("advance", [-1, 2001])
def test_follow_rejects_clock_discontinuity_before_sampling(local, advance):
    journal, display, feeds, watch, clock, _ = local

    async def wake():
        clock.wall += advance
        raise TimeoutError

    stop = SimpleNamespace(is_set=lambda: False, wait=wake)
    with pytest.raises(ValueError, match="clock changed"):
        asyncio.run(asyncio.wait_for(paper.follow(journal, display, feeds, watch, stop), 2))
    assert display.current["at_ms"] == T+100
    assert journal.run.count == watch.rules.call_count == 1


@pytest.mark.parametrize("mode", ["pause", "reader_exit", "watch_exit", "startup_pause"])
def test_serve_supervises_workers_and_revokes_access_on_exit(monkeypatch, tmp_path, mode):
    journal = SimpleNamespace(root=tmp_path)
    listener, market, depth, source = object(), object(), object(), object()
    seen = []
    closed = []
    started = asyncio.Event()
    sleep = asyncio.sleep

    async def fast_sleep(_):
        await sleep(0)

    async def reader(server, sockets):
        assert sockets == [listener]
        seen.append(server)
        server.started = True
        if mode == "startup_pause":
            server.handle_exit(signal.SIGINT, None)
        if mode == "reader_exit":
            return
        while not server.should_exit:
            await sleep(0)

    async def watch_run(watch):
        started.set()
        if mode == "watch_exit":
            return
        try:
            await asyncio.Event().wait()
        finally:
            closed.append("watch")

    @asynccontextmanager
    async def observe(m, d):
        assert (m, d) == (market, depth)
        try:
            yield source
        finally:
            closed.append("feeds")

    async def follow(j, display, feeds, watch, stop):
        assert (j, feeds, stop) == (journal, source, seen[0].stop)
        assert display.access.remaining() > 0
        await started.wait()
        if mode != "pause":
            await stop.wait()
        display.current = {"status": "running", "at_ms": T}
        seen[0].handle_exit(signal.SIGINT, None)
        assert stop.is_set()

    monkeypatch.setattr(paper.Server, "serve", reader)
    monkeypatch.setattr(paper.MarketWatch, "run", watch_run)
    monkeypatch.setattr(paper, "observe_feeds", observe)
    monkeypatch.setattr(paper, "follow", follow)
    monkeypatch.setattr(paper.windows_forward, "guard_state", Mock())
    monkeypatch.setattr(paper.asyncio, "sleep", fast_sleep)
    work = asyncio.wait_for(paper.serve(journal, listener, market, depth), 2)
    if mode in ("reader_exit", "watch_exit"):
        with pytest.raises(ExceptionGroup) as group:
            asyncio.run(work)
        assert group.value.subgroup(RuntimeError)
    else:
        asyncio.run(work)
    display = seen[0].config.app
    assert seen[0].should_exit and display.access.remaining() == 0
    if mode == "pause":
        assert sorted(closed) == ["feeds", "watch"]
        assert display.current["status"] == "paused"
    elif mode == "watch_exit":
        assert closed == ["feeds"]
    else:
        assert not closed and not started.is_set()


def test_signal_handler_restores_previous_handler_even_on_failure(monkeypatch):
    server = paper.Server(web.Dashboard())
    previous = object()
    change = Mock(return_value=previous)
    monkeypatch.setattr(paper.signal, "signal", change)
    with pytest.raises(ValueError, match="failed"):
        with server.capture_signals():
            raise ValueError("failed")
    assert change.call_args_list == [
        call(signal.SIGINT, server.handle_exit), call(signal.SIGINT, previous),
    ]


@pytest.mark.parametrize("fault", ["none", "bind", "guard", "serve", "stop"])
def test_launch_requires_exclusive_loopback_and_only_seals_a_clean_pause(
    monkeypatch, tmp_path, fault,
):
    listener = MagicMock()
    listener.__enter__.return_value = listener
    sockets = SimpleNamespace(socket=Mock(return_value=listener), AF_INET=2, SOCK_STREAM=1,
                              SOL_SOCKET=7, SO_EXCLUSIVEADDRUSE=9)
    journal = Mock(root=tmp_path, failed=False)
    events = []
    journal.pause.side_effect = lambda: events.append("pause")
    journal.close.side_effect = lambda: events.append("close")
    preflight = Mock(return_value=tmp_path)
    guard = Mock()
    if fault == "bind":
        listener.bind.side_effect = OSError("bind")
    if fault == "guard":
        guard.side_effect = OSError("guard")

    async def serve(j, sock, market, depth):
        assert j == journal and sock == listener
        assert market.url.database == str(tmp_path/"market.db")
        assert depth.url.database == str(tmp_path/"depth.db")
        assert market.hide_parameters and depth.hide_parameters
        events.append("serve")
        if fault == "serve":
            raise OSError("serve")
        if fault == "stop":
            (tmp_path/"STOP").touch()

    create = paper._database

    def database(stack, path):
        assert journal.begin.called and path.parent == tmp_path
        engine = create(stack, path)
        event.listen(engine, "engine_disposed", lambda _: events.append(path.name))
        return engine

    monkeypatch.setattr(paper, "socket", sockets)
    monkeypatch.setattr(paper, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(paper.windows_forward, "preflight", preflight)
    monkeypatch.setattr(paper.windows_forward, "guard_state", guard)
    monkeypatch.setattr(paper, "Journal", Mock(return_value=journal))
    monkeypatch.setattr(paper, "_database", database)
    monkeypatch.setattr(paper, "serve", serve)
    if fault == "none":
        paper.launch(REVISION)
    else:
        with pytest.raises((OSError, ValueError), match=fault):
            paper.launch(REVISION)
    sockets.socket.assert_called_once_with(2, 1)
    assert listener.method_calls == [call.setsockopt(7, 9, 1), call.bind(("127.0.0.1", 8765))]
    listener.__exit__.assert_called_once()
    if fault == "bind":
        preflight.assert_not_called()
        paper.Journal.assert_not_called()
    else:
        preflight.assert_called_once_with(REVISION)
        expected = [] if fault == "guard" else ["serve", "depth.db", "market.db"]
        assert events == expected + (["pause"] if fault == "none" else []) + ["close"]
        assert journal.emergency.called == (fault == "stop")


def test_cli_requires_paper_mode_and_reports_no_private_errors(monkeypatch, capsys):
    launch = Mock()
    args = ["forward_paper", "--revision", REVISION, "--paper"]
    monkeypatch.setattr(paper, "sys", SimpleNamespace(argv=args[:-1]))
    monkeypatch.setattr(paper, "launch", launch)
    monkeypatch.setattr(paper.logging, "disable", Mock())
    assert paper.main() == 2
    paper.sys.argv = [*args, "--live"]
    assert paper.main() == 2
    launch.assert_not_called()
    paper.sys.argv = args
    assert paper.main() == 0
    launch.assert_called_once_with(REVISION)
    launch.side_effect = OSError("private location")
    assert paper.main() == 2
    output = capsys.readouterr().out
    assert "private location" not in output and "Keep the original files" in output
