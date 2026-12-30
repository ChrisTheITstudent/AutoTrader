"""Exercise the supervised Windows handoff with no installation, credentials or feeds."""

import hashlib
import os
import stat
import subprocess
import sys
import sysconfig
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from scripts import windows_forward as paper
from scripts import windows_observer as guard

PIN = "c" * 40


def _prior(root):
    (root/"RUN.lock").write_bytes(paper._pin(PIN))
    (root/"ledger.db").write_bytes(b"existing")
    (root/"ANCHOR").write_bytes(b"existing")
    for name in ("market.db", "depth.db", "market.sha256"):
        (root/name).write_bytes(b"prior evidence")


@pytest.fixture
def trial(tmp_path, monkeypatch):
    checkout = tmp_path/("Forward-"+"a"*32)
    (checkout/".git").mkdir(parents=True)
    backend = checkout/"backend"
    (backend/"scripts").mkdir(parents=True)
    state = tmp_path/paper.STATE
    state.mkdir()
    previous = tmp_path/guard.MARKER
    previous.write_bytes(b"original one-use marker")
    trial = SimpleNamespace(root=checkout, state=state, backend=backend, setup=[], child=None,
                            verify=[], fault=None, free=paper.FREE+1, live=True, terminal=True)
    tty = SimpleNamespace(isatty=lambda: trial.terminal)
    host = SimpleNamespace(argv=["windows_forward.py", "--revision", PIN, "--resume"],
                           stdin=tty, stdout=tty, stderr=tty, executable=sys.executable)
    monkeypatch.setattr(paper, "SCRIPT", backend/"scripts/windows_forward.py")
    monkeypatch.setattr(paper, "sys", host)
    monkeypatch.setattr(paper, "_lease", None)
    monkeypatch.setattr(paper, "_lock", Mock())
    monkeypatch.setattr(paper, "_supervised", lambda: trial.live)
    monkeypatch.setattr(paper, "getproxies", lambda: {})
    monkeypatch.setattr(paper.shutil, "disk_usage", lambda path: SimpleNamespace(free=trial.free))
    monkeypatch.setenv("AUTOTRADER_DATABASE_URL", "PRIVATE")
    monkeypatch.setenv("PYTHONPATH", "PRIVATE")
    monkeypatch.setenv("GITHUB_TOKEN", "PRIVATE")
    monkeypatch.setenv(guard.GATE, "PRIVATE")

    def verify(root, revision, *, prepared):
        assert root == checkout and revision == PIN
        trial.verify.append(prepared)
        if trial.fault == ("recheck" if prepared else "checkout"):
            raise ValueError("PRIVATE")

    helper = SimpleNamespace(_profile=lambda: tmp_path, _environment=guard._environment,
                             _stamp=lambda: (123, 456), _elapsed=lambda stamp: 1,
                             STARTUP=60, _verify=verify)
    monkeypatch.setattr(paper, "_bootstrap", lambda: helper)

    def setup(cmd, **kw):
        assert kw["check"] and kw["cwd"] == backend and kw["timeout"] <= 900
        assert "PRIVATE" not in kw["env"].values() and paper.GATE not in kw["env"]
        assert all(kw[s] == subprocess.DEVNULL for s in ("stdin", "stdout", "stderr"))
        trial.setup.append(cmd)
        if trial.fault == len(trial.setup):
            raise subprocess.CalledProcessError(2, cmd, stderr=b"PRIVATE")
        if len(trial.setup) == 3:
            if trial.fault == "emergency":
                (state/"STOP").touch()
            elif trial.fault == "switch":
                _prior(state)
            elif trial.fault == "redirect":
                state.rename(tmp_path/"replaced")
                state.mkdir()

    def spawn(cmd, **kw):
        assert kw["cwd"] == backend and "PRIVATE" not in kw["env"].values()
        trial.child = cmd, kw["env"]
        if trial.fault == "complete":
            _prior(state)
        result = 2 if trial.fault == "failed" else 0
        return Mock(**{"wait.return_value": result, "poll.return_value": result})

    monkeypatch.setattr(subprocess, "run", setup)
    monkeypatch.setattr(subprocess, "Popen", spawn)
    yield trial
    if paper._lease is not None:
        paper._lease[2].close()
    assert previous.read_bytes() == b"original one-use marker"


