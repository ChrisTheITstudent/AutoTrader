"""Offline application boundaries. No sockets, public workers or real Windows session."""

import asyncio
import json
import signal
import sqlite3
from contextlib import asynccontextmanager, closing
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, call

import pytest
from provider_rig import Rig, T
from sqlalchemy import event
from sqlalchemy.exc import OperationalError
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.forward import provider_gate, web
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
    asyncio.run(asyncio.wait_for(paper.follow(
        journal, display, feeds, watch, stop, paper.ProviderGate()), 2))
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
    with pytest.raises(ValueError, match="emergency stop") as caught:
        asyncio.run(asyncio.wait_for(paper.follow(
            journal, display, feeds, watch, stop, paper.ProviderGate()), 2))
    assert paper._stop_detail(caught.value) == "guard/emergency_stop"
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
    with pytest.raises(ValueError, match="clock changed") as caught:
        asyncio.run(asyncio.wait_for(paper.follow(
            journal, display, feeds, watch, stop, paper.ProviderGate()), 2))
    assert paper._stop_detail(caught.value) == "sampling/clock_change"
    assert display.current["at_ms"] == T+100
    assert journal.run.count == watch.rules.call_count == 1


@pytest.mark.parametrize("mode", [
    "pause", "reader_exit", "watch_exit", "startup_pause", "flush_error", "guard_error",
])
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
            if mode == "watch_exit":
                # A failed sibling cancels follow. Freeze the evidence before draining.
                paper.diagnostics.note_failure.assert_called_once_with()
            closed.append("feeds")
            if mode in ("guard_error", "flush_error"):
                raise paper.PublicFeedError("private flush failure")

    gate = paper.ProviderGate()

    async def follow(j, display, feeds, watch, stop, inspection):
        assert inspection is gate
        assert (j, feeds, stop) == (journal, source, seen[0].stop)
        assert display.access.remaining() > 0
        await started.wait()
        if mode == "guard_error":
            (tmp_path/"depth.db-journal").touch()
            paper._guard(j, inspection)
        if mode not in ("pause", "flush_error"):
            await stop.wait()
        display.current = {"status": "running", "at_ms": T}
        seen[0].handle_exit(signal.SIGINT, None)
        assert stop.is_set()

    monkeypatch.setattr(paper.diagnostics, "note_failure", Mock())
    monkeypatch.setattr(paper.Server, "serve", reader)
    monkeypatch.setattr(paper.MarketWatch, "run", watch_run)
    monkeypatch.setattr(paper, "observe_feeds", observe)
    monkeypatch.setattr(paper, "follow", follow)
    monkeypatch.setattr(paper.windows_forward, "guard_state", Mock())
    monkeypatch.setattr(paper.asyncio, "sleep", fast_sleep)
    work = asyncio.wait_for(paper.serve(journal, listener, market, depth, gate), 2)
    if mode in ("guard_error", "flush_error"):
        with pytest.raises(ExceptionGroup) as group:
            asyncio.run(work)
        expected = "guard/journal_present" if mode == "guard_error" else "service/public_feed"
        assert paper._stop_detail(group.value) == expected
    elif mode in ("reader_exit", "watch_exit"):
        with pytest.raises(ExceptionGroup) as group:
            asyncio.run(work)
        assert group.value.subgroup(RuntimeError)
        reason = "dashboard_exit" if mode == "reader_exit" else "market_watch_exit"
        assert paper._stop_detail(group.value).endswith("/"+reason)
    else:
        asyncio.run(work)
    display = seen[0].config.app
    assert seen[0].should_exit and display.access.remaining() == 0
    if mode == "pause":
        assert sorted(closed) == ["feeds", "watch"]
        assert display.current["status"] == "paused"
    elif mode in ("guard_error", "flush_error"):
        assert sorted(closed) == ["feeds", "watch"]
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


@pytest.mark.parametrize("fault", ["none", "bind", "guard", "serve", "stop", "interrupted"])
def test_launch_requires_exclusive_loopback_and_only_seals_a_clean_pause(
    monkeypatch, tmp_path, fault,
):
    listener = MagicMock()
    listener.__enter__.return_value = listener
    sockets = SimpleNamespace(socket=Mock(return_value=listener), AF_INET=2, SOCK_STREAM=1,
                              SOL_SOCKET=7, SO_EXCLUSIVEADDRUSE=9)
    journal = Mock(root=tmp_path, failed=False, active=fault == "interrupted")
    events = []
    journal.pause.side_effect = lambda: events.append("pause")
    journal.close.side_effect = lambda: events.append("close")
    preflight = Mock(return_value=tmp_path)
    guard = Mock()
    if fault == "bind":
        listener.bind.side_effect = OSError("bind")
    if fault == "guard":
        guard.side_effect = OSError("guard")

    async def serve(j, sock, market, depth, gate):
        assert isinstance(gate, paper.ProviderGate)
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
        if fault == "interrupted":
            journal.begin.assert_not_called()
        expected = [] if fault in ("guard", "interrupted") else ["serve", "depth.db", "market.db"]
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


