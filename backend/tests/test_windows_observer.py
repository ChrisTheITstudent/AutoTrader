"""Exercise the Windows handoff offline. No clone, Git commands, install or active observer."""

import hashlib
import os
import subprocess
import sys
import sysconfig
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from scripts import windows_observer as guard

PIN = "a" * 40
SECOND = 10**9


def test_isolated_preflight_can_load_the_web_and_feed_dependencies():
    # Use the current test installation in place of the Windows package directory.
    bootstrap = (
        f"import sys; sys.path.append({sysconfig.get_path('purelib')!r})\n"
        "import urllib.request\nurllib.request.getproxies = lambda: {}\n"
    )
    subprocess.run(
        [sys.executable, *guard.FLAGS, "-c", bootstrap + guard.CHECK],
        cwd=guard.SCRIPT.parents[1], env=guard._environment(), stdin=subprocess.DEVNULL,
        capture_output=True, check=True, timeout=30,
    )


@pytest.fixture
def trial(tmp_path, monkeypatch):
    root = tmp_path / ("M13-" + "a" * 32)
    backend = root / "backend"
    (root / ".git").mkdir(parents=True)
    (backend / "scripts").mkdir(parents=True)
    git = tmp_path / "tools/git.exe"
    git.parent.mkdir()
    git.touch()
    monkeypatch.setenv("PATH", str(git.parent))
    for key in ("PYTHONPATH", "PIP_INDEX_URL", "GITHUB_TOKEN", "HTTPS_PROXY", "GIT_DIR",
                "AUTOTRADER_DATABASE_URL", "AUTOTRADER_MARKET_DATA_ENABLED", guard.GATE):
        monkeypatch.setenv(key, "PRIVATE")
    tree, index = "", ""
    for name in ("backend/scripts/windows_observer.py", "backend/scripts/live_observer.py",
                 "backend/requirements.lock", "backend/scripts/__init__.py", ".gitignore"):
        raw = b"# fixture\n"
        (root / name).write_bytes(raw.replace(b"\n", b"\r\n"))
        digest = hashlib.sha1(b"blob 10\0" + raw, usedforsecurity=False).hexdigest()
        tree += f"100644 blob {digest}\t{name}\0"
        index += f"H 100644 {digest} 0\t{name}\0"
    replies = {
        "config": "https://github.com/ChrisTheITstudent/AutoTrader.git",
        "branch": "main", "rev-parse": PIN + "\n" + PIN, "ls-tree": tree, "ls-files": index,
    }
    monkeypatch.setattr(guard, "SCRIPT", backend / "scripts/windows_observer.py")
    monkeypatch.setattr(guard, "_profile", lambda: tmp_path)
    monkeypatch.setattr(sys, "argv", ["windows_observer.py", "--revision", PIN])
    trial = SimpleNamespace(
        root=root, backend=backend, marker=tmp_path / guard.MARKER, replies=replies,
        steps=[], fail=None, child=None, now=[SECOND, SECOND],
    )
    monkeypatch.setattr(guard, "_stamp", lambda: tuple(trial.now))

    def local_git(cmd, **kwargs):
        assert cmd[:5] == [str(git), "-C", str(root), "-c", "core.fsmonitor=false"]
        assert "PRIVATE" not in kwargs["env"].values()
        assert not kwargs["env"]["GIT_ALLOW_PROTOCOL"]
        return replies[cmd[5]].encode()

    def setup(cmd, **kwargs):
        trial.steps.append(cmd)
        assert guard.GATE not in kwargs["env"] and "PRIVATE" not in kwargs["env"].values()
        assert kwargs["check"] and kwargs["cwd"] == backend
        assert all(kwargs[key] == subprocess.DEVNULL for key in ("stdin", "stdout", "stderr"))
        assert not trial.marker.exists()
        if len(trial.steps) == 1:
            assert cmd[-3:] == ("-m", "venv", ".venv")
            (backend / ".venv/Scripts").mkdir()
            (backend / ".venv/Scripts/python.exe").touch()
            (backend / ".venv/Lib/site-packages").mkdir(parents=True)
        if trial.fail == len(trial.steps):
            raise subprocess.CalledProcessError(1, cmd, stderr=b"PRIVATE")
        if len(trial.steps) == 3:
            if trial.fail == "edit":
                (backend / "scripts/live_observer.py").write_bytes(b"changed")
            if trial.fail == "race":
                trial.marker.write_bytes(b"first")

    def spawn(cmd, **kwargs):
        trial.child = cmd, kwargs
        return Mock(**{"wait.return_value": 2, "poll.return_value": 2})

    monkeypatch.setattr(subprocess, "check_output", local_git)
    monkeypatch.setattr(subprocess, "run", setup)
    monkeypatch.setattr(subprocess, "Popen", spawn)
    return trial


