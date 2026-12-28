"""Offline tests. Use synthetic observation files and no actual Windows setup or feeds."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import sysconfig
from types import SimpleNamespace

import pytest
from provider_rig import T
from test_watch_evidence import recording

from scripts import windows_observer as guard
from scripts import windows_replay as replay

PIN = "a" * 40


def _summary():
    row = dict(buys=0, sells=0, net_aud="-0.50", fees_aud="0.01", comparable=False)
    return dict(
        scope="m13_private_comparison",
        status="complete",
        samples=8,
        eligible=8,
        credit=0,
        profiles={
            name: {k: row.copy() for k in replay.ACCOUNTS} for name in ("Baseline", "Stress")
        },
    )


@pytest.fixture
def trial(tmp_path):
    root = tmp_path / ("Replay-" + "1" * 32)
    (root / ".git").mkdir(parents=True)
    (root / "backend/scripts").mkdir(parents=True)
    marker = tmp_path / replay.MARKER
    marker.write_bytes(f"{replay.ORIGINAL} 123 {T * 1_000_000}\n".encode())
    source = recording(tmp_path / ("M13-" + "2" * 32) / "logs/market-watch")
    return SimpleNamespace(
        root=root,
        source=source,
        marker=marker,
        output=root / "logs/comparison.html",
        verified=[],
        steps=[],
        summary=_summary(),
        error=None,
    )


@pytest.fixture
def launch(trial, monkeypatch):
    root = trial.root
    monkeypatch.setattr(replay, "SCRIPT", root / "backend/scripts/windows_replay.py")
    monkeypatch.setattr(sys, "argv", ["windows_replay.py", "--revision", PIN])
    monkeypatch.setenv("AUTOTRADER_DATABASE_URL", "PRIVATE")

    def verify(path, pin, *, prepared):
        assert path == root and pin == PIN
        trial.verified.append(prepared)
        if trial.error == ("recheck" if prepared else "checkout"):
            raise ValueError("PRIVATE")

    helper = SimpleNamespace(
        _profile=lambda: root.parent, _verify=verify, _environment=guard._environment
    )
    monkeypatch.setattr(replay, "_bootstrap", lambda: helper)

    def check(args, **kwargs):
        trial.steps.append(args)
        assert kwargs["cwd"] == root / "backend"
        assert kwargs["stdin"] == kwargs["stderr"] == subprocess.DEVNULL
        assert "PRIVATE" not in kwargs["env"].values() and guard.GATE not in kwargs["env"]
        if trial.error == len(trial.steps):
            raise subprocess.CalledProcessError(1, args, stderr=b"PRIVATE")
        if len(trial.steps) < 3:
            assert kwargs["check"] and kwargs["stdout"] == subprocess.DEVNULL
            if trial.error == "marker changed":
                trial.marker.write_bytes(b"PRIVATE")
        else:
            if trial.error != "missing output":
                trial.output.write_bytes(b"PRIVATE")
            return json.dumps(trial.summary).encode()

    monkeypatch.setattr(subprocess, "run", check)
    monkeypatch.setattr(subprocess, "check_output", check)
    return trial


def test_reviewed_bootstrap_digest_and_marker():
    raw = guard.SCRIPT.read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(raw).hexdigest() == replay.GUARD_SHA256
    assert replay.MARKER == guard.MARKER


def test_isolated_report_child_preserves_original(trial):
    trial.output.parent.mkdir()
    before = {p: p.read_bytes() for p in [trial.marker, *trial.source.iterdir()]}
    # The real dispatcher and report use the locked test installation in this synthetic checkout.
    bootstrap = (
        f"import sys; sys.path.extend([{sysconfig.get_path('purelib')!r},"
        f"{str(replay.SCRIPT.parents[1])!r}])\n"
    )
    child = subprocess.run(
        [sys.executable, *replay.FLAGS, "-c", bootstrap + replay.CHILD],
        cwd=trial.root / "backend",
        env=guard._environment(),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=30,
    )
    assert child.returncode == 0, child.stderr
    report = json.loads(child.stdout)
    assert report["credit"] == 0 and report["samples"] == 8 and report["eligible"] == 8
    assert report["profiles"]["Baseline"]["cash"]["buys"] == 0
    assert trial.output.stat().st_size > 0 and str(trial.root) not in child.stdout.decode()
    assert all(p.read_bytes() == data for p, data in before.items())


def test_fresh_setup_and_safe_summary_only(launch, capsys):
    marker = launch.marker.read_bytes()
    assert replay.main() == 0 and launch.verified == [False, True]
    venv, pip, child = launch.steps
    assert venv == (sys.executable, *replay.FLAGS, "-m", "venv", ".venv")
    assert pip[-2:] == ("-r", "requirements.lock")
    assert {"--require-hashes", "--no-deps", "--only-binary=:all:", "--isolated"} <= set(pip)
    assert child == [sys.executable, *replay.FLAGS, "-c", replay.CHILD]
    assert marker == launch.marker.read_bytes()
    output = capsys.readouterr()
    assert not output.err and "PRIVATE" not in output.out and str(launch.root) not in output.out
    assert json.loads(output.out.splitlines()[-1]) == launch.summary
    assert replay.main() == 2 and len(launch.steps) == 3  # never reuse output directory


@pytest.mark.parametrize(
    "fault",
    [
        "missing",
        "unclaimed",
        "mismatch",
        "duplicate",
        "wrong time",
        "unfinished",
        "missing result",
        "journal",
        "hardlink",
        "old checkout",
        "existing output",
        "bad pin",
        "no pin",
    ],
)
def test_refuse_before_install(launch, fault, monkeypatch):
    source = launch.source
    result = source / "result.json"
    if fault == "missing":
        shutil.rmtree(source)
    elif fault == "unclaimed":
        launch.marker.unlink()
    elif fault == "mismatch":
        launch.marker.write_bytes(
            launch.marker.read_bytes().replace(replay.ORIGINAL.encode(), PIN.encode())
        )
    elif fault == "duplicate":
        shutil.copytree(source, launch.root.parent / ("M13-" + "3" * 32) / "logs/market-watch")
    elif fault == "wrong time":
        launch.marker.write_bytes(f"{replay.ORIGINAL} 1 1\n".encode())
    elif fault == "unfinished":
        result.write_bytes(result.read_bytes().replace(b"complete", b"running"))
    elif fault == "missing result":
        result.unlink()
    elif fault == "journal":
        (source / "public.db-wal").touch()
    elif fault == "hardlink":
        os.link(source / "public.db", launch.root.parent / "outside")
    elif fault == "old checkout":
        (launch.root / ".git").rmdir()
    elif fault == "existing output":
        launch.output.parent.mkdir()
        launch.output.write_bytes(b"previous")
    elif fault == "bad pin":
        monkeypatch.setattr(sys, "argv", ["file", "--revision", "main"])
    elif fault == "no pin":
        monkeypatch.setattr(sys, "argv", ["file"])
    assert replay.main() == 2 and not launch.steps
    if fault == "existing output":
        assert launch.output.read_bytes() == b"previous"


def test_refuse_linked_folder(launch):
    real = launch.source.rename(launch.root.parent / "real")
    try:
        launch.source.symlink_to(real, target_is_directory=True)
    except OSError:
        pytest.skip("Cannot create a directory link on this host")
    assert replay.main() == 2 and not launch.steps


@pytest.mark.parametrize(
    "error",
    [
        1,
        2,
        3,
        "checkout",
        "recheck",
        "marker changed",
        "missing output",
        "wrong receipt",
        "credit",
        "nondecimal",
        "unsafe field",
        "missing account",
        "malformed",
    ],
)
def test_refuse_private_or_inconsistent_output(launch, error, capsys):
    launch.error = error
    accounts = launch.summary["profiles"]["Stress"]
    if error == "wrong receipt":
        launch.summary["samples"] = 900
    elif error == "credit":
        launch.summary["credit"] = 1
    elif error == "nondecimal":
        accounts["forest"]["net_aud"] = "PRIVATE"
    elif error == "unsafe field":
        accounts["cash"]["file"] = "PRIVATE"
    elif error == "missing account":
        del accounts["eth"]
    elif error == "malformed":
        accounts["ridge"]["buys"] = True
    assert replay.main() == 2
    output = capsys.readouterr()
    assert not output.err and "PRIVATE" not in output.out and str(launch.root) not in output.out
    assert "profiles" not in output.out and "Do not start another observer" in output.out


def test_guard_rejects_other_io(trial):
    uri = (trial.source / "public.db").as_uri() + "?mode=ro&immutable=1"

    def audit(event, *args):
        replay._offline(event, args, trial.output, uri)

    audit("sqlite3.connect", uri)
    audit("open", str(trial.output), "x", os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    for name in ("socket.connect", "subprocess.Popen", "os.startfile", "os.remove", "os.rename"):
        with pytest.raises(PermissionError):
            audit(name)
    with pytest.raises(PermissionError):
        audit("sqlite3.connect", uri.split("?")[0])
    with pytest.raises(ValueError):
        audit("open", str(trial.output), "w", os.O_TRUNC)
    with pytest.raises(ValueError):
        audit("open", str(trial.marker), "x", os.O_CREAT | os.O_EXCL | os.O_WRONLY)
