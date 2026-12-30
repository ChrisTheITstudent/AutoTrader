"""Run the one-use handoff on temporary files, with no service, network or installation."""

import json
import os
import sqlite3
import sys
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest
from test_forward_accounts import T, tape

from app.forward.store import _unpack
from scripts import trial_b as trial
from scripts import windows_ancestry as history
from scripts import windows_forward as host

PIN = "b"*40
EARLIER = "AutoTrader-M13-Forward-v1"
ARCHIVE = "AutoTrader-M13-Checkpoint-99"
PREVIOUS = (EARLIER, ARCHIVE, history.SOURCE, history.CHECKPOINT, host.LINKED)


@pytest.fixture
def setup(tmp_path, monkeypatch):
    for folder in PREVIOUS:
        path = tmp_path/folder
        path.mkdir()
        revision = (history._EARLIER if folder in (EARLIER, ARCHIVE) else
                    host.LINKED_PIN if folder == host.LINKED else history.REVISION)
        for file in trial._COMPLETE:
            (path/file).write_bytes(host._pin(revision) if file == "RUN.lock" else b"untouched")
    claim = tmp_path/host.CLAIM
    claim.write_text(json.dumps(dict(kind="link", revision=host.LINKED_PIN,
                                     parent_revision=history.REVISION)), encoding="ascii")
    checkout = tmp_path/("Forward-"+"a"*32)
    (checkout/".git").mkdir(parents=True)
    backend = checkout/"backend"
    (backend/"scripts").mkdir(parents=True)
    monkeypatch.chdir(backend)
    root = tmp_path/host.TRIAL_B
    tty = SimpleNamespace(isatty=lambda: True)
    machine = SimpleNamespace(argv=["launcher", "--revision", PIN, "--trial-b"],
                              platform="win32", stdin=tty, stdout=tty, stderr=tty,
                              executable=sys.executable)
    helper = SimpleNamespace(_profile=lambda: tmp_path, _environment=lambda: {"PATH": "test"},
                             _stamp=lambda: (1, 2), _elapsed=lambda stamp: 0,
                             STARTUP=60, _verify=Mock())
    monkeypatch.setattr(host, "SCRIPT", backend/"scripts/windows_forward.py")
    monkeypatch.setattr(host, "os", SimpleNamespace(**{**vars(os), "getppid": os.getpid}))
    monkeypatch.setattr(host, "_bootstrap", lambda: helper)
    monkeypatch.setattr(host, "_lease", None)
    monkeypatch.setattr(host, "_guard_parent", None)
    monkeypatch.setattr(host, "_lock", Mock())
    monkeypatch.setattr(host, "_prepare", Mock())
    monkeypatch.setattr(host, "_supervised", lambda: True)
    monkeypatch.setattr(host, "getproxies", lambda: {})
    monkeypatch.setattr(host.shutil, "disk_usage", lambda _: SimpleNamespace(free=3*1024**3))
    for module in (trial, host, history):
        monkeypatch.setattr(module, "sys", machine)
    monkeypatch.setattr(history, "_open", lambda path: os.open(path, os.O_RDONLY))
    monkeypatch.setattr(history, "_profile", lambda: tmp_path)
    monkeypatch.setattr(trial, "verify_platform", Mock())
    monkeypatch.setattr(trial.logging, "disable", Mock())
    monkeypatch.setattr(trial.paper, "report_stop", Mock())
    ports = [MagicMock(), MagicMock()]
    monkeypatch.setattr(trial, "socket", SimpleNamespace(socket=Mock(side_effect=ports),
                                                        SOL_SOCKET=1, SO_EXCLUSIVEADDRUSE=2))
    case = SimpleNamespace(root=root, claim=claim, ports=ports, before=lambda: None,
                           during=lambda: None, helper=helper, session=trial.paper.run_session)

    def session(path, revision, listener):
        assert path == root and revision == PIN and listener is ports[0].__enter__.return_value
        assert {p.name for p in root.iterdir()} == {"RUN.lock"}
        assert (root/"RUN.lock").read_bytes() == host._pin(PIN)
        for file in ("ledger.db", "ANCHOR"):
            (root/file).write_bytes(b"new trial")
        host.guard_state(root)
        for file in ("market.db", "depth.db"):
            (root/file).write_bytes(b"new trial")
        case.during()
        host.guard_state(root)

    def spawn(command, *, env, cwd):
        assert cwd == backend and set(env) == {"PATH", host.GATE}
        assert command[1:5] == [*host.FLAGS, "-c"] and "scripts.trial_b" in command[5]
        assert command[-3:] == ["--revision", PIN, "--trial-b"]
        host.os.environ = env.copy()
        case.before()
        result = trial.main()
        return Mock(returncode=result, **{"wait.return_value": result, "poll.return_value": result})

    monkeypatch.setattr(trial.paper, "run_session", Mock(side_effect=session))
    monkeypatch.setattr(host.subprocess, "Popen", Mock(side_effect=spawn))
    yield case
    assert host._guard_parent is None
    if host._lease is not None:
        host._lease[2].close()


