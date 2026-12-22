"""Run from a fresh, pinned Windows checkout with py -3.12 -I scripts/windows_m3.py SHA."""

import ctypes
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def verify_checkout(expected: str) -> None:
    def git(*args: str) -> str:
        return subprocess.check_output(
            ["git", *args], cwd=ROOT.parent, text=True, timeout=30
        ).strip()

    if (
        not re.fullmatch("[a-f0-9]{40}", expected)
        or git("branch", "--show-current") != "main"
        or git("rev-parse", "HEAD") != expected
        or git("rev-parse", "refs/remotes/origin/main") != expected
        or git("status", "--porcelain")
    ):
        raise ValueError("Expected clean main at the reviewed revision")


def run(expected: str) -> int:
    verify_checkout(expected)
    venv = ROOT / ".venv"
    logs = ROOT / "logs"
    if venv.exists() or logs.exists():
        raise ValueError("Use a fresh checkout for each run")
    env = {
        k: v for k, v in os.environ.items() if not k.upper().startswith(("AUTOTRADER_", "PYTHON"))
    }
    python = str(venv / "Scripts" / "python.exe")

    def step(*args: str, timeout: int, check: bool = True) -> int:
        return subprocess.run(args, cwd=ROOT, env=env, timeout=timeout, check=check).returncode

    step(sys.executable, "-I", "-m", "venv", ".venv", timeout=180)
    step(
        python,
        "-I",
        "-m",
        "pip",
        "--isolated",
        "install",
        "--require-hashes",
        "--only-binary=:all:",
        "--disable-pip-version-check",
        "-r",
        "requirements-dev.lock",
        timeout=900,
    )
    step(python, "-E", "-s", "-m", "pytest", "tests/test_paper_controls.py", timeout=300)
    verify_checkout(expected)
    code = step(python, "-E", "-s", "-m", "scripts.owner_m3", expected, timeout=2520, check=False)
    [report] = logs.glob("m3-*/report.json")
    result = json.loads(report.read_bytes())
    if result["commit"] != expected:
        raise ValueError("Unexpected report revision")
    result["paper_controls_exit"] = 0
    result["owner_runner_exit"] = code
    destination = logs / "owner-summary.json"
    with destination.open("x", encoding="utf-8") as output:
        json.dump(result, output, indent=2, allow_nan=False)
    print(f"Share only {destination}")
    return int(code != 0 or result["passed"] is not True)


if __name__ == "__main__":
    if (
        sys.platform != "win32"
        or sys.version_info[:2] != (3, 12)
        or ctypes.sizeof(ctypes.c_void_p) != 8
    ):
        sys.exit("Requires 64-bit Windows Python 3.12")
    [revision] = sys.argv[1:]
    sys.exit(run(revision))