def _child(trial, monkeypatch):
    cmd, env = trial.child
    monkeypatch.chdir(trial.backend)
    monkeypatch.setattr(paper.sys, "argv", ["forward_paper.py", *cmd[-3:]])
    monkeypatch.setattr(paper, "os", SimpleNamespace(**{**vars(os), "environ": env.copy(),
                                                       "getppid": os.getpid}))
    monkeypatch.setattr(paper, "_lock", Mock())


def test_hash_pin_and_no_unverified_entry():
    raw = guard.SCRIPT.read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(raw).hexdigest() == paper.GUARD_SHA256
    with pytest.raises(ValueError):
        paper.guard_state(guard.SCRIPT.parent)
    if sys.platform != "win32":
        with pytest.raises(ValueError):
            paper._bootstrap()


def test_fresh_bootstrap_and_verified_dependencies(trial, capsys):
    trial.state.rmdir()
    paper.sys.argv[-1] = "--new"
    trial.fault = "complete"
    assert paper.main() == 0
    assert trial.verify == [False, True, True]
    venv, pip, check = trial.setup
    assert venv == (sys.executable, "-I", "-B", "-S", "-m", "venv", ".venv")
    assert {"--require-hashes", "--no-deps", "--only-binary=:all:", "--isolated",
            "--no-input", "--no-cache-dir"} <= set(pip)
    assert pip[-2:] == ("-r", "requirements.lock")
    assert check == (sys.executable, *paper.FLAGS, "-c", paper.CHECK)
    cmd, env = trial.child
    assert cmd == [sys.executable, *paper.FLAGS, "-c", paper.CHILD, "--revision", PIN, "--paper"]
    assert env[paper.GATE] == f"{os.getpid()} {PIN} 123 456 start"
    assert paper.main() == 2 and len(trial.setup) == 3
    log = capsys.readouterr()
    assert not log.err and "PRIVATE" not in log.out and str(trial.root) not in log.out


@pytest.mark.parametrize("fault", [
    1, 2, 3, "checkout", "recheck", "emergency", "switch", "redirect", "wrong-pin",
    "no-pin", "extra-option", "low-space", "wrong-folder", "changed-guard",
])
def test_refuse_launch(trial, fault, monkeypatch, capsys):
    trial.state.rmdir()
    paper.sys.argv[-1] = "--new"
    trial.fault = fault
    if fault == "wrong-pin":
        paper.sys.argv[2] = "main"
    if fault == "no-pin":
        paper.sys.argv.pop()
    if fault == "extra-option":
        paper.sys.argv.append("--live")
    if fault == "low-space":
        trial.free = paper.FREE-1
    if fault == "wrong-folder":
        monkeypatch.setattr(paper, "SCRIPT", trial.root/"scripts/windows_forward.py")
    if fault == "changed-guard":
        monkeypatch.setattr(paper, "_bootstrap", Mock(side_effect=ValueError("PRIVATE")))
    assert paper.main() == 2 and trial.child is None
    log = capsys.readouterr()
    assert "PRIVATE" not in log.out and str(trial.root) not in log.out


@pytest.mark.parametrize("fault", [
    "anchor", "ledger", "pin", "revision", "empty", "surprise", "nested", "link",
    "stop", "directory-stop", "partial", "database-only", "junction",
])
def test_refuse_damaged_state_before_setup(trial, fault):
    state = trial.state
    _prior(state)
    if fault == "anchor":
        (state/"ANCHOR").unlink()
        (state/"ANCHOR.next").touch()
    elif fault == "ledger":
        (state/"ledger.db").unlink()
    elif fault == "pin":
        (state/"RUN.lock").unlink()
    elif fault == "revision":
        (state/"RUN.lock").write_bytes(paper._pin("d"*40))
    elif fault == "empty":
        (state/"ledger.db").write_bytes(b"")
    elif fault == "surprise":
        (state/"unrelated").touch()
    elif fault == "nested":
        (state/"ANCHOR.next").mkdir()
    elif fault == "link":
        os.link(state/"ledger.db", trial.root/"other")
    elif fault == "stop":
        (state/"STOP").touch()
    elif fault == "directory-stop":
        (state/"STOP").mkdir()
    elif fault in ("partial", "database-only"):
        keep = "RUN.lock" if fault == "partial" else "market.db"
        for p in state.iterdir():
            if p.name != keep:
                p.unlink()
    elif fault == "junction":
        other = state.rename(trial.root.parent/"elsewhere")
        try:
            state.symlink_to(other, target_is_directory=True)
        except OSError:
            pytest.skip("Cannot create a local directory link on this platform")
    assert paper.main() == 2 and trial.child is None and not trial.setup


