"""Verify the lab launcher without real Git, installs, sockets, child processes or accounts."""

import hashlib
import json
import os
import runpy
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, call

import pytest

from scripts import windows_forward as paper
from scripts import windows_lab as lab
from scripts import windows_observer as observer

PIN = "a"*40


def _state(root):
    return {p.name: (p.stat().st_mtime_ns, p.read_bytes()) for p in root.iterdir()}


@pytest.fixture
def trial(tmp_path, monkeypatch):
    root = tmp_path/("Lab-"+PIN[:32])
    backend = root/"backend"
    scripts = backend/"scripts"
    scripts.mkdir(parents=True)
    (root/".git").mkdir()
    (scripts/"windows_forward.py").write_bytes(paper.SCRIPT.read_bytes())
    (scripts/"windows_lab.py").write_bytes(lab.SCRIPT.read_bytes())
    # Simulated paper state is separate and contains no actual session data.
    state = tmp_path/paper.STATE
    state.mkdir()
    (state/"RUN.lock").write_bytes(paper._pin(PIN))
    (state/"ANCHOR").write_bytes(b"1"*64)
    (state/"ledger.db").write_bytes(b"simulation")
    (state/"market.db").write_bytes(b"synthetic")
    (state/"depth.db").write_bytes(b"synthetic")
    scenario = SimpleNamespace(root=root, backend=backend, scripts=scripts, state=state,
                               child=MagicMock(), verified=[], calls=[], fault=None,
                               live=True, free=lab.SETUP_SPACE+100)
    scenario.child.__enter__.return_value = scenario.child
    scenario.child.wait.return_value = scenario.child.poll.return_value = 0
    host = SimpleNamespace(platform="win32", argv=["windows_lab.py", "--revision", PIN],
                           flags=SimpleNamespace(isolated=True, no_site=True),
                           dont_write_bytecode=True, executable=sys.executable,
                           addaudithook=Mock())
    monkeypatch.setattr(lab, "SCRIPT", scripts/"windows_lab.py")
    monkeypatch.setattr(lab, "sys", host)
    monkeypatch.setattr(paper, "_supervised", lambda: scenario.live)
    monkeypatch.setattr(paper.shutil, "disk_usage", lambda _: SimpleNamespace(free=scenario.free))
    for key in ("PYTHONPATH", "GITHUB_TOKEN", paper.GATE, observer.GATE, "AUTOTRADER_DATABASE_URL"):
        monkeypatch.setenv(key, "PRIVATE")

    def verify(path, revision, *, prepared):
        assert path == root and not host.addaudithook.called
        scenario.verified.append(prepared)
        if revision != PIN or scenario.fault == ("recheck" if prepared else "initial"):
            raise ValueError("PRIVATE")

    # Load the exact pre-existing pin checks without executing the Windows bootstrap.
    guard = SimpleNamespace(_verify=verify, _environment=observer._environment,
                            _profile=lambda: tmp_path, _stamp=lambda: (21, 22),
                            _elapsed=Mock(return_value=0.5), STARTUP=60)
    scenario.guard = guard
    monkeypatch.setattr(paper, "_bootstrap", lambda: guard)
    loader = SimpleNamespace(exec_module=Mock())
    spec = SimpleNamespace(loader=loader)
    util = SimpleNamespace(spec_from_file_location=Mock(return_value=spec),
                           module_from_spec=Mock(return_value=paper))
    monkeypatch.setattr(lab, "importlib", SimpleNamespace(util=util))
    for name in ("preflight", "_lock", "_seal_stop", "launch", "main"):
        monkeypatch.setattr(paper, name, Mock(side_effect=AssertionError("writer invoked")))

    def setup(cmd, **kw):
        scenario.calls.append(cmd)
        assert kw["check"] and kw["cwd"] == backend and 0 < kw["timeout"] <= 900
        assert all(kw[key] == subprocess.DEVNULL for key in ("stdin", "stdout", "stderr"))
        assert "PRIVATE" not in kw["env"].values() and lab.GATE not in kw["env"]
        if scenario.fault == len(scenario.calls):
            raise subprocess.CalledProcessError(1, cmd, stderr=b"PRIVATE")
        if scenario.fault == "shrinking":
            scenario.free = lab.SETUP_SPACE-1
        if len(scenario.calls) == 2 and scenario.fault == "emergency":
            (state/"STOP").touch()

    scenario.spawn = Mock(return_value=scenario.child)
    runner = SimpleNamespace(run=setup, Popen=scenario.spawn, DEVNULL=subprocess.DEVNULL)
    monkeypatch.setattr(lab, "subprocess", runner)
    yield scenario
    for name in ("preflight", "_lock", "_seal_stop", "launch", "main"):
        getattr(paper, name).assert_not_called()


