"""Use a disposable local Git tree. Never install packages or run the actual observer."""

import json
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import windows_m4 as runner


@pytest.fixture(scope="module")
def template(tmp_path_factory):
    root = tmp_path_factory.mktemp("m4-template")
    scripts = root / "backend/scripts"
    scripts.mkdir(parents=True)
    (root / ".gitignore").write_text(".venv/\nlogs/\ndata/\n", encoding="ascii")
    (scripts / "windows_m4.py").write_bytes(runner.SCRIPT.read_bytes())
    (scripts / "observe_m4.py").write_text("raise AssertionError('never run')\n", encoding="ascii")
    (root / "backend/requirements.lock").write_text("# not installed\n", encoding="ascii")

    def git(*args):
        return subprocess.check_output(
            ["git", "-C", str(root), *args], text=True, timeout=15
        ).strip()

    git("init", "-q", "-b", "main", "--template=")
    git("config", "remote.origin.url", "https://github.com/ChrisTheITstudent/AutoTrader.git")
    git("add", ".")
    git("-c", "user.name=Fixture", "-c", "user.email=test@example.invalid",
        "-c", "commit.gpgsign=false", "commit", "-qm", "Local fixture")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    return root, git("rev-parse", "HEAD")


@pytest.fixture
def trial(tmp_path, monkeypatch, template):
    original, revision = template
    root = shutil.copytree(original, tmp_path / "M4 checkout")
    backend = root / "backend"
    marker = tmp_path / runner.MARKER
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(runner, "SCRIPT", backend / "scripts/windows_m4.py")
    monkeypatch.setattr(runner, "_profile", lambda: tmp_path)
    monkeypatch.setattr(sys, "argv", ["windows_m4.py", "--revision", revision])
    private = ["AUTOTRADER_DATABASE_URL", "AUTOTRADER_M4_PILOT", "PYTHONPATH",
               "PIP_INDEX_URL", "GIT_DIR", "GITHUB_TOKEN", "HTTPS_PROXY"]
    for name in private:
        monkeypatch.setenv(name, "PRIVATE_INPUT")
    trial = SimpleNamespace(
        root=root, marker=marker, revision=revision, calls=[], fail=None, code=0, output=None
    )
    real = subprocess.run

    def fake(cmd, **kwargs):
        if cmd[0] == "git":
            assert cmd[3] in {"branch", "rev-parse", "config", "status", "ls-files", "show"}
            return real(cmd, **kwargs)
        trial.calls.append(list(cmd))
        assert kwargs["cwd"] == backend and kwargs["stdin"] == subprocess.DEVNULL
        assert "PRIVATE_INPUT" not in kwargs["env"].values()
        if "scripts.observe_m4" in cmd:
            assert marker.read_bytes() == revision.encode("ascii")
            assert cmd == [str(backend / ".venv/Scripts/python.exe"), "-E", "-s", "-B",
                           "-m", "scripts.observe_m4", "--revision", revision, "--once"]
            assert kwargs["stdout"] == subprocess.PIPE
            assert Path(kwargs["stderr"].name) == root / "logs/windows-m4.log"
            assert {k: v for k, v in kwargs["env"].items() if k.startswith("AUTOTRADER_")} == {
                "AUTOTRADER_M4_PILOT": "1"
            }
            if trial.fail == "lost":
                raise subprocess.TimeoutExpired(cmd, 600)
            output = trial.output or json.dumps({
                "scope": "m4_public_observation", "status": runner.STATUS[trial.code]
            }).encode()
            return subprocess.CompletedProcess(cmd, trial.code, output)
        assert not marker.exists() and "AUTOTRADER_M4_PILOT" not in kwargs["env"]
        assert kwargs["check"] and kwargs["stderr"] == subprocess.STDOUT
        kwargs["stdout"].write(b"PRIVATE_LOG")
        stage = len(trial.calls)
        if stage == 1:
            assert cmd[1:] == ("-I", "-B", "-m", "venv", ".venv")
            (backend / ".venv/Scripts").mkdir(parents=True)
            (backend / ".venv/Scripts/python.exe").touch()
        elif stage == 2:
            assert cmd[-2:] == ("-r", "requirements.lock")
            flags = {"--isolated", "--no-deps", "--require-hashes", "--only-binary=:all:"}
            assert flags <= set(cmd)
            assert cmd[cmd.index("--retries") + 1] == "0"
        else:
            assert stage == 3 and "-c" in cmd
            if trial.fail == "changed":
                (backend / "scripts/observe_m4.py").write_text("changed", encoding="ascii")
            elif trial.fail == "competing":
                marker.write_bytes(b"existing")
        if trial.fail == stage:
            raise subprocess.CalledProcessError(2, cmd)
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(subprocess, "run", fake)
    return trial


