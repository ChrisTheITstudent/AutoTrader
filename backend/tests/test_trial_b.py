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
    monkeypatch.setattr(host, "_waiting_parent", None)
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
    case = SimpleNamespace(root=root, option="--trial-b", claim=claim, ports=ports,
                           before=lambda: None,
                           during=lambda: None, helper=helper, session=trial.paper.run_session)

    def session(path, revision, listener):
        root = case.root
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
        assert command[-3:] == ["--revision", PIN, case.option]
        assert env[host.GATE].split()[-1].startswith(case.option[2:]+".")
        host.os.environ = env.copy()
        case.before()
        result = trial.main()
        return Mock(returncode=result, **{"wait.return_value": result, "poll.return_value": result})

    monkeypatch.setattr(trial.paper, "run_session", Mock(side_effect=session))
    monkeypatch.setattr(host.subprocess, "Popen", Mock(side_effect=spawn))
    yield case
    assert host._guard_parent is host._waiting_parent is None
    if host._lease is not None:
        host._lease[2].close()


@pytest.fixture
def trial_c(tmp_path, setup):
    previous = tmp_path/host.TRIAL_B
    previous.mkdir()
    for name in trial._COMPLETE:
        raw = host._pin(host.TRIAL_B_PIN) if name == "RUN.lock" else b"prior B"
        (previous/name).write_bytes(raw)
    setup.root = tmp_path/host.TRIAL_C
    setup.option = host.sys.argv[3] = "--trial-c"
    return setup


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


def test_trial_c_separate_claim_and_read_only_trial_b(trial_c, tmp_path, monkeypatch):
    previous = tmp_path/host.TRIAL_B
    before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in previous.iterdir()}
    hold = Mock(wraps=history.hold_file)
    monkeypatch.setattr(history, "hold_file", hold)

    def during():
        assert trial.diagnostics.current.get().mode == "trial_c"
        hold.assert_any_call(previous/"RUN.lock")
        host.check_waiting(trial_c.root)

    trial_c.during = during
    assert host.main() == 0
    assert host.main() == 2
    host._prepare.assert_called_once()
    trial.paper.run_session.assert_called_once()
    assert trial_c.root != previous
    assert before == {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in previous.iterdir()}
    for port, sock in zip((8765, 8766), trial_c.ports, strict=True):
        sock.__enter__.return_value.bind.assert_called_once_with(("127.0.0.1", port))


@pytest.mark.parametrize("change", ["wrong_mode", "switch_option", "existing"])
def test_c_rejects_crossed_handoff_and_prior_claim(trial_c, change):
    def crossed():
        if change == "switch_option":
            host.sys.argv[3] = "--trial-b"
        else:
            host.os.environ[host.GATE] = host.os.environ[host.GATE].replace("trial-c.", "trial-b.")

    if change == "existing":
        trial_c.root.mkdir()
    else:
        trial_c.before = crossed
    assert host.main() == 2
    assert not list(trial_c.root.iterdir())
    trial.paper.run_session.assert_not_called()
    host._lock.assert_not_called()


@pytest.mark.parametrize("when", ["before", "setup", "probe", "waiting", "active"])
@pytest.mark.parametrize("fault", ["pin", "sidecar", "empty", "stop", "replaced"])
def test_c_checks_b_throughout_run(trial_c, tmp_path, when, fault):
    previous = tmp_path/host.TRIAL_B
    changed = []
    pin = previous/"RUN.lock"

    def change(*_):
        if fault == "pin":
            pin.write_bytes(host._pin(PIN))
        elif fault == "sidecar":
            (previous/"depth.db-wal").touch()
        elif fault == "empty":
            (previous/"market.db").write_bytes(b"")
        elif fault == "stop":
            (previous/"STOP").touch()
        elif when in ("waiting", "active"):
            path = previous/"ledger.db"
            path.rename(tmp_path/"earlier")
            path.write_bytes((tmp_path/"earlier").read_bytes())
        else:
            previous.rename(tmp_path/"moved")
            previous.mkdir()
        changed.append(True)
        if when == "waiting":
            host.check_waiting(trial_c.root)
            pytest.fail("Missed observation did not reject an unsafe prior folder")

    if when == "before":
        change()
    elif when == "setup":
        host._prepare.side_effect = change
    elif when == "probe":
        trial.verify_platform.side_effect = change
    else:
        trial_c.during = change
    assert host.main() == 2 and changed == [True]
    if pin.exists():
        assert pin.read_bytes() == host._pin(PIN if fault == "pin" else host.TRIAL_B_PIN)
    if when in ("before", "setup"):
        assert not trial_c.root.exists()
    elif when == "probe":
        assert not list(trial_c.root.iterdir())
    elif fault == "stop":
        assert (trial_c.root/"RUN.lock").read_bytes() == host._pin(PIN)+b"EMERGENCY\n"