def test_child_uses_fixed_reader_hash_locked_install_and_independent_gate(trial, capsys):
    assert lab.BOOTSTRAP == hashlib.sha256(
        paper.SCRIPT.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    before = _state(trial.state)
    assert lab.main() == 0
    assert trial.verified == [False, True]
    venv, pip = trial.calls
    assert venv == (sys.executable, "-I", "-B", "-S", "-m", "venv", ".venv")
    assert pip[0] == str(trial.backend/".venv/Scripts/python.exe")
    assert {"--isolated", "--only-binary=:all:", "--no-cache-dir", "--require-hashes",
            "--no-input", "--no-deps"} <= set(pip)
    assert pip[-2:] == ("-r", "requirements.lock")
    trial.spawn.assert_called_once()
    args, kw = trial.spawn.call_args
    assert args == ([sys.executable, *lab.FLAGS, "-c", lab.CHILD, "--reader"],)
    assert kw["cwd"] == trial.backend and "PRIVATE" not in kw["env"].values()
    assert kw["env"][lab.GATE] == f"{os.getpid()} {PIN} 21 22"
    assert paper.GATE not in kw["env"] and observer.GATE not in kw["env"]
    assert "PRIVATE" not in capsys.readouterr().out
    assert _state(trial.state) == before


def test_never_follow_an_original_run_even_if_its_pin_matches(trial):
    assert paper.STATE == "AutoTrader-M13-Trial-A"
    legacy = trial.root.parent/"AutoTrader-M13-Forward-v1"
    trial.state.rename(legacy)
    before = _state(legacy)
    assert lab.main() == 2
    assert not trial.calls and not trial.state.exists()
    trial.spawn.assert_not_called()
    assert _state(legacy) == before


@pytest.mark.parametrize("fault", [
    "platform", "isolation", "site", "bytecode", "checkout", "initial", "recheck", "wrong-pin",
    "cache", "altered", "large", "loader", "root", "missing-pin", "extra", "paper", 1, 2,
])
def test_unverified_host_or_checkout_cannot_launch(trial, fault, capsys):
    trial.fault = fault
    host = lab.sys
    helper = trial.scripts/"windows_forward.py"
    if fault == "platform":
        host.platform = "linux"
    elif fault == "isolation":
        host.flags.isolated = False
    elif fault == "site":
        host.flags.no_site = False
    elif fault == "bytecode":
        host.dont_write_bytecode = False
    elif fault == "wrong-pin":
        host.argv[-1] = "main"
    elif fault == "missing-pin":
        host.argv.pop()
    elif fault == "extra":
        host.argv.append("--reader")
    elif fault == "paper":
        host.argv[1] = "--paper"
    elif fault == "cache":
        (trial.scripts/"__pycache__").mkdir()
    elif fault == "large":
        helper.write_bytes(b" "*32768)
    elif fault == "altered":
        helper.write_bytes(b"PRIVATE")
    elif fault == "loader":
        lab.importlib.util.spec_from_file_location.return_value = None
    elif fault == "checkout":
        (trial.root/".git").rmdir()
    elif fault == "root":
        trial.guard._profile = lambda: trial.root
    before = _state(trial.state)
    assert lab.main() == 2 and _state(trial.state) == before
    trial.spawn.assert_not_called()
    if fault not in (1, 2, "recheck"):
        assert not trial.calls
    if fault in ("large", "altered", "cache", "wrong-pin"):
        lab.importlib.util.spec_from_file_location.assert_not_called()
    logged = capsys.readouterr()
    assert not logged.err and "PRIVATE" not in logged.out and str(trial.root) not in logged.out


@pytest.mark.parametrize("fault", [
    "state", "blank", "pin", "empty", "anchor", "stop", "stop-dir", "latched",
    "extra", "link", "space", "emergency",
])
def test_source_is_never_created_repaired_locked_or_restarted(trial, fault):
    state = trial.state
    trial.fault = fault
    if fault == "state":
        state.rename(trial.root.parent/"missing")
    elif fault == "blank":
        for p in state.iterdir():
            p.unlink()
    elif fault == "pin":
        (state/"RUN.lock").write_bytes(paper._pin("d"*40))
    elif fault == "empty":
        (state/"ledger.db").write_bytes(b"")
    elif fault == "anchor":
        (state/"ANCHOR").unlink()
    elif fault == "stop":
        (state/"STOP").touch()
    elif fault == "stop-dir":
        (state/"STOP").mkdir()
    elif fault == "latched":
        (state/"RUN.lock").write_bytes(paper._pin(PIN)+b"EMERGENCY\n")
    elif fault == "extra":
        (state/"unexpected").touch()
    elif fault == "link":
        os.link(state/"ledger.db", trial.root/"other")
    elif fault == "space":
        trial.free = paper.FREE-1
    before = _state(state) if fault not in ("state", "stop-dir") else None
    assert lab.main() == 2
    trial.spawn.assert_not_called()
    if fault == "state":
        assert not state.exists()
    elif fault == "stop-dir":
        assert (state/"STOP").is_dir()
    else:
        after = _state(state)
        if fault == "emergency":
            assert len(trial.calls) == 2 and after.pop("STOP")[1] == b""
        assert after == before
    if fault != "emergency":
        assert not trial.calls


@pytest.mark.parametrize("fault", [
    "none", "argv", "pid", "env", "expired", "gate", "revision", "cwd", "orphan", "tampered",
])
def test_child_checks_fresh_parent_context_before_disabling_spawns(trial, fault, monkeypatch):
    assert lab.main() == 0
    env = trial.spawn.call_args.kwargs["env"].copy()
    lab.sys.argv = ["horizon_lab.py", "--reader"]
    monkeypatch.setattr(lab, "os", SimpleNamespace(path=os.path, getppid=os.getpid, environ=env))
    monkeypatch.chdir(trial.backend if fault != "cwd" else trial.root)
    if fault == "argv":
        lab.sys.argv.append("--paper")
    if fault == "pid":
        lab.os.getppid = lambda: -1
    if fault == "env":
        env["AUTOTRADER_DATABASE_URL"] = "PRIVATE"
    if fault == "expired":
        trial.guard._elapsed.return_value = trial.guard.STARTUP
    if fault == "gate":
        del env[lab.GATE]
    if fault == "revision":
        env[lab.GATE] = env[lab.GATE].replace(PIN, "c"*40)
    if fault == "orphan":
        trial.live = False
    if fault == "tampered":
        (trial.state/"STOP").touch()
    before = _state(trial.state)
    if fault == "none":
        assert lab.preflight() == (trial.state, PIN)
        assert trial.verified == [False, True, True]
        trial.guard._elapsed.assert_called_once_with((21, 22))
        lab.sys.addaudithook.assert_called_once_with(lab._deny_process)
    else:
        with pytest.raises(ValueError):
            lab.preflight()
        lab.sys.addaudithook.assert_not_called()
    assert _state(trial.state) == before


@pytest.mark.parametrize("fault", ["failed", "interrupt", "bad-exit", "timeout", "spawn"])
def test_child_failure_and_bounded_shutdown_do_not_touch_paper_state(trial, fault, capsys):
    child = trial.child
    if fault == "failed":
        child.wait.return_value = child.poll.return_value = 2
    elif fault == "spawn":
        trial.spawn.side_effect = OSError("PRIVATE")
    else:
        result = 0 if fault == "interrupt" else 2
        second = subprocess.TimeoutExpired(["PRIVATE"], 6) if fault == "timeout" else result
        child.wait.side_effect = [KeyboardInterrupt(), second]
        child.poll.return_value = None if fault == "timeout" else result
    before = _state(trial.state)
    assert lab.main() == (0 if fault == "interrupt" else 2)
    assert _state(trial.state) == before
    if fault in ("interrupt", "timeout", "bad-exit"):
        assert child.wait.call_args_list == [call(), call(timeout=6)]
    if fault == "timeout":
        child.kill.assert_called_once_with()
    else:
        child.kill.assert_not_called()
    assert "PRIVATE" not in capsys.readouterr().out


def test_audit_hooks_use_loopback_without_real_socket_or_process_calls(monkeypatch):
    # Intercept registration so these tests never install process-wide hooks.
    hooks = []
    launch = Mock()
    monkeypatch.setattr(sys, "addaudithook", hooks.append)
    monkeypatch.setattr(sys, "path", sys.path.copy())
    monkeypatch.setattr(runpy, "run_module", launch)
    exec(lab.CHILD, {})
    launch.assert_called_once_with("scripts.horizon_lab", run_name="__main__", alter_sys=True)
    assert sys.path[-2:] == [str(Path.cwd()), str(Path.cwd()/".venv/Lib/site-packages")]
    hook, = hooks
    for event in ("socket.connect", "socket.bind", "socket.sendto"):
        hook(event, (None, ("127.0.0.1", 8766)))
        for address in ("example", ("0.0.0.0", 8766), ("192.0.2.1", 443), ("::1", 8766)):
            with pytest.raises(PermissionError):
                hook(event, (None, address))
    for event in ("socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr"):
        with pytest.raises(PermissionError):
            hook(event, ())
    for event in ("subprocess.Popen", "os.system", "os.startfile"):
        hook(event, ())  # Git checkout verification must run before the process ban.
        with pytest.raises(PermissionError):
            lab._deny_process(event, ())
    lab._deny_process("open", ())


@pytest.mark.parametrize("shrinking", [False, True])
def test_setup_protects_running_writers_disk_reserve(trial, shrinking):
    before = _state(trial.state)
    assert lab.SETUP_SPACE >= paper.FREE+1024**3
    if shrinking:
        trial.fault = "shrinking"
    else:
        trial.free = lab.SETUP_SPACE-1
    assert lab.main() == 2
    assert len(trial.calls) == int(shrinking)
    trial.spawn.assert_not_called()
    assert _state(trial.state) == before


def _paired_state(trial):
    base = trial.root.parent
    for name in (paper.LINKED, paper.TRIAL_B, paper.TRIAL_C, paper.STATE+"-Checkpoint",
                 "AutoTrader-M13-Forward-v1", "AutoTrader-M13-Checkpoint-1234"):
        (base/name).mkdir()
    state = base/paper.TRIAL_D
    state.mkdir()
    for p in trial.state.iterdir():
        (state/p.name).write_bytes(p.read_bytes())
    return state


def test_prepare_d_before_collection_and_follow_without_reinstall(trial, monkeypatch):
    lab.sys.argv.append("--prepare-d")
    assert lab.main() == 0
    assert len(trial.calls) == 2 and trial.verified == [False, True]
    trial.spawn.assert_not_called()
    state = _paired_state(trial)
    assert lab.main() == 2
    before = _state(state)
    lab.sys.argv[-1] = "--follow-d"
    assert lab.main() == 0
    assert len(trial.calls) == 2
    trial.spawn.assert_called_once()
    args, kw = trial.spawn.call_args
    assert args[0][-1] == "--reader-d" and kw["creationflags"] == 0x4000
    env = kw["env"].copy()
    assert env[lab.GATE].endswith(".trial-d")
    monkeypatch.setattr(lab, "os", SimpleNamespace(path=os.path, getppid=os.getpid, environ=env))
    monkeypatch.chdir(trial.backend)
    lab.sys.argv = ["horizon_lab.py", "--reader-d"]
    assert lab.preflight() == (state, PIN)
    assert _state(state) == before


@pytest.mark.parametrize("fault", ["absent", "pin", "latched", "stop", "ancestor", "hardlink"])
def test_paired_lab_rejects_mismatched_or_stopped_writer(trial, fault):
    lab.sys.argv.append("--follow-d")
    state = _paired_state(trial)
    if fault == "absent":
        state.rename(state.parent/"unknown")
    elif fault == "pin":
        (state/"RUN.lock").write_bytes(paper._pin("d"*40))
    elif fault == "latched":
        (state/"RUN.lock").write_bytes(paper._pin(PIN)+b"EMERGENCY\n")
    elif fault == "stop":
        (state/"STOP").touch()
    elif fault == "ancestor":
        (state.parent/paper.TRIAL_C/"STOP").touch()
    else:
        os.link(state/"ledger.db", trial.root/"other")
    assert lab.main() == 2 and not trial.calls
    trial.spawn.assert_not_called()


def _before_e(trial):
    prior = _paired_state(trial)
    (prior/"ANCHOR.next").write_bytes(b"2"*64)
    archive = prior.with_name(prior.name+"-Checkpoint")
    archive.mkdir()
    for path in prior.iterdir():
        (archive/path.name).write_bytes(path.read_bytes())
    return prior, archive


def _new_writer(trial):
    path = trial.root.parent/paper.TRIAL_E
    path.mkdir()
    for file in trial.state.iterdir():
        (path/file.name).write_bytes(file.read_bytes())
    return path


def test_e_separate_prepare_and_verified_attach_without_provider_checks(trial, monkeypatch):
    prior, archive = _before_e(trial)
    originals = _state(prior), _state(archive)
    lab.sys.argv.append("--prepare-e")
    assert lab.main() == 0
    assert len(trial.calls) == 2 and trial.verified == [False, True]
    assert not (trial.root.parent/paper.TRIAL_E).exists()
    trial.spawn.assert_not_called()
    state = _new_writer(trial)
    assert lab.main() == 2
    for name in paper.PROVIDER_JOURNALS:
        (state/name).touch()
    before = _state(state)
    lab.sys.argv[-1] = "--follow-e"

    def check_writer(root, revision):
        assert root == state and revision == PIN
        with pytest.raises(paper.PublicationBusy), paper.publication(root, revision):
            pytest.fail("unprotected writer check")

    verify = Mock(side_effect=check_writer)
    monkeypatch.setattr(paper, "require_writer", verify)
    original_plain = paper._plain

    def observe(path, **options):
        assert path.parent != state or path.name not in paper.PROVIDER_JOURNALS
        return original_plain(path, **options)

    monkeypatch.setattr(paper, "_plain", observe)
    assert lab.main() == 0 and len(trial.calls) == 2
    verify.assert_called_once_with(state, PIN)
    trial.spawn.assert_called_once()
    args, kw = trial.spawn.call_args
    assert args[0][-1] == "--reader-e" and kw["creationflags"] == 0x4000
    env = kw["env"].copy()
    assert env[lab.GATE].endswith(".trial-e")
    assert paper.GATE not in env
    monkeypatch.setattr(lab, "os", SimpleNamespace(path=os.path, getppid=os.getpid, environ=env))
    monkeypatch.chdir(trial.backend)
    lab.sys.argv = ["horizon_lab.py", "--reader-e"]
    assert lab.preflight() == (state, PIN)
    assert verify.call_args_list == [call(state, PIN), call(state, PIN)]
    lab.sys.addaudithook.assert_called_once_with(lab._deny_process)
    assert _state(state) == before
    assert (_state(prior), _state(archive)) == originals


@pytest.mark.parametrize("case", [
    "ancestor", "checkpoint", "missing", "wrong_reader", "already_claimed",
])
def test_e_prepare_rejects_unverified_context_before_setup(trial, case, monkeypatch):
    prior, archive = _before_e(trial)
    if case == "ancestor":
        (prior/"STOP").touch()
    elif case == "checkpoint":
        (archive/"STOP").touch()
    elif case == "missing":
        archive.rename(archive.with_name("unavailable"))
    elif case == "wrong_reader":
        renamed = trial.root.rename(trial.root.with_name("Lab-"+"d"*32))
        monkeypatch.setattr(lab, "SCRIPT", renamed/"backend/scripts/windows_lab.py")
        trial.guard._verify = Mock()
    else:
        (trial.root.parent/paper.TRIAL_E).mkdir()
    lab.sys.argv.append("--prepare-e")
    assert lab.main() == 2 and not trial.calls
    trial.spawn.assert_not_called()


@pytest.mark.parametrize("case", [
    "absent", "pin", "latched", "stop", "checkpoint", "hardlink", "staged", "expired",
])
def test_e_follow_requires_fresh_verified_writer(trial, case, monkeypatch):
    prior, archive = _before_e(trial)
    state = _new_writer(trial)
    verify = Mock(side_effect=ValueError("no active writer") if case == "expired" else None)
    monkeypatch.setattr(paper, "require_writer", verify)
    if case == "absent":
        state.rename(state.with_name("unavailable"))
    elif case == "pin":
        (state/"RUN.lock").write_bytes(paper._pin("d"*40))
    elif case == "latched":
        (state/"RUN.lock").write_bytes(paper._pin(PIN)+b"EMERGENCY\n")
    elif case == "stop":
        (state/"STOP").touch()
    elif case == "checkpoint":
        (archive/"STOP").touch()
    elif case == "hardlink":
        os.link(state/"ledger.db", trial.root/"other")
    elif case == "staged":
        (state/"ANCHOR.next").write_bytes(b"3"*64)
    lab.sys.argv.append("--follow-e")
    originals = _state(prior), _state(archive)
    assert lab.main() == 2 and not trial.calls
    trial.spawn.assert_not_called()
    assert originals == (_state(prior), _state(archive))
    if case == "expired":
        verify.assert_called_once_with(state, PIN)


@pytest.mark.parametrize("reader,token", [
    ("--reader-d", ".trial-e"), ("--reader-e", ".trial-d"), ("--reader-e", ""),
    ("--reader", ".trial-e"), ("--reader-e", ".trial-d.trial-e"),
    ("--reader-f", ".trial-f"),
])
def test_reader_rejects_crossed_trial_before_access(trial, reader, token, monkeypatch):
    lab.sys.argv = ["horizon_lab.py", reader]
    monkeypatch.setenv(lab.GATE, f"{os.getpid()} {PIN} 21 22{token}")
    with pytest.raises(ValueError):
        lab.preflight()
    assert not trial.verified
    lab.sys.addaudithook.assert_not_called()


def test_e_reader_refuses_writer_lost_after_parent_verification(trial, monkeypatch):
    _before_e(trial)
    _new_writer(trial)
    monkeypatch.setattr(paper, "require_writer", Mock(side_effect=[None, ValueError()]))
    lab.sys.argv.append("--follow-e")
    assert lab.main() == 0
    env = trial.spawn.call_args.kwargs["env"]
    monkeypatch.setattr(lab, "os", SimpleNamespace(path=os.path, getppid=os.getpid, environ=env))
    monkeypatch.chdir(trial.backend)
    lab.sys.argv = ["horizon_lab.py", "--reader-e"]
    with pytest.raises(ValueError):
        lab.preflight()
    lab.sys.addaudithook.assert_not_called()


@pytest.mark.parametrize("case", ["setup", "lease", "spawn", "handled", "unexpected"])
def test_e_supervisor_reports_only_unhandled_faults(trial, case, monkeypatch, capsys):
    _before_e(trial)
    lab.sys.argv.append("--prepare-e" if case == "setup" else "--follow-e")
    if case == "setup":
        trial.fault = 1
    else:
        _new_writer(trial)
        fault = PermissionError("PRIVATE") if case == "lease" else None
        monkeypatch.setattr(paper, "require_writer", Mock(side_effect=fault))
        if case == "spawn":
            trial.spawn.side_effect = OSError("PRIVATE")
        trial.child.wait.return_value = 2 if case == "handled" else 19
    assert lab.main() == 2
    text = capsys.readouterr().out
    assert "PRIVATE" not in text and str(trial.root) not in text
    lines = [line for line in text.splitlines() if line.startswith("{")]
    if case == "handled":
        assert not lines
        return
    assert len(lines) == 1
    report = json.loads(lines[0])
    assert report["release"] == "M13-72" and report["scope"] == "m13_lab_stop"
    assert not report["restart_authorised"] and report["reason"] == "supervisor"
    assert report["stage"] == {"setup": "package_setup", "lease": "checkout_or_paper_history"
                               }.get(case, "local_reader")
    assert report.get("child_exit") == (19 if case == "unexpected" else None)


def test_e_follow_rejects_inaccessible_pending_marker(trial, monkeypatch):
    _before_e(trial)
    state = _new_writer(trial)
    real = Path.lstat

    def deny(path, *args, **kwargs):
        if path == state/"ANCHOR.next":
            raise PermissionError("private")
        return real(path, *args, **kwargs)

    monkeypatch.setattr(Path, "lstat", deny)
    monkeypatch.setattr(paper, "require_writer", Mock())
    lab.sys.argv.append("--follow-e")
    assert lab.main() == 2
    trial.spawn.assert_not_called()
    paper.require_writer.assert_not_called()
