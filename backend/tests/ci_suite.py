"""Run every pytest node once on the same CI host, with two isolated processes."""

import re
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

# These three full reproductions account for about half the serial run time.
# Keep each module and its fixtures together. New modules join the other group.
REPLAYS = {"tests/test_exit_replay.py", "tests/test_ml_lab.py", "tests/test_strategy_experiment.py"}
COMMAND = [sys.executable, "-m", "pytest", "--color=no"]


def _collect() -> list[str]:
    process = subprocess.run(
        [*COMMAND, "-o", "addopts=", "--collect-only", "-q"], text=True, stdout=subprocess.PIPE,
    )
    nodes = [s for s in process.stdout.splitlines() if s.startswith("tests/") and "::" in s]
    count = re.search(r"^(\d+) tests collected in ", process.stdout, re.MULTILINE)
    if (process.returncode or not count or int(count[1]) != len(nodes)
            or not nodes or len(set(nodes)) != len(nodes)):
        print(process.stdout)
        raise SystemExit("Cannot confirm complete pytest collection")
    return nodes


def _run(paths: list[str]) -> list[str]:
    if not paths:
        raise SystemExit("Empty test group")
    with TemporaryDirectory() as cache:
        process = subprocess.run(
            [*COMMAND, "-o", f"cache_dir={cache}", "-rps", *paths],
            text=True, stdout=subprocess.PIPE,
        )
    passed, summary = [], []
    for line in process.stdout.splitlines():
        if line.startswith("PASSED tests/"):
            passed.append(line.removeprefix("PASSED "))
        else:
            summary.append(line)
    print("\n".join(summary), flush=True)
    if process.returncode:
        raise SystemExit("Backend pytest group failed")
    return passed


def main() -> None:
    if len(sys.argv) != 1 or not Path("tests/ci_suite.py").is_file():
        raise SystemExit("Run python tests/ci_suite.py from backend with no arguments")
    expected = _collect()
    files = sorted({n.partition("::")[0] for n in expected})
    groups = [[f for f in files if (f in REPLAYS) == selected] for selected in (True, False)]
    with ThreadPoolExecutor(max_workers=2) as pool:
        passed = [node for group in pool.map(_run, groups) for node in group]
    if Counter(passed) != Counter(expected):
        missing = len(Counter(expected) - Counter(passed))
        extra = len(Counter(passed) - Counter(expected))
        raise SystemExit(f"Backend test count mismatch. Missing {missing}, extra {extra}")
    print(f"Verified all {len(expected)} collected backend tests passed exactly once.")


if __name__ == "__main__":
    main()
