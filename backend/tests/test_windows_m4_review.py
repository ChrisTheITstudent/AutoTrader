"""Exercise the offline launcher in isolated interpreters. No market or account access."""

import json
import os
import stat
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import windows_m4_review as runner

REVIEW = {
    "scope": "m4_pilot_diagnosis", "status": "reviewed",
    "archive_comparison": "differences", "samples": 148,
    "original_summary_reproduced": True, "trades": {"by_source": {"okx_spot": {"exact": 0}}},
}


@pytest.fixture
def trial(tmp_path):
    local = tmp_path / "PRIVATE Local"
    backend = local / ("M4-" + "a" * 32) / "backend"
    source = local / ("M4-Review-" + "b" * 32) / "backend/scripts"
    source.mkdir(parents=True)
    script = source / "windows_m4_review.py"
    script.write_bytes(runner.SCRIPT.read_bytes())
    (source / "__init__.py").touch()
    review = source / "m4_pilot_review.py"
    review.write_text(
        "import sys, fake_dependency\n"
        "def review(root):\n"
        "    assert str(root) not in sys.path and sys.flags.no_site\n"
        "    assert sys.flags.isolated and sys.dont_write_bytecode\n"
        "    assert str(root / '.venv/Lib/site-packages') == sys.path[-1]\n"
        "    print('PRIVATE log', file=sys.stderr)\n"
        "    print('PRIVATE debug')\n"
        f"    return {REVIEW!r}\n", encoding="utf-8",
    )
    # An unrelated checkout and an incomplete setup cannot supply evidence.
    (local / "M4-other/backend/data/m4-pilot").mkdir(parents=True)
    (local / ("M4-" + "c" * 32) / "backend").mkdir(parents=True)
    (backend / "data/m4-pilot").mkdir(parents=True)
    (backend / "data/m4-pilot/decisions.json").write_bytes(b"PRIVATE")
    (backend / "scripts").mkdir()
    (backend / "scripts/__init__.py").write_bytes(b"raise Exception('old code imported')")
    packages = backend / ".venv/Lib/site-packages"
    packages.mkdir(parents=True)
    (packages / "fake_dependency.py").touch()
    (packages / "fake.pth").write_bytes(b"import sys; sys.exit('PRIVATE')")
    config = backend / ".venv/pyvenv.cfg"
    config.write_bytes(b"include-system-site-packages = false\r\nversion = 3.12.16\r\n")
    marker = local / runner.MARKER
    marker.write_bytes(runner.CAPTURE)
    os.link(marker, marker.with_suffix(".started"))
    return SimpleNamespace(
        local=local, backend=backend, script=script, marker=marker,
        review=review, config=config, packages=packages,
    )


def invoke(trial, *args, failure=None):
    # Stub only the Windows profile lookup. Exercise the permanent audit hook in a child.
    bootstrap = """
import runpy, sys
from pathlib import Path
owner = Path(sys.argv.pop(1))
script = sys.argv.pop(1)
main = runpy.run_path(script)['main']
main.__globals__['_profile'] = lambda: owner
raise SystemExit(main())
"""
    result = subprocess.run(
        [sys.executable, "-I", "-S", "-B", "-c", bootstrap, trial.local, trial.script, *args],
        cwd=trial.backend, capture_output=True, timeout=10, text=True,
    )
    assert result.returncode == (2 if failure else 0)
    assert not result.stderr and "PRIVATE" not in result.stdout
    expected = {"scope": "m4_windows_review", "stage": failure, "status": "incomplete"}
    assert json.loads(result.stdout) == (expected if failure else REVIEW)


def test_only_the_expected_checkout_and_installed_packages_are_used(trial):
    def inventory():
        return {p: p.read_bytes() for p in trial.local.rglob("*") if p.is_file()}

    before = inventory()
    invoke(trial)
    assert inventory() == before and trial.marker.stat().st_nlink == 2


@pytest.mark.parametrize("issue", ["missing", "wrong", "split"])
def test_both_original_claims_required(trial, issue):
    if issue == "missing":
        trial.marker.unlink()
    if issue == "wrong":
        trial.marker.write_bytes(b"0" * 40)
    if issue == "split":
        other = trial.marker.with_suffix(".started")
        other.unlink()
        other.write_bytes(runner.CAPTURE)
    invoke(trial, failure="claims")


@pytest.mark.parametrize("issue", ["missing", "duplicate", "linked"])
def test_never_guess_an_original(trial, issue):
    if issue == "missing":
        (trial.backend / "data").rename(trial.local / "PRIVATE")
    if issue == "duplicate":
        (trial.local / ("M4-" + "c" * 32) / "backend/data/m4-pilot").mkdir(parents=True)
    if issue == "linked":
        try:
            (trial.local / ("M4-" + "d" * 32)).symlink_to(
                trial.backend.parent, target_is_directory=True
            )
        except OSError:
            pytest.skip("symlink creation unavailable")
    invoke(trial, failure="discovery")


def test_reparse_points_rejected_before_descent(monkeypatch):
    info = SimpleNamespace(st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT,
                           st_mode=stat.S_IFDIR)
    monkeypatch.setattr(Path, "lstat", lambda path: info)
    with pytest.raises(ValueError):
        runner._folder(Path("PRIVATE"), "reparse")


def test_no_path_or_duration_overrides(trial):
    invoke(trial, "--once", "PRIVATE", failure="arguments")


def test_invalid_review_checkout(trial):
    trial.script = trial.script.rename(trial.script.with_name("PRIVATE.py"))
    invoke(trial, failure="checkout")


@pytest.mark.parametrize("issue", ["version", "packages", "import"])
def test_incomplete_runtime_never_triggers_setup(trial, issue):
    if issue == "version":
        trial.config.write_bytes(trial.config.read_bytes().replace(b"3.12", b"3.13"))
    if issue == "packages":
        trial.packages.rename(trial.packages.with_name("PRIVATE"))
    if issue == "import":
        trial.review.write_bytes(b"raise ValueError('PRIVATE')")
    invoke(trial, failure="runtime")


@pytest.mark.parametrize("body", [
    "raise OSError('PRIVATE')",
    "raise SystemExit('PRIVATE')",
    "return {'scope': 'PRIVATE'}",
    "return {'scope':'m4_pilot_diagnosis','status':'reviewed','archive_comparison':'PRIVATE'}",
    f"return {{**{REVIEW!r}, 'nested': {{'path': 'PRIVATE'}}}}",
    "(root / 'data/m4-pilot/decisions.json').write_bytes(b'changed')",
    "import sys; sys.audit('socket.connect', None, ('PRIVATE', 443))",
    "import sys; sys.audit('socket.getaddrinfo', 'PRIVATE')",
    "import sys; sys.audit('subprocess.Popen', 'PRIVATE')",
    "import sys; sys.audit('sqlite3.connect', 'PRIVATE')",
])
def test_review_errors_and_accidental_io_stay_private(trial, body):
    trial.review.write_text(
        f"def review(root):\n    {body}\n    return {REVIEW!r}\n", encoding="utf-8",
    )
    invoke(trial, failure="review")
    assert (trial.backend / "data/m4-pilot/decisions.json").read_bytes() == b"PRIVATE"


def test_missing_isolation_flags_fails_before_discovery(trial):
    result = subprocess.run(
        [sys.executable, "-S", "-B", trial.script], cwd=trial.local,
        capture_output=True, timeout=10, text=True,
    )
    assert result.returncode == 2 and not result.stderr
    assert json.loads(result.stdout) == {
        "scope": "m4_windows_review", "stage": "host", "status": "incomplete",
    }
