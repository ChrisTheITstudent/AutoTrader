"""Launch one owner-started Windows pilot from a fresh, pinned checkout.

Run with py -3.12 -I -S -B <path to this script> --revision <reviewed main SHA>.
Only the fixed launcher diagnostics or the reviewed observer's JSON go to stdout.
"""

import ctypes
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

SCRIPT = Path(__file__).absolute()
MARKER = "AutoTrader-M4-Windows-Observation.once"
ORIGIN = "https://github.com/christheitstudent/autotrader"
STATUS = {0: "consistent", 1: "differences", 2: "incomplete"}
Report = dict[str, Any]


def _require(ok: bool) -> None:
    if not ok:
        raise ValueError("Windows pilot precondition failed")


def _profile() -> Path:
    if sys.platform != "win32":
        raise ValueError("Windows required")
    _require(
        sys.implementation.name == "cpython"
        and sys.version_info[:2] == (3, 12) and sys.maxsize > 2**32
        and bool(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode)
    )
    # Resolve the current user's actual Local AppData, even if the caller changed cwd.
    folder = ctypes.create_unicode_buffer(260)
    _require(ctypes.windll.shell32.SHGetFolderPathW(None, 0x001C, None, 0, folder) == 0)
    local = Path(folder.value)
    _require(local == Path(os.environ.get("LOCALAPPDATA", "")) and local.is_absolute())
    _require(ctypes.windll.kernel32.GetDriveTypeW(local.anchor) == 3)
    return local.resolve(strict=True)


def _environment() -> dict[str, str]:
    # Do not pass account settings, credentials, proxies or interpreter overrides.
    keep = {
        "SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "COMSPEC", "PATH", "PATHEXT", "TEMP", "TMP",
        "USERPROFILE", "LOCALAPPDATA", "APPDATA", "PROGRAMDATA", "PROGRAMFILES",
        "PROGRAMFILES(X86)", "PROGRAMW6432", "PROCESSOR_ARCHITECTURE", "NUMBER_OF_PROCESSORS",
    }
    env = {k: v for k, v in os.environ.items() if k.upper() in keep}
    env.update(GIT_TERMINAL_PROMPT="0", GIT_NO_REPLACE_OBJECTS="1", PIP_CONFIG_FILE=os.devnull)
    return env


def _verify(root: Path, revision: str, env: dict[str, str], *, prepared: bool) -> None:
    def git(*args: str) -> str:
        return subprocess.check_output(
            ["git", "-C", str(root), *args], env=env, stdin=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, timeout=30,
        ).decode("utf-8").strip()

    _require((root / ".git").is_dir() and (root / ".git").resolve(strict=True) == root / ".git")
    _require(git("config", "--get", "remote.origin.url").lower().removesuffix(".git") == ORIGIN)
    _require(git("branch", "--show-current") == "main")
    _require(git("rev-parse", "HEAD") == revision)
    _require(git("rev-parse", "refs/remotes/origin/main") == revision)
    status = git("status", "--porcelain=v1", "--untracked-files=all", "--ignored=matching")
    permitted = {"!! backend/.venv/", "!! logs/"} if prepared else set()
    _require(set(status.splitlines()) == permitted)
    for name in ("backend/logs", "backend/data", "backend/.venv", "logs"):
        path = root / name
        if prepared and name in ("backend/.venv", "logs"):
            _require(path.is_dir() and path.resolve(strict=True) == path)
        else:
            _require(not os.path.lexists(path))
    # Reject files concealed by skip-worktree or assume-unchanged index flags.
    tracked = git("ls-files", "-v", "--", "backend").splitlines()
    _require(bool(tracked) and all(item.startswith("H ") for item in tracked))
    for relative in ("backend/scripts/windows_m4.py", "backend/scripts/observe_m4.py",
                     "backend/requirements.lock"):
        path = root / relative
        _require(path.resolve(strict=True) == path)
        _require(path.read_text(encoding="utf-8").strip() == git("show", f"{revision}:{relative}"))


def _failure(stage: str, code: int) -> tuple[int, Report]:
    return code, {"scope": "m4_windows_launcher", "status": "incomplete", "stage": stage,
                  "exit_code": code}


def launch(revision: str) -> tuple[int, Report]:
    stage, code = "checkout", 3
    try:
        _require(re.fullmatch("[a-f0-9]{40}", revision) is not None)
        local = _profile()
        _require(len(SCRIPT.parents) >= 3)
        root = SCRIPT.parents[2]
        _require(root.is_relative_to(local) and root != local)
        _require(SCRIPT == root / "backend" / "scripts" / "windows_m4.py")
        marker = local / MARKER
        if os.path.lexists(marker) or os.path.lexists(marker.with_suffix(".started")):
            return _failure("previous_attempt", 5)
        env = _environment()
        _verify(root, revision, env, prepared=False)
        backend = root / "backend"
        python = str(backend / ".venv" / "Scripts" / "python.exe")
        stage, code = "environment", 4
        logs = root / "logs"
        logs.mkdir()
        with (logs / "windows-m4.log").open("xb") as log:
            def setup(*args: str, timeout: int) -> None:
                subprocess.run(
                    args, cwd=backend, env=env, stdin=subprocess.DEVNULL, stdout=log,
                    stderr=subprocess.STDOUT, check=True, timeout=timeout,
                )

            setup(sys.executable, "-I", "-B", "-m", "venv", ".venv", timeout=180)
            stage = "dependencies"
            setup(
                python, "-I", "-B", "-m", "pip", "--isolated", "install", "--no-input",
                "--disable-pip-version-check", "--no-cache-dir", "--retries", "0",
                "--require-hashes", "--only-binary=:all:", "--no-deps",
                "-r", "requirements.lock", timeout=900,
            )
            stage = "preflight"
            setup(
                python, "-E", "-s", "-B", "-c",
                "import scripts.observe_m4, sqlite3; from urllib.request import getproxies; "
                "sqlite3.connect(':memory:').close(); proxies = getproxies().values(); "
                "raise SystemExit(any(v.lower().startswith('socks') for v in proxies))",
                timeout=60,
            )
            stage, code = "checkout", 3
            _verify(root, revision, env, prepared=True)
            command = [python, "-E", "-s", "-B", "-m", "scripts.observe_m4",
                       "--revision", revision, "--once"]
            child = {**env, "AUTOTRADER_M4_PILOT": "1"}
            # Commit the one-use claim immediately before launch. Never remove it,
            # including after a lost process reply, interruption or failed observation.
            stage, code = "attempt_marker", 5
            with marker.open("xb") as claim:
                claim.write(revision.encode("ascii"))
                claim.flush()
                os.fsync(claim.fileno())
            stage, code = "observation", 2
            result = subprocess.run(
                command, cwd=backend, env=child, stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=log, timeout=600,
            )
            stage = "summary"
            _require(result.returncode in STATUS and len(result.stdout) <= 262_144)
            report = json.loads(result.stdout)
            _require(isinstance(report, dict) and report.get("scope") == "m4_public_observation")
            _require(report.get("status") == STATUS[result.returncode])
            json.dumps(report, allow_nan=False)
            return result.returncode, report
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, KeyboardInterrupt):
        return _failure(stage, code)


def main() -> int:
    if len(sys.argv) != 3 or sys.argv[1] != "--revision":
        code, report = _failure("arguments", 3)
    else:
        code, report = launch(sys.argv[2])
    print(json.dumps(report, allow_nan=False))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