@pytest.mark.parametrize("existing", [True, False])
def test_child_takes_exclusive_lock_and_requires_initialisation(trial, monkeypatch, existing):
    root = trial.state
    if existing:
        _prior(root)
    else:
        root.rmdir()
        paper.sys.argv[-1] = "--new"
    assert paper.main() == (0 if existing else 2)
    _child(trial, monkeypatch)
    assert paper.preflight(PIN) == root
    paper._lock.assert_called_once()
    assert (root/"RUN.lock").read_bytes() == paper._pin(PIN)
    if not existing:
        with pytest.raises(ValueError):
            paper.guard_state(root)
        _prior(root)
    for sidecar in (*paper.SIDECARS, "ANCHOR.next", "market.next"):
        (root/sidecar).touch()
    paper.guard_state(root)
    with pytest.raises(ValueError):
        paper.preflight(PIN)
    assert (root/"ledger.db").read_bytes() == b"existing"


@pytest.mark.parametrize("fault", [
    "pid", "gate", "revision", "unsafe-env", "expired", "argv", "already-locked",
    "fsync", "stop", "orphan", "race",
])
def test_invalid_handoff(trial, fault, monkeypatch):
    trial.state.rmdir()
    paper.sys.argv[-1] = "--new"
    assert paper.main() == 2
    _child(trial, monkeypatch)
    if fault == "pid":
        monkeypatch.setattr(paper.os, "getppid", lambda: -1)
    elif fault == "gate":
        del paper.os.environ[paper.GATE]
    elif fault == "revision":
        paper.os.environ[paper.GATE] = paper.os.environ[paper.GATE].replace(PIN, "f"*40)
    elif fault == "unsafe-env":
        paper.os.environ["AUTOTRADER_DATABASE_URL"] = "PRIVATE"
    elif fault == "expired":
        monkeypatch.setattr(paper._bootstrap(), "_elapsed", lambda stamp: 60)
    elif fault == "argv":
        paper.sys.argv[-1] = "--live"
    elif fault == "already-locked":
        paper._lock.side_effect = OSError
    elif fault == "fsync":
        monkeypatch.setattr(paper.os, "fsync", Mock(side_effect=OSError))
    elif fault == "stop":
        (trial.state/"STOP").touch()
    elif fault == "orphan":
        trial.live = False
    elif fault == "race":
        _prior(trial.state)
    with pytest.raises((ValueError, OSError)):
        paper.preflight(PIN)
    assert paper._lease is None


@pytest.mark.parametrize("fault", [
    "stop", "space", "orphan", "terminal", "proxy", "anchor", "pin", "redirect", "new-file",
])
def test_tick_guard(trial, fault, monkeypatch):
    _prior(trial.state)
    assert paper.main() == 0
    _child(trial, monkeypatch)
    root = paper.preflight(PIN)
    paper.guard_state(root)
    if fault == "stop":
        (root/"STOP").touch()
    elif fault == "space":
        trial.free = paper.FREE-1
    elif fault == "orphan":
        trial.live = False
    elif fault == "terminal":
        trial.terminal = False
    elif fault == "proxy":
        monkeypatch.setattr(paper, "getproxies", lambda: {"http": "PRIVATE"})
    elif fault == "anchor":
        (root/"ANCHOR").unlink()
    elif fault == "pin":
        (root/"RUN.lock").write_bytes(b"changed")
    elif fault == "redirect":
        root = trial.root
    elif fault == "new-file":
        (root/"unrelated").touch()
    with pytest.raises(ValueError):
        paper.guard_state(root)