def test_waiting_never_allows_trial_b(setup):
    setup.during = lambda: host.check_waiting(setup.root)
    assert host.main() == 2
    trial.paper.report_stop.assert_called_once()


@pytest.mark.parametrize("residual", [False, True])
def test_waiting_omits_only_transient_names_and_never_clears_them(
    trial_c, monkeypatch, residual,
):
    paths = {trial_c.root/name for name in host.PROVIDER_JOURNALS}
    observed = []

    def during():
        for name in paths:
            name.write_bytes(b"temporary")
        real = type(trial_c.root).lstat

        def track(path):
            if path in paths:
                observed.append(path)
            return real(path)

        with monkeypatch.context() as patch:
            patch.setattr(type(trial_c.root), "lstat", track)
            host.check_waiting(trial_c.root)
        assert not observed
        assert all(p.read_bytes() == b"temporary" for p in paths)
        if not residual:
            # Simulate SQLite removing its journals before the mandatory full inspection.
            for name in paths:
                name.unlink()

    trial_c.during = during
    assert host.main() == (2 if residual else 0)
    assert all(name.exists() == residual for name in paths)


@pytest.mark.parametrize("fault", [
    "STOP", "ledger.db-journal", "depth.db-wal", "market.db-shm", "ANCHOR.next", "other",
    "missing", "empty", "hardlink", "pin", "lease", "space", "console", "parent", "proxy",
    "unprotected",
])
def test_waiting_cannot_ignore_non_provider_faults(trial_c, monkeypatch, tmp_path, fault):
    root = trial_c.root
    checked = []

    def during():
        if fault == "missing":
            (root/"market.db").unlink()
        elif fault == "empty":
            (root/"ledger.db").write_bytes(b"")
        elif fault == "hardlink":
            os.link(root/"ANCHOR", tmp_path/"extra")
        elif fault == "pin":
            (root/"RUN.lock").write_bytes(host._pin("d"*40))
        elif fault == "lease":
            lock = root/"RUN.lock"
            lock.rename(tmp_path/"original")
            lock.write_bytes(host._pin(PIN))
        elif fault == "space":
            monkeypatch.setattr(host.shutil, "disk_usage", lambda _: SimpleNamespace(free=0))
        elif fault == "console":
            host.sys.stdin = None
        elif fault == "parent":
            monkeypatch.setattr(host, "_supervised", lambda: False)
        elif fault == "proxy":
            monkeypatch.setattr(host, "getproxies", lambda: {"private": "private"})
        elif fault == "unprotected":
            host._waiting_parent = None
        else:
            (root/fault).touch()
        checked.append(True)
        host.check_waiting(root)
        pytest.fail("Waiting check ignored a safety fault")

    trial_c.during = during
    assert host.main() == 2 and checked
    trial.paper.report_stop.assert_called_once()


def test_trial_c_two_real_journals_can_wait_then_pass_full_guard(trial_c, monkeypatch):
    paper = trial.paper
    raw = tape([100])[0]
    monkeypatch.setattr(paper, "now_ms", lambda: T)
    monkeypatch.setattr(paper, "run_session", trial_c.session)
    waiting = Mock(wraps=host.check_waiting)
    monkeypatch.setattr(host, "check_waiting", waiting)

    async def serve(journal, listener, market, depth, gate):
        paper._guard(journal, gate)
        with market.begin() as first, depth.begin() as second:
            for db in (first, second):
                db.exec_driver_sql("CREATE TABLE fixture(n INTEGER)")
                db.exec_driver_sql("INSERT INTO fixture VALUES (1)")
            assert all((trial_c.root/name).exists() for name in host.PROVIDER_JOURNALS)
            paper._monitor_gap(journal, gate)
            waiting.assert_called_once_with(trial_c.root)
            assert journal.seq == 2 and journal.run.count == 0
        assert not gate.occupied()
        paper._guard(journal, gate)
        journal.accept(raw, lambda _: [], lambda: paper._guard(journal, gate))

    monkeypatch.setattr(paper, "serve", serve)
    assert host.main() == 0
    waiting.assert_called_once_with(trial_c.root)
    paper.report_stop.assert_not_called()
    uri = (trial_c.root/"ledger.db").as_uri()+"?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        assert db.execute("SELECT count(slot) FROM events").fetchone() == (1,)
        assert db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]