def test_new_identity_and_separate_one_time_handoff(tmp_path, setup):
    files = [setup.claim, *(p for name in PREVIOUS for p in (tmp_path/name).iterdir())]
    before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in files}
    assert host.main() == 0
    setup.helper._verify.assert_called_with(host.SCRIPT.parents[2], PIN,
                                           prepared=True)
    trial.verify_platform.assert_called_once_with(tmp_path)
    for sock, port in zip(setup.ports, (8765, 8766), strict=True):
        bound = sock.__enter__.return_value
        bound.setsockopt.assert_called_once_with(1, 2, 1)
        bound.bind.assert_called_once_with(("127.0.0.1", port))
        sock.__exit__.assert_called_once()
    assert host.main() == 2
    host._prepare.assert_called_once()
    trial.paper.run_session.assert_called_once()
    assert before == {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in files}


@pytest.mark.parametrize("fault", ["clean", "before_open", "ancestor", "stage", "local"])
def test_real_journal_checks_before_open_and_publication(setup, tmp_path, monkeypatch, fault):
    raw = tape([100])[0]
    monkeypatch.setattr(trial.paper, "now_ms", lambda: T)
    monkeypatch.setattr(trial.paper, "run_session", setup.session)
    if fault == "before_open":
        initialise = trial.paper.Journal._initial

        def stop(journal, now):
            (tmp_path/host.LINKED/"STOP").touch()
            return initialise(journal, now)

        monkeypatch.setattr(trial.paper.Journal, "_initial", stop)

    async def serve(journal, listener, market, depth, gate):
        trial.paper._guard(journal, gate)

        def screen(_frame):
            if fault == "ancestor":
                (tmp_path/ARCHIVE/"STOP").touch()
            if fault == "local":
                (setup.root/"STOP").touch()
            if fault == "stage":
                (setup.root/"ANCHOR.next").write_bytes(b"preserve")
            return []

        journal.accept(raw, screen, lambda: trial.paper._guard(journal, gate))

    monkeypatch.setattr(trial.paper, "serve", serve)
    assert host.main() == (0 if fault == "clean" else 2)
    uri = (setup.root/"ledger.db").as_uri()+"?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        events = [_unpack(row[0])["kind"] for row in db.execute("SELECT data FROM events "
                                                               "ORDER BY seq")]
    if fault == "clean":
        assert events == ["start", "open", "tick", "pause"]
        trial.paper.report_stop.assert_not_called()
    elif fault == "before_open":
        assert events == ["start", "emergency"]
    elif fault == "stage":
        assert events == ["start", "open"]
        assert (setup.root/"ANCHOR.next").read_bytes() == b"preserve"
    else:
        assert events == ["start", "open", "emergency"]


@pytest.mark.parametrize("fault", ["exists", "archive", "claim", "environment", "mode", "port",
                                   "redirect", "pin", "marker", "probe", "low", "extra"])
def test_refuse_before_any_trial_writes(setup, tmp_path, fault, monkeypatch, capsys):
    if fault == "exists":
        setup.root.mkdir()
    elif fault == "archive":
        (tmp_path/ARCHIVE).rename(tmp_path/"missing")
    elif fault == "claim":
        setup.claim.unlink()
    elif fault == "environment":
        setup.before = lambda: host.os.environ.update(EXTRA="private")
    elif fault == "mode":
        def change():
            host.os.environ[host.GATE] = host.os.environ[host.GATE].rsplit(" ", 1)[0]+" resume"
        setup.before = change
    elif fault == "redirect":
        def swap():
            setup.root.rename(tmp_path/"original")
            setup.root.mkdir()
        setup.before = swap
    elif fault == "port":
        setup.ports[1].__enter__.return_value.bind.side_effect = OSError("private")
    elif fault == "pin":
        (tmp_path/host.LINKED/"RUN.lock").write_bytes(host._pin(PIN))
    elif fault == "marker":
        setup.claim.write_bytes(b'{"kind":"link"}')
    elif fault == "probe":
        trial.verify_platform.side_effect = ValueError("private")
    elif fault == "low":
        monkeypatch.setattr(host.shutil, "disk_usage", lambda _: SimpleNamespace(free=host.FREE))
    elif fault == "extra":
        host.sys.argv.append("resume")
    assert host.main() == 2
    trial.paper.run_session.assert_not_called()
    if fault == "exists":
        host._prepare.assert_not_called()
    assert not setup.root.exists() or not list(setup.root.iterdir())
    host._lock.assert_not_called()
    out, err = capsys.readouterr()
    assert not err and "private" not in out and str(tmp_path) not in out
    if host.subprocess.Popen.called:
        trial.paper.report_stop.assert_called_once()
        assert "m13_paper_stop" not in out