class Unprintable(Exception):
    def __str__(self):
        raise AssertionError("Never format exception text")


def check_failure(monkeypatch, capsys, error, expected):
    launch = Mock(side_effect=error)
    monkeypatch.setattr(paper, "launch", launch)
    monkeypatch.setattr(paper.logging, "disable", Mock())
    monkeypatch.setattr(paper.sys, "argv", ["child", "--revision", REVISION, "--paper"])
    assert paper.main() == 2
    launch.assert_called_once_with(REVISION)
    out, err = capsys.readouterr()
    assert not err
    assert out.splitlines()[:2] == [
        "Paper process stopped. Keep the original files. Do not reset balances or stops.",
        f"Paper stop detail [{expected}]. Do not retry.",
    ]
    assert "private" not in out and "secret" not in out and "hidden" not in out
    line, = [line for line in out.splitlines() if line.startswith("{")]
    assert line == out.splitlines()[-1]
    data = json.loads(line)
    assert data["scope"] == "m13_paper_stop"
    assert data["stage"] == expected.split("/")[0]
    assert data["reason"] == expected.split("/")[-1]
    assert data["saved_state"] == "unverified" and data["restart_authorised"] is False
    return data


@pytest.mark.parametrize("error, expected", [
    (Unprintable("private"), "unknown/unknown"),
    (asyncio.CancelledError("private"), "unknown/interrupted"),
    (BaseExceptionGroup("private", [asyncio.CancelledError("secret"),
                                    Unprintable("hidden")]), "multiple"),
    (BaseExceptionGroup("private", [KeyboardInterrupt(), SystemExit("private")]),
     "unknown/interrupted"),
    (KeyboardInterrupt(), "unknown/interrupted"),
    (SystemExit("private"), "unknown/interrupted"),
    (paper.PublicFeedError("private"), "unknown/public_feed"),
    (sqlite3.IntegrityError("private"), "unknown/database"),
    (ValueError("clock changed"), "unknown/validation"),
    (ExceptionGroup("private", [ValueError("secret"), OSError("secret")]), "multiple"),
])
def test_stop_output_only_uses_known_labels(monkeypatch, capsys, error, expected):
    error.add_note("private dashboard code")
    check_failure(monkeypatch, capsys, error, expected)


def test_grouped_capture_failure_hides_sql_and_reports_busy(local, monkeypatch, capsys):
    _, _, feeds, _, clock, _ = local
    busy = sqlite3.OperationalError("private database name")
    busy.sqlite_errorcode = sqlite3.SQLITE_BUSY_SNAPSHOT
    cause = OperationalError("private SQL", {"session": "private"}, busy)
    monkeypatch.setattr(Feeds, "read", Mock(side_effect=cause))
    with pytest.raises(OperationalError) as caught:
        paper.capture(feeds, clock.wall, RULES)
    group = ExceptionGroup("private", [ExceptionGroup("hidden", [caught.value]), caught.value])
    check_failure(monkeypatch, capsys, group, "capture/database_busy")


def test_file_check_refusal_does_not_clear_sidecar(monkeypatch, tmp_path, capsys):
    sidecar = tmp_path/"depth.db-journal"
    sidecar.touch()
    guard = paper.windows_forward
    monkeypatch.setattr(guard, "_safe", Mock())
    monkeypatch.setattr(guard, "_plain", Mock(side_effect=PermissionError(str(sidecar))))
    with pytest.raises(PermissionError) as caught:
        guard._prior(tmp_path, REVISION)
    check_failure(monkeypatch, capsys, caught.value, "file_check/access_denied")
    assert sidecar.exists()


def test_report_fails_closed(monkeypatch, capsys):
    monkeypatch.setattr(paper, "_stop_detail", Mock(side_effect=RuntimeError("private")))
    check_failure(monkeypatch, capsys, ValueError("private"), "unknown")
    for failure in (OSError("closed"), RuntimeError("private")):
        monkeypatch.setattr(paper, "print", Mock(side_effect=failure), raising=False)
        assert paper.main() == 2
        assert capsys.readouterr() == ("", "")