@pytest.fixture
def live_state(trial, monkeypatch):
    _prior(trial.state)
    assert paper.main() == 0
    _child(trial, monkeypatch)
    return paper.preflight(PIN)


def _metadata_race(monkeypatch, trial, name, *observations):
    """Simulate an unlink between directory enumeration and a fresh metadata query."""
    target = trial.state/name
    if not target.exists():
        target.touch()
    original = Path.lstat
    seen = []

    def lstat(path):
        if path == trial.state and "redirect" in seen:
            return original(trial.root)
        if path != target:
            return original(path)
        result = observations[len(seen)]  # Unexpected attempts must fail the test.
        seen.append(result)
        if result == "gone":
            path.unlink()
        elif result == "denied":
            raise PermissionError()
        elif result == "stop":
            (trial.state/"STOP").touch()
        elif result == "space":
            trial.free = paper.FREE-1
        elif result in (0, 2, "directory", "reparse"):
            return SimpleNamespace(
                st_mode=stat.S_IFDIR if result == "directory" else stat.S_IFREG,
                st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT if result == "reparse" else 0,
                st_nlink=2 if result == 2 else 0, st_ino=0, st_dev=0,
            )
        return original(path)

    monkeypatch.setattr(Path, "lstat", lstat)
    return seen


@pytest.mark.parametrize("name", ["market.db-journal", "depth.db-journal"])
@pytest.mark.parametrize("after", ["gone", 1, 0, 2, "reparse", "directory", "denied",
                                   "stop", "space", "redirect"])
def test_live_journal_recheck_is_bounded_and_strict(live_state, trial, monkeypatch, name, after):
    seen = _metadata_race(monkeypatch, trial, name, 0, after)
    if after in ("gone", 1):
        paper.guard_state(live_state)
    else:
        with pytest.raises(PermissionError if after == "denied" else ValueError):
            paper.guard_state(live_state)
    assert seen == [0, after]
    assert (live_state/name).exists() == (after != "gone")


@pytest.mark.parametrize("first", [2, "reparse", "directory", "denied"])
def test_live_journal_rejects_unsafe_first_result(live_state, trial, monkeypatch, first):
    seen = _metadata_race(monkeypatch, trial, "market.db-journal", first)
    with pytest.raises(PermissionError if first == "denied" else ValueError):
        paper.guard_state(live_state)
    assert seen == [first]


@pytest.mark.parametrize("name", [
    "RUN.lock", "ANCHOR", "ledger.db", "market.db", "depth.db", "ANCHOR.next",
    "ledger.db-journal", "depth.db-wal", "market.db-shm", "other.db-journal",
])
def test_live_guard_never_rechecks_other_files(live_state, trial, monkeypatch, name):
    seen = _metadata_race(monkeypatch, trial, name, 0)
    with pytest.raises(ValueError):
        paper.guard_state(live_state)
    assert seen == ([] if name == "other.db-journal" else [0])


@pytest.mark.parametrize("reader", [False, True])
def test_preflight_and_reader_keep_strict_link_checks(trial, monkeypatch, reader):
    _prior(trial.state)
    assert paper.main() == 0
    _child(trial, monkeypatch)
    seen = _metadata_race(monkeypatch, trial, "depth.db-journal", 0)
    with pytest.raises(ValueError):
        if reader:
            paper._prior(trial.state, PIN)
        else:
            paper.preflight(PIN)
    assert seen == [0] and paper._lease is None


def test_ctrl_c_permits_bounded_shutdown(trial):
    proc = Mock()
    proc.wait.side_effect = [KeyboardInterrupt(), subprocess.TimeoutExpired([], .25), 0]
    proc.poll.return_value = 0
    assert paper._watch(proc, trial.state, paper._bootstrap(), PIN) == 0
    proc.kill.assert_not_called()