@pytest.fixture
def ready(trial, monkeypatch):
    # Model the child reaching the loopback bind and failing without claiming.
    assert guard.main() == 2 and trial.child and not trial.marker.exists()
    cmd, kwargs = trial.child
    monkeypatch.chdir(kwargs["cwd"])
    # Keep pytest's own environment updates outside the emulated child.
    env = {**vars(os), "environ": kwargs["env"].copy(), "getppid": os.getpid}
    monkeypatch.setattr(guard, "os", SimpleNamespace(**env))
    monkeypatch.setattr(sys, "argv", ["live_observer.py", *cmd[-3:]])
    return trial


def test_locked_setup_then_console_handoff_and_single_claim(ready):
    assert len(ready.steps) == 3
    _, pip, check = ready.steps
    assert pip[-2:] == ("-r", "requirements.lock")
    assert {"--isolated", "--no-deps", "--require-hashes", "--only-binary=:all:",
            "--no-input", "--no-cache-dir"} <= set(pip)
    assert check == (sys.executable, "-I", "-B", "-S", "-c", guard.CHECK)
    cmd, kwargs = ready.child
    assert set(kwargs) == {"cwd", "env"} and kwargs["cwd"] == ready.backend
    assert "PRIVATE" not in kwargs["env"].values()
    assert cmd == [sys.executable, "-I", "-B", "-S", "-c", guard.CHILD,
                   "--revision", PIN, "--once"]
    guard.preflight(PIN)
    assert not ready.marker.exists()
    assert guard.claim(PIN) == 1801
    claim = ready.marker.read_bytes()
    assert claim.startswith(PIN.encode())
    with pytest.raises(ValueError):
        guard.claim(PIN)
    assert ready.marker.read_bytes() == claim


@pytest.mark.parametrize("failure", [1, 2, 3, "edit", "race"])
def test_setup_fails_closed_and_never_reuses_directory(trial, failure, capsys):
    trial.fail = failure
    assert guard.main() == 2 and trial.child is None
    if failure == "race":
        assert trial.marker.read_bytes() == b"first"
    else:
        assert not trial.marker.exists()
    steps = len(trial.steps)
    assert guard.main() == 2 and len(trial.steps) == steps
    output = capsys.readouterr()
    assert not output.err and "PRIVATE" not in output.out and str(trial.root) not in output.out


@pytest.mark.parametrize(("command", "reply"), [
    ("config", "https://github.com/another/autotrader"),
    ("branch", "review"), ("rev-parse", PIN + "\n" + "b" * 40),
    ("ls-files", "h "), ("ls-tree", ""),
])
def test_checkout_must_match_pinned_tree_and_index(trial, command, reply):
    trial.replies[command] = reply
    assert guard.main() == 2 and not trial.steps


@pytest.mark.parametrize("name", [
    "logs", "backend/logs", "backend/data", "backend/.venv", "backend/.env",
    "backend/scripts/other.py", "backend/scripts/__pycache__", "backend/requirements.lock",
])
def test_stale_ignored_or_changed_files_prevent_setup(trial, name):
    path = trial.root / name
    if path.suffix:
        path.write_bytes(b"changed")
    else:
        path.mkdir()
    assert guard.main() == 2 and not trial.steps