@pytest.fixture
def trial_d(tmp_path, trial_c):
    prior = tmp_path/host.TRIAL_C
    prior.mkdir()
    for name in host.TRIAL_FILES:
        (prior/name).write_bytes(host._pin(host.TRIAL_C_PIN) if name == "RUN.lock" else b"prior")
    trial_c.root = tmp_path/host.TRIAL_D
    trial_c.option = host.sys.argv[3] = "--trial-d"
    return trial_c


def test_trial_d_reserves_only_paper_and_keeps_c_untouched(tmp_path, trial_d, capsys):
    source = tmp_path/host.TRIAL_C
    before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in source.iterdir()}

    def during():
        assert trial.diagnostics.current.get().mode == "trial_d"
        trial_d.ports[1].__enter__.return_value.close.assert_called_once()
        trial_d.ports[0].__enter__.return_value.close.assert_not_called()
        host.check_waiting(trial_d.root)

    trial_d.during = during
    assert host.main() == 0
    assert "matching Horizon Lab" in capsys.readouterr().out
    assert {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in source.iterdir()} == before
    assert (trial_d.root/"RUN.lock").read_bytes() == host._pin(PIN)
    assert host.main() == 2


@pytest.mark.parametrize("case", ["wrong_pin", "extra", "stop", "unprotected", "late", "claim"])
def test_trial_d_never_overlooks_c_or_existing_claim(tmp_path, trial_d, case):
    source = tmp_path/host.TRIAL_C
    if case == "wrong_pin":
        (source/"RUN.lock").write_bytes(host._pin(PIN))
    elif case == "extra":
        (source/"ledger.db-journal").touch()
    elif case == "stop":
        (source/"STOP").touch()
    elif case == "unprotected":
        (source/"depth.db").unlink()
    elif case == "late":
        trial_d.during = lambda: (source/"ANCHOR").write_bytes(b"changed")
    else:
        trial_d.root.mkdir()
    assert host.main() == 2
    if case == "late":
        trial.paper.report_stop.assert_called_once()
    elif case == "claim":
        assert not list(trial_d.root.iterdir())
    else:
        assert not trial_d.root.exists()


@pytest.fixture
def trial_e(tmp_path, trial_d):
    for earlier in host.D_ARCHIVES:
        folder = tmp_path/earlier
        folder.mkdir()
        for name in (*host.TRIAL_FILES, "ANCHOR.next"):
            raw = {"RUN.lock": host._pin(host.TRIAL_D_PIN),
                   "ANCHOR": b"1"*64, "ANCHOR.next": b"2"*64}.get(name, b"static")
            (folder/name).write_bytes(raw)
    trial_d.root = tmp_path/host.TRIAL_E
    trial_d.option = host.sys.argv[3] = "--trial-e"
    return trial_d


def test_new_pair_preserves_closed_pair_and_reserves_only_paper(tmp_path, trial_e, monkeypatch):
    files = [f for name in host.D_ARCHIVES for f in (tmp_path/name).iterdir()]
    before = {f: (f.read_bytes(), f.stat().st_mtime_ns) for f in files}
    opened = []
    current = history._open

    def hold(path):
        opened.append(path)
        return current(path)

    monkeypatch.setattr(history, "_open", hold)

    def during():
        assert set(files).issubset(opened)
        assert trial.diagnostics.current.get().mode == "trial_e"
        trial_e.ports[1].__enter__.return_value.close.assert_called_once()
        trial_e.ports[0].__enter__.return_value.close.assert_not_called()
        host.check_waiting(trial_e.root)

    trial_e.during = during
    assert host.main() == 0
    assert (trial_e.root/"RUN.lock").read_bytes() == host._pin(PIN)
    assert not (trial_e.root/"ANCHOR.next").exists()
    assert host.main() == 2
    assert {f: (f.read_bytes(), f.stat().st_mtime_ns) for f in files} == before