@pytest.mark.parametrize("reason", ["emergency", "timeout"])
def test_watchdog_fails_closed(trial, reason):
    proc = Mock()
    proc.poll.return_value = None
    proc.wait.side_effect = [KeyboardInterrupt(), 2] if reason == "timeout" else [2]
    helper = SimpleNamespace(_stamp=lambda: (0, 0), _elapsed=lambda stamp: 20)
    if reason == "emergency":
        (trial.state/"STOP").touch()
    with pytest.raises(ValueError):
        paper._watch(proc, trial.state, helper, PIN)
    proc.kill.assert_called_once_with()
    assert proc.wait.call_args.kwargs["timeout"] == 5


def test_active_session_blocks_setup_and_prevents_lock_writes(trial):
    _prior(trial.state)
    before = {p: p.read_bytes() for p in trial.state.iterdir()}
    paper._lock.side_effect = OSError
    assert paper.main() == 2 and not trial.setup and trial.child is None
    assert {p: p.read_bytes() for p in trial.state.iterdir()} == before


def test_emergency_has_short_grace_and_permanent_latch(trial):
    _prior(trial.state)
    stop = trial.state/"STOP"
    stop.touch()
    proc = Mock()
    proc.wait.side_effect = [subprocess.TimeoutExpired([], .25), 0]
    proc.poll.return_value = 0
    assert paper._watch(proc, trial.state, paper._bootstrap(), PIN) == 2
    proc.kill.assert_not_called()
    assert stop.exists()
    assert (trial.state/"RUN.lock").read_bytes() == paper._pin(PIN)+b"EMERGENCY\n"
    stop.unlink()  # A missing user-created flag cannot restart a stopped ledger.
    assert paper.main() == 2 and not trial.setup and trial.child is None


def test_emergency_wait_bound_applies_if_stop_file_disappears(trial):
    _prior(trial.state)
    stop = trial.state/"STOP"
    stop.touch()
    proc = Mock()
    proc.poll.return_value = None
    guard = SimpleNamespace(_stamp=lambda: (1, 1), _elapsed=Mock(side_effect=[0, 4]))

    def wait(timeout):
        if timeout < 1:
            stop.unlink()
            raise subprocess.TimeoutExpired([], timeout)
        return 2

    proc.wait.side_effect = wait
    with pytest.raises(ValueError):
        paper._watch(proc, trial.state, guard, PIN)
    proc.kill.assert_called_once_with()
    assert paper.main() == 2 and not trial.setup


def test_preexisting_emergency_blocks_a_later_invocation(trial):
    _prior(trial.state)
    stop = trial.state/"STOP"
    stop.touch()
    assert paper.main() == 2 and not trial.setup
    stop.unlink()
    assert paper.main() == 2 and not trial.setup
    assert (trial.state/"RUN.lock").read_bytes() == paper._pin(PIN)+b"EMERGENCY\n"


@pytest.mark.parametrize("fault", ["valid", "changed", "cache", "proxy", "admin"])
def test_bootstrap_pins_helper_before_loading(tmp_path, monkeypatch, fault):
    script = tmp_path/"windows_forward.py"
    script.touch()
    helper = tmp_path/"windows_observer.py"
    helper.write_bytes(guard.SCRIPT.read_bytes())
    monkeypatch.setattr(paper, "SCRIPT", script)
    monkeypatch.setattr(paper, "sys", SimpleNamespace(platform="win32", pycache_prefix=None))
    shell = SimpleNamespace(IsUserAnAdmin=lambda: int(fault == "admin"))
    monkeypatch.setattr(paper, "ctypes", SimpleNamespace(windll=SimpleNamespace(shell32=shell)))
    proxy = {"https": "PRIVATE"} if fault == "proxy" else {}
    monkeypatch.setattr(paper, "getproxies", lambda: proxy)
    if fault == "changed":
        helper.write_text("raise AssertionError('never execute changed code')", encoding="ascii")
    if fault == "cache":
        (tmp_path/"__pycache__").mkdir()
    if fault == "valid":
        assert paper._bootstrap().SCRIPT == helper
    else:
        with pytest.raises(ValueError):
            paper._bootstrap()