@pytest.mark.parametrize("folder", PREVIOUS)
@pytest.mark.parametrize("when", ["latched", "before", "probe", "during"])
def test_ancestor_stops_block_and_never_modify_existing_pins(tmp_path, setup, folder, when):
    stop = tmp_path/folder/"STOP"
    prior = stop.with_name("RUN.lock")
    if when == "latched":
        prior.write_bytes(b"EMERGENCY\n")
    elif when == "before":
        stop.touch()
    elif when == "probe":
        trial.verify_platform.side_effect = lambda _: stop.touch()
    else:
        setup.during = stop.touch
    before = prior.read_bytes()
    assert host.main() == 2
    assert prior.read_bytes() == before
    if when == "during":
        trial.paper.report_stop.assert_called_once()
        assert (setup.root/"RUN.lock").read_bytes() == host._pin(PIN)+b"EMERGENCY\n"
    else:
        assert not (setup.root/"RUN.lock").exists()
        trial.paper.run_session.assert_not_called()


@pytest.mark.parametrize("file", ["ANCHOR.next", "depth.db-journal", "market.db-wal",
                                   "ledger.db-shm", "other"])
def test_failed_guard_leaves_evidence_in_place(setup, file):
    evidence = setup.root/file
    setup.during = evidence.touch
    assert host.main() == 2
    assert evidence.exists()
    trial.paper.report_stop.assert_called_once()


@pytest.mark.parametrize("when", ["before", "during"])
@pytest.mark.parametrize("fault", ["missing", "empty", "extra", "directory"])
def test_check_previous_child_before_and_after_package_setup(setup, tmp_path, when, fault):
    previous = tmp_path/host.LINKED

    def change(*_):
        assert not setup.root.exists()
        if fault == "missing":
            (previous/"ANCHOR").unlink()
        elif fault == "empty":
            (previous/"market.db").write_bytes(b"")
        elif fault == "extra":
            (previous/"depth.db-journal").touch()
        else:
            (previous/"ledger.db").unlink()
            (previous/"ledger.db").mkdir()

    if when == "before":
        change()
    else:
        host._prepare.side_effect = change
    assert host.main() == 2
    assert host._prepare.call_count == int(when == "during")
    assert not setup.root.exists()
    host.subprocess.Popen.assert_not_called()


def test_never_adopt_another_claim_during_setup(setup):
    host._prepare.side_effect = lambda *_: setup.root.mkdir()
    assert host.main() == 2
    assert not list(setup.root.iterdir())
    host.subprocess.Popen.assert_not_called()


@pytest.mark.parametrize("code", [None, 1, -9, 0xC0000005, 2**32, "private"])
def test_parent_only_report_keeps_private_data_out(setup, capsys, code):
    if code is None:
        host._prepare.side_effect = PermissionError("private")
    else:
        host.subprocess.Popen.side_effect = None
        host.subprocess.Popen.return_value = Mock(returncode=code, **{"wait.return_value": code})
    assert host.main() == 2
    out, err = capsys.readouterr()
    assert not err and "private" not in out and str(setup.root) not in out
    lines = out.splitlines()
    assert lines[-2] == "Copy only the following JSON line for troubleshooting."
    expected = {"scope": "m13_paper_stop", "version": 1,
                "stage": "setup" if code is None else "supervision",
                "reason": "supervisor", "saved_state": "unverified", "restart_authorised": False}
    if code in (1, -9, 0xC0000005):
        expected["child_exit"] = code
    assert json.loads(lines[-1]) == expected
    if code is None:
        assert not setup.root.exists()
        host.subprocess.Popen.assert_not_called()
    else:
        assert setup.root.is_dir() and host.main() == 2
    host._prepare.assert_called_once()


def test_bootstrap_import_failure_reaches_parent_without_private_traceback(tmp_path):
    import subprocess

    # Isolated mode excludes every import except the interpreter and the empty test folder.
    result = subprocess.run(
        [sys.executable, *host.FLAGS, "-c", host.TRIAL_CHILD, "--revision", PIN, "--trial-b"],
        cwd=tmp_path, timeout=30, capture_output=True,
    )
    assert result.returncode == 3 and not result.stdout and not result.stderr