def test_other_checkout_cannot_reuse_marker_or_change_revision(trial):
    assert guard.launch("main") == 2 and guard.launch("f" * 40) == 2
    trial.marker.write_bytes(b"previous claim")
    assert guard.main() == 2 and not trial.steps
    assert trial.marker.read_bytes() == b"previous claim"


def test_git_in_checkout_is_rejected_even_if_first_on_path(trial, monkeypatch):
    (trial.root / "git.exe").touch()
    monkeypatch.setenv("PATH", str(trial.root) + os.pathsep + os.environ["PATH"])
    with pytest.raises(ValueError):
        guard._git_path(trial.root, guard._environment())


def test_direct_child_in_existing_shell_cannot_claim(trial):
    with pytest.raises(ValueError):
        guard.claim(PIN)
    assert not trial.marker.exists() and not trial.steps


@pytest.mark.parametrize("fault", ["gate", "parent", "environment", "expiry", "logs", "script"])
def test_recheck_before_claim(ready, fault, monkeypatch):
    guard.preflight(PIN)
    if fault == "gate":
        monkeypatch.delitem(guard.os.environ, guard.GATE)
    elif fault == "parent":
        monkeypatch.setattr(guard.os, "getppid", lambda: 0)
    elif fault == "environment":
        monkeypatch.setitem(guard.os.environ, "AUTOTRADER_MARKET_DATA_ENABLED", "true")
    elif fault == "expiry":
        ready.now[1] += 60 * SECOND
    elif fault == "logs":
        (ready.root / "logs/unexpected.txt").touch()
    else:
        (ready.backend / "scripts/__init__.py").write_bytes(b"changed")
    with pytest.raises(ValueError):
        guard.claim(PIN)
    assert not ready.marker.exists()


def test_claim_race_and_failed_fsync_never_erase_a_claim(ready, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(guard.os, "fsync", Mock(side_effect=OSError))
        with pytest.raises(OSError):
            guard.claim(PIN)
    original = ready.marker.read_bytes()
    monkeypatch.setattr(guard, "preflight", lambda revision: None)
    with pytest.raises(FileExistsError):
        guard.claim(PIN)
    assert ready.marker.read_bytes() == original


def test_watchdog_accepts_only_clean_exit_with_claim(ready):
    child = Mock()
    child.wait.return_value = child.poll.return_value = 0
    started = tuple(ready.now)
    assert guard._watch(child, ready.marker, PIN, started) == 2
    guard.claim(PIN)
    assert guard._watch(child, ready.marker, PIN, started) == 0
    child.kill.assert_not_called()


@pytest.mark.parametrize(("claimed", "clock", "interrupt"), [
    (False, 1, False), (True, 0, False), (True, 1, False), (True, 1, True),
])
def test_watchdog_kills_on_stall_sleep_or_interrupted_cleanup(ready, claimed, clock, interrupt):
    started = tuple(ready.now)
    if claimed:
        ready.now[:] = [21 * SECOND, 21 * SECOND]
        guard.claim(PIN)
    waits = []
    child = Mock()
    child.poll.return_value = None

    def wait(timeout):
        waits.append(timeout)
        if child.kill.called:
            return 1
        if interrupt and len(waits) == 1:
            raise KeyboardInterrupt
        assert timeout <= .25 and len(waits) <= 2
        ready.now[clock] += (10 if interrupt else 1810 if claimed else 60) * SECOND
        raise subprocess.TimeoutExpired("observer", timeout)

    child.wait.side_effect = wait
    with pytest.raises(ValueError):
        guard._watch(child, ready.marker, PIN, started)
    child.kill.assert_called_once_with()
    assert waits[-1] == 5 and ready.marker.exists() == claimed