def test_isolated_imports_and_child_argument_handoff():
    # Use this installation for the locked package imports. The audit hook in CHECK
    # prevents real socket, subprocess and database access throughout the handoff.
    bootstrap = f"import sys; sys.path.append({sysconfig.get_path('purelib')!r})\n"
    bootstrap += "import urllib.request\nurllib.request.getproxies = lambda: {}\n"
    probe = """
import socket
from scripts import windows_forward
del sys.modules['scripts.forward_paper']
class Listener:
    def __init__(self, *args): pass
    def __enter__(self): return self
    def __exit__(self, *args): return False
    def setsockopt(self, *args): pass
    def bind(self, addr):
        assert addr == ('127.0.0.1', 8765)
        print('local listener only')
def stop(pin):
    assert pin == 'c'*40
    assert sys.argv[1:] == ['--revision', pin, '--paper']
    assert sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode
    print('child isolated')
    raise ValueError('no actual sessions')
socket.socket = Listener
socket.SO_EXCLUSIVEADDRUSE = 1
windows_forward.preflight = stop
sys.platform = 'win32'
"""
    result = subprocess.run(
        [sys.executable, *paper.FLAGS, "-c", bootstrap+paper.CHECK+probe+paper.CHILD,
         "--revision", PIN, "--paper"],
        cwd=paper.SCRIPT.parents[1], env=guard._environment(), stdin=subprocess.DEVNULL,
        capture_output=True, timeout=30,
    )
    assert result.returncode == 2, result.stderr
    assert result.stdout.decode().splitlines()[:2] == ["local listener only", "child isolated"]


@pytest.mark.parametrize("existing", ["empty", "complete", "partial", "stop", "file", "link"])
def test_new_trial_never_adopts_or_changes_existing_state(trial, existing):
    state = trial.state
    if existing == "complete":
        _prior(state)
    elif existing == "partial":
        (state/"RUN.lock").touch()
    elif existing == "stop":
        _prior(state)
        (state/"STOP").touch()
    elif existing == "file":
        state.rmdir()
        state.write_bytes(b"unrelated")
    elif existing == "link":
        original = state.rename(state.parent/"archive")
        _prior(original)
        try:
            state.symlink_to(original, target_is_directory=True)
        except OSError:
            pytest.skip("Cannot create a test link")

    def contents():
        return {p.name: (p.stat().st_mtime_ns, p.read_bytes()) for p in
                (state.iterdir() if state.is_dir() else [state])}

    before = contents()
    paper.sys.argv[-1] = "--new"
    assert paper.main() == 2 and not trial.setup and trial.child is None
    assert contents() == before
    paper._lock.assert_not_called()


def test_new_trial_always_uses_separate_state_and_preserves_archives(trial, monkeypatch):
    assert paper.STATE == "AutoTrader-M13-Trial-A"
    trial.state.rmdir()
    base = trial.root.parent
    names = ("AutoTrader-M13-Forward-v1", "AutoTrader-M13-Backup-"+"f"*32,
             "AutoTrader-M13-Checkpoint-1673")
    for name in names:
        (base/name).mkdir()
        _prior(base/name)

    def snapshot():
        return {p: (p.stat().st_mtime_ns, p.read_bytes()) for name in names
                for p in (base/name).iterdir()}

    before = snapshot()
    monkeypatch.setenv("AUTOTRADER_STATE", str(base/names[0]))
    paper.sys.argv[-1] = "--new"
    trial.fault = "complete"
    assert paper.main() == 0
    assert (trial.state/"RUN.lock").read_bytes() == paper._pin(PIN)
    assert trial.child[1][paper.GATE].endswith(" start")
    assert snapshot() == before


@pytest.mark.parametrize("mode", ["--resume", "--start", "--live", "", None])
def test_missing_state_cannot_start_from_implicit_or_wrong_mode(trial, mode):
    trial.state.rmdir()
    if mode is None:
        paper.sys.argv.pop()
    else:
        paper.sys.argv[-1] = mode
    assert paper.main() == 2 and trial.child is None and not trial.setup
    assert not trial.state.exists()