@pytest.mark.parametrize("code", [0, 1, 2])
def test_one_start_across_checkouts_and_revisions(trial, code, capsys, monkeypatch):
    trial.code = code
    assert runner.main() == code
    assert len(trial.calls) == 4
    output = capsys.readouterr()
    assert not output.err and "PRIVATE" not in output.out
    assert json.loads(output.out) == {
        "scope": "m4_public_observation", "status": runner.STATUS[code],
    }
    other = trial.root.parent / "M4 other/backend/scripts/windows_m4.py"
    monkeypatch.setattr(runner, "SCRIPT", other)
    assert runner.launch("f" * 40)[0] == 5
    assert len(trial.calls) == 4 and trial.marker.read_bytes() == trial.revision.encode()


@pytest.mark.parametrize("stage", [1, 2, 3, "changed"])
def test_setup_failure_never_consumes_pilot(trial, stage, capsys):
    trial.fail = stage
    assert runner.main() == (3 if stage == "changed" else 4)
    assert len(trial.calls) <= 3 and not trial.marker.exists()
    output = capsys.readouterr()
    assert not output.err and "PRIVATE" not in output.out and str(trial.root) not in output.out
    assert runner.main() == 3  # The checkout itself is no longer fresh.


@pytest.mark.parametrize("artifact", ["logs", "backend/logs", "backend/data", "backend/.venv"])
def test_reused_checkout_never_starts_setup(trial, artifact):
    (trial.root / artifact).mkdir()
    assert runner.main() == 3
    assert not trial.calls and not trial.marker.exists()


def test_revision_mismatch_never_starts_setup(trial):
    assert runner.launch("f" * 40)[0] == 3
    assert runner.launch("main")[0] == 3
    assert not trial.calls and not trial.marker.exists()


@pytest.mark.parametrize("check", ["origin", "branch", "remote", "hidden"])
def test_unverified_source_never_starts_setup(trial, check, monkeypatch):
    original = subprocess.check_output

    def reply(cmd, **kwargs):
        output = original(cmd, **kwargs)
        if check == "origin" and cmd[3] == "config":
            return b"https://github.com/other/AutoTrader.git"
        if check == "branch" and cmd[3] == "branch":
            return b"another"
        if check == "remote" and cmd[-1] == "refs/remotes/origin/main":
            return b"f" * 40
        if check == "hidden" and cmd[3] == "ls-files":
            return output.replace(b"H ", b"h ", 1)
        return output

    monkeypatch.setattr(subprocess, "check_output", reply)
    assert runner.main() == 3
    assert not trial.calls and not trial.marker.exists()


def test_competing_start_cannot_replace_marker(trial):
    trial.fail = "competing"
    assert runner.main() == 5
    assert len(trial.calls) == 3 and trial.marker.read_bytes() == b"existing"


@pytest.mark.parametrize("failure", ["lost", "invalid", "wrong_status"])
def test_failure_after_claim_never_retries_or_prints_private_output(trial, failure, capsys):
    trial.fail = failure
    trial.output = b"PRIVATE_TRACE"
    if failure == "wrong_status":
        trial.output = b'{"scope":"m4_public_observation","status":"differences"}'
    assert runner.main() == 2
    assert runner.main() == 5
    assert trial.marker.read_bytes() == trial.revision.encode() and len(trial.calls) == 4
    output = capsys.readouterr()
    assert not output.err and "PRIVATE" not in output.out


def test_child_claim_also_blocks_repeat_before_setup(trial):
    trial.marker.with_suffix(".started").write_bytes(trial.revision.encode("ascii"))
    assert runner.main() == 5 and not trial.calls
