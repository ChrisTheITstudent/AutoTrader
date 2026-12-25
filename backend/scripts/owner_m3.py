"""Windows acceptance runner for two isolated processes in a clean owner checkout."""

import argparse
import ctypes
import json
import math
import os
import platform
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path
from typing import Any

from scripts.acceptance import BACKEND, assess, revision
from scripts.owner_progress import explain, wait_for_workers
from scripts.review_drills import check_market_drills
from scripts.review_evidence import parse, review


def peak_bytes() -> int:
    """Read the process high-water mark without installing another dependency."""
    if sys.platform != "win32":
        import resource

        return int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss) * (
            1024 if sys.platform == "linux" else 1
        )

    class Counters(ctypes.Structure):
        _fields_ = [
            ("size", ctypes.c_uint32),
            ("faults", ctypes.c_uint32),
            ("peak", ctypes.c_size_t),
            ("rest", ctypes.c_size_t * 7),
        ]

    stats = Counters()
    stats.size = ctypes.sizeof(stats)
    handle = ctypes.windll.kernel32.GetCurrentProcess
    handle.restype = ctypes.c_void_p
    if not ctypes.windll.psapi.GetProcessMemoryInfo(
        ctypes.c_void_p(handle()), ctypes.byref(stats), stats.size
    ):
        raise OSError("working set unavailable")
    return int(stats.peak)


def worker(name: str, folder: Path) -> int:
    if name == "paper":
        from scripts.paper_wall import exercise

        report = exercise(folder / "ledger")
        (folder / "paper.json").write_text(json.dumps(report), encoding="utf8")
        code = 0
    else:
        from scripts.market_data_soak import main as soak

        sys.argv = ["market_data_soak", "--journal", "--seconds", "1800", "--warmup-seconds", "60"]
        code = soak()
    (folder / f"{name}.peak").write_text(str(peak_bytes()), encoding="ascii")
    return code


def validate_paper(report: dict[str, Any]) -> list[str]:
    result = report["result"]
    balance = result["balance"]
    position = balance["positions"]["BTCUSDT"]
    expected = Decimal(50) + 90 * (Decimal("8.97512338") - Decimal("9.018009"))
    issues = []
    if not (1800 <= report["elapsed_s"] < 1860 and 0 <= report["max_start_lag_s"] < 10):
        issues.append("paper_timing")
    if report["pause_after"] != 61 or report["rollback_at"] != 121:
        issues.append("paper_recovery")
    if (
        result["decisions"] != 180
        or result["filled"] != 180
        or result["rejected"] != 0
        or set(balance["positions"]) != {"BTCUSDT"}
        or Decimal(balance["fees_aud"]) != 90 * Decimal("0.03598621060")
        or Decimal(position["quantity"]) != 0
        or Decimal(position["basis_aud"]) != 0
        or Decimal(balance["cash_aud"]) != expected
        or Decimal(balance["realized_aud"]) != expected - 50
    ):
        issues.append("paper_accounting")
    if not math.isfinite(report["cpu_s"]) or report["cpu_s"] <= 0 or report["ledger_bytes"] <= 0:
        issues.append("paper_resources")
    return issues


def launch(name: str, folder: Path) -> int:
    env = {
        k: v for k, v in os.environ.items() if not k.upper().startswith(("AUTOTRADER_", "PYTHON"))
    }
    env["AUTOTRADER_DEPTH_SAMPLE_MS"] = "250"
    with (
        (folder / f"{name}.out").open("xb") as output,
        (folder / f"{name}.err").open("xb") as errors,
    ):
        try:
            return subprocess.run(
                [
                    sys.executable,
                    "-E",
                    "-s",
                    "-m",
                    "scripts.owner_m3",
                    "--worker",
                    name,
                    str(folder),
                ],
                cwd=BACKEND,
                env=env,
                stdout=output,
                stderr=errors,
                timeout=2400,
                check=False,
            ).returncode
        except subprocess.TimeoutExpired:
            return 124