@pytest.mark.parametrize("archive", host.D_ARCHIVES)
@pytest.mark.parametrize("fault", [
    "stop", "pin", "emergency", "extra", "missing", "aliased", "changed", "stage",
    "early", "handoff", "late", "waiting",
])
def test_e_refuses_changed_or_stopped_archives(tmp_path, trial_e, archive, fault, capsys):
    folder = tmp_path/archive
    path = folder/"ANCHOR.next"

    def change():
        path.write_bytes(b"3"*64)

    if fault == "stop":
        (folder/"STOP").touch()
    elif fault == "pin":
        (folder/"RUN.lock").write_bytes(host._pin(PIN))
    elif fault == "emergency":
        (folder/"RUN.lock").write_bytes(host._pin(host.TRIAL_D_PIN)+b"EMERGENCY\n")
    elif fault == "extra":
        (folder/"market.db-journal").touch()
    elif fault == "missing":
        path.unlink()
    elif fault == "aliased":
        (tmp_path/"alias").hardlink_to(path)
    elif fault == "changed":
        (folder/"depth.db").write_bytes(b"change")
    elif fault == "stage":
        change()
    elif fault == "early":
        host._prepare.side_effect = change
    elif fault == "handoff":
        trial_e.before = change
    elif fault == "late":
        trial_e.during = change
    else:
        def stopped():
            (folder/"STOP").touch()
            host.check_waiting(trial_e.root)
        trial_e.during = stopped

    assert host.main() == 2
    if fault in ("late", "waiting"):
        trial.paper.report_stop.assert_called_once()
    elif fault == "handoff":
        assert not list(trial_e.root.iterdir())
    else:
        assert not trial_e.root.exists()
        report = json.loads(capsys.readouterr().out.splitlines()[-1])
        assert report["mode"] == "trial_e" and report["release"] == "M13-72"
        assert not report["restart_authorised"] and str(tmp_path) not in str(report)


@pytest.mark.parametrize("case", ["same", "format", "length", "existing", "older", "crossed"])
def test_no_repair_of_prior_or_active_state(tmp_path, trial_e, case):
    if case == "existing":
        trial_e.root.mkdir()
    elif case == "older":
        (tmp_path/host.TRIAL_C/"ANCHOR.next").write_bytes(b"2"*64)
    elif case == "crossed":
        def crossed():
            ticket = host.os.environ[host.GATE]
            host.os.environ[host.GATE] = ticket.replace("trial-e.", "trial-d.")
        trial_e.before = crossed
    else:
        value = {"same": b"1"*64, "format": b"z"*64, "length": b"2"*63}[case]
        for name in host.D_ARCHIVES:
            (tmp_path/name/"ANCHOR.next").write_bytes(value)
    assert host.main() == 2
    trial.paper.run_session.assert_not_called()
    assert not (trial_e.root/"RUN.lock").exists()


@pytest.mark.parametrize("case", ["held", "vacant", "error", "wrong", "stop"])
def test_read_only_lease_probe_requires_conflict_on_writer_byte(trial_e, monkeypatch, case):
    root = trial_e.root
    root.mkdir()
    path = root/"RUN.lock"
    raw = host._pin(PIN)
    path.write_bytes(raw)
    if case == "stop":
        (root/"STOP").touch()
    operations = []

    def region(fd, *, acquire, offset):
        assert os.path.samestat(os.fstat(fd), path.stat())
        operations.append((acquire, offset))
        if case == "error":
            raise PermissionError()
        return case == "vacant"

    monkeypatch.setattr(host, "_region", region)
    if case == "held":
        host.require_writer(root, PIN)
    else:
        with pytest.raises((ValueError, PermissionError)):
            host.require_writer(root, "1"*40 if case == "wrong" else PIN)
    if case in ("stop", "wrong"):
        assert not operations
    else:
        assert operations == [(True, 256)]+([(False, 256)] if case == "vacant" else [])
    assert path.read_bytes() == raw