@pytest.mark.parametrize("category", [
    "zero_links", "unsafe_metadata", "unexpected_entry", "low_space", "stop_present",
])
def test_live_file_stop_uses_fixed_detail_without_paths(tmp_path, monkeypatch, capsys, category):
    guard = paper.windows_forward
    journal = tmp_path/"depth.db-journal"
    original = tmp_path.lstat()
    free = guard.FREE - int(category == "low_space")
    monkeypatch.setattr(guard.shutil, "disk_usage", lambda _: SimpleNamespace(free=free))
    if category == "zero_links":
        journal.touch()
        plain = guard._plain

        def missing(path, *, directory=False):
            if path == journal:
                raise guard.ZeroLinks("private")
            return plain(path, directory=directory)

        monkeypatch.setattr(guard, "_plain", missing)
    elif category == "unsafe_metadata":
        journal.mkdir()
    elif category == "unexpected_entry":
        (tmp_path/"private").touch()
    elif category == "stop_present":
        (tmp_path/"STOP").touch()
    with pytest.raises(ValueError) as caught:
        guard._prior(tmp_path, REVISION, live_root=original)
    check_failure(monkeypatch, capsys, caught.value, "file_check/"+category)


@pytest.mark.parametrize("stage", ["before", "append"])
@pytest.mark.parametrize("fault", ["provider_busy", "journal_present", "emergency_stop"])
def test_provider_guard_blocks_publication_and_retains_evidence(
    local, monkeypatch, capsys, stage, fault,
):
    journal, display, feeds, watch, _, _ = local
    gate = paper.ProviderGate()
    record = object()
    marker = journal.root/("STOP" if fault == "emergency_stop" else "market.db-journal")

    def on_wait(timeout):
        marker.touch()
        gate.checkin(None, record)
        return True

    def disturb(*_):
        if fault == "journal_present":
            marker.touch()
        else:
            gate.checkout(None, record, None)
            if fault == "emergency_stop":
                monkeypatch.setattr(gate._condition, "wait", on_wait)
            else:
                monkeypatch.setattr(provider_gate, "WAIT", 0)
        return []

    if stage == "before":
        disturb()
    else:
        watch.snapshot.side_effect = disturb
    with pytest.raises(ValueError) as caught:
        asyncio.run(asyncio.wait_for(
            paper.follow(journal, display, feeds, watch, asyncio.Event(), gate), 2))
    assert watch.rules.call_count == int(stage == "append")
    assert display.current is None
    assert journal.seq == 2 + int(fault == "emergency_stop")
    assert journal.db.execute("SELECT count(slot) FROM events").fetchone() == (0,)
    assert marker.exists() == (fault != "provider_busy")
    if stage == "append":
        assert journal.failed
    capsys.readouterr()
    data = check_failure(monkeypatch, capsys, caught.value, "guard/"+fault)
    assert data["sites"][0].startswith("guard@")
    assert data["point"] == ("before_publish" if stage == "append" else "before_capture")
    if fault == "provider_busy":
        assert data["gate"] == "drain_timeout" and data["active"] == 1


@pytest.mark.parametrize("wall,elapsed", [(27, .027), (-1, 0), (2_001, 0)])
def test_clock_and_capture_after_provider_inspection(local, monkeypatch, wall, elapsed):
    journal, display, feeds, watch, clock, guard = local
    gate = paper.ProviderGate()
    stop = asyncio.Event()
    record = object()
    capture = paper.capture

    def advance(*_):
        clock.wall += wall
        clock.elapsed += elapsed

    def read(*args):
        # The real capture can borrow a provider connection to look up a receipt.
        with gate._condition:
            assert not gate._inspecting
        gate.checkout(None, record, None)
        try:
            stop.set()
            return capture(*args)
        finally:
            gate.checkin(None, record)

    guard.side_effect = advance
    monkeypatch.setattr(paper, "capture", read)
    operation = paper.follow(journal, display, feeds, watch, stop, gate)
    if wall != 27:
        with pytest.raises(paper.ClockChange):
            asyncio.run(asyncio.wait_for(operation, 2))
        watch.rules.assert_not_called()
        assert journal.seq == 2
    else:
        asyncio.run(asyncio.wait_for(operation, 2))
        watch.rules.assert_called_once_with(T+127)
        assert display.current["at_ms"] == T+127
        assert journal.seq == 3