def callback_errors(path: Path) -> int:
    """Count fatal asyncio diagnostics without copying private stderr to the report."""
    markers = (
        b"Fatal error on",
        b"Exception in callback",
        b"InvalidStateError",
        b"exception was never retrieved",
        b"Task was destroyed but it is pending",
    )
    with path.open("rb") as stream:
        return sum(any(marker in line for marker in markers) for line in stream)


def execute(expected: str) -> int:
    if (
        platform.system() != "Windows"
        or sys.version_info[:2] != (3, 12)
        or ctypes.sizeof(ctypes.c_void_p) != 8
        or revision() != expected
    ):
        raise ValueError("Use an approved clean Windows main checkout and 64-bit Python 3.12")
    folder = BACKEND / "logs" / f"m3-{time.time_ns()}"
    folder.mkdir(parents=True)
    print(f"Keep Windows awake for 30 minutes plus warmup. Evidence in {folder}", flush=True)
    previous = set(folder.parent.glob("soak-*.jsonl"))
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = {name: pool.submit(launch, name, folder) for name in ("paper", "market")}
        exits = wait_for_workers(jobs)
    failures = [name + "_exit" for name, code in exits.items() if code]
    result: dict[str, Any] = dict(commit=expected, exits=exits, failures=failures)
    try:
        diagnostics = {name: callback_errors(folder / f"{name}.err") for name in exits}
        result["async_error_lines"] = diagnostics
        failures.extend(name + "_async_error" for name, count in diagnostics.items() if count)
        paper = parse((folder / "paper.json").read_bytes())
        result["paper"] = paper
        failures.extend(validate_paper(paper))
        market = parse((folder / "market.out").read_bytes())
        result["market"] = market
        try:
            check_market_drills(market)
        except ValueError:
            failures.append("inconsistent_drill_evidence")
        else:
            failures.extend(assess(market, require_timing=True))
        result["review_flags"] = []
        if market.get("aud_disagreement_polls", 0):
            result["review_flags"].append("aud_provider_disagreement")
        if market["aud_evidence"]["gap_open"]:
            result["review_flags"].append("aud_gap_open_at_end")
        if 100 * market["healthy_polls"]["aud_trade"] == 95 * market["polls"]:
            result["review_flags"].append("aud_trade_at_minimum")
        if market.get("missed_slots", 0) or market.get("scheduled_polls", 0) > market["polls"]:
            result["review_flags"].append("market_missed_slots")
        [journal] = set(folder.parent.glob("soak-*.jsonl")) - previous
        rows = [parse(line) for line in journal.read_bytes().splitlines()]
        result["journal_review"] = review(rows)
        if rows[-1]["evidence"] != market:
            failures.append("mismatched_journal")
        # Raw Kraken freshness is distinct from selection after the disagreement veto.
        elif any(w["aud_quote"] == 0 for w in result["journal_review"].get("windows", [])):
            result["review_flags"].append("kraken_aud_quote_absent_5m")
        peaks = {name: int((folder / f"{name}.peak").read_text(encoding="ascii")) for name in exits}
        result["peak_working_set_bytes"] = peaks
        if min(peaks.values()) <= 0:
            failures.append("memory_profile")
        if revision() != expected:
            failures.append("revision_changed")
    except (
        OSError,
        ValueError,
        ArithmeticError,
        AttributeError,
        KeyError,
        TypeError,
        IndexError,
        subprocess.SubprocessError,
    ) as exc:
        failures.append("incomplete_" + type(exc).__name__)
    result["passed"] = not failures
    path = folder / "report.json"
    with path.open("x", encoding="utf8") as stream:
        json.dump(result, stream, indent=2)
    print(f"Report {path}", flush=True)
    for line in explain(result):
        print(line, flush=True)
    if result.get("review_flags"):
        print("Review required: " + ", ".join(result["review_flags"]))
    print("Failed checks " + ", ".join(failures) if failures else "Owner checks passed")
    return int(bool(failures))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", choices=["market", "paper"])
    parser.add_argument("target")
    args = parser.parse_args()
    sys.exit(worker(args.worker, Path(args.target)) if args.worker else execute(args.target))