@pytest.mark.parametrize("extra", ["RUN.lock", "STOP", "ANCHOR.next", "ledger.db-journal"])
def test_new_trial_rechecks_claim_before_child_writes(trial, monkeypatch, extra):
    trial.state.rmdir()
    paper.sys.argv[-1] = "--new"
    assert paper.main() == 2
    _child(trial, monkeypatch)
    (trial.state/extra).touch()
    with pytest.raises(ValueError):
        paper.preflight(PIN)
    assert paper._lease is None
    assert {p.name: p.read_bytes() for p in trial.state.iterdir()} == {extra: b""}


def linked_options(trial):
    base = trial.root.parent
    trial.free = 3*1024**3
    (base/(paper.STATE+"-Checkpoint")).mkdir()
    (base/"AutoTrader-M13-Forward-v1").mkdir()
    (base/"AutoTrader-M13-Checkpoint-99").mkdir()
    paper.sys.argv[3:] = ["--continue-a", "34,32,2,48,48"]
    return base/paper.LINKED


def test_continuation_handoff_is_distinct_and_never_claims_in_the_supervisor(trial, monkeypatch):
    state = linked_options(trial)
    assert paper.main() == 2  # A zero exit from a mock without a journal is insufficient.
    assert not state.exists() and not (state.parent/paper.CLAIM).exists()
    cmd, env = trial.child
    assert cmd[-1] == "--linked" and "scripts.continued_paper" in cmd[-4]
    assert env[paper.GATE].endswith(" first.34,32,2,48,48")
    _child(trial, monkeypatch)
    assert paper._handoff(PIN, "--linked") == (trial.root, "first.34,32,2,48,48")
    with pytest.raises(ValueError):
        paper.preflight(PIN)
    assert paper._lease is None


@pytest.mark.parametrize("fault", [
    "existing", "claim", "stop", "ambiguous", "missing", "bad_counts", "resume", "not_linked",
])
def test_continuation_cannot_replace_files_or_ignore_a_stop(trial, fault):
    state = linked_options(trial)
    base = state.parent
    if fault == "existing":
        state.mkdir()
    if fault == "claim":
        (base/paper.CLAIM).write_bytes(b"partial")
    if fault == "stop":
        (trial.state/"STOP").touch()
    if fault == "ambiguous":
        (base/"AutoTrader-M13-Checkpoint-100").mkdir()
    if fault == "missing":
        (base/"AutoTrader-M13-Checkpoint-99").rmdir()
    if fault == "bad_counts":
        paper.sys.argv[-1] = "1,2,3"
    if fault == "resume":
        paper.sys.argv[-2] = "--resume-a"
    if fault == "not_linked":
        paper.sys.argv[-2] = "--new"
    assert paper.main() == 2 and trial.child is None and not trial.setup
    assert state.exists() == (fault == "existing")
    assert (base/paper.CLAIM).exists() == (fault == "claim")


@pytest.mark.parametrize("index", range(4))
def test_supervisor_seals_only_the_child_for_an_ancestor_stop(trial, index):
    state = linked_options(trial)
    state.mkdir()
    _prior(state)
    root = state.parent/paper.ancestors(state.parent)[index]
    (root/"RUN.lock").write_bytes(b"untouched")
    (root/"STOP").touch()
    process = Mock()
    process.wait.return_value = process.poll.return_value = 0
    assert paper._watch(process, state, paper._bootstrap(), PIN) == 2
    assert (root/"RUN.lock").read_bytes() == b"untouched"
    assert (root/"STOP").exists() and (state/"RUN.lock").read_bytes().endswith(b"EMERGENCY\n")


@pytest.mark.parametrize("ancestor", [True, False])
def test_preexisting_stop_permanently_seals_only_the_claimed_successor(trial, ancestor):
    state = linked_options(trial)
    state.mkdir()
    _prior(state)
    (state.parent/paper.CLAIM).write_bytes(b"synthetic record")
    paper.sys.argv[-2] = "--resume-a"
    stop = (trial.state if ancestor else state)/"STOP"
    stop.touch()
    assert paper.main() == 2 and not trial.setup and stop.exists()
    assert (state/"RUN.lock").read_bytes() == paper._pin(PIN)+b"EMERGENCY\n"
    assert not (trial.state/"RUN.lock").exists()
    # Even a path check that no longer observes the marker cannot admit the sealed pin.
    with pytest.raises(ValueError):
        paper._prior(state, PIN)
