"""Run the M2 owner-host check from a clean, up-to-date main checkout."""

import json
import os
import platform
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from scripts.sampling_evidence import verify_schedule

BACKEND = Path(__file__).resolve().parents[1]
SYMBOLS = {"BTCUSDT", "ETHUSDT"}
REQUIRED = ("candles", "micro", "depth", "aud", "aud_trade", "reference", "secondary_ready")


def git(*args: str) -> str:
    return subprocess.check_output(
        ["git", *args], cwd=BACKEND.parent, text=True, stderr=subprocess.DEVNULL, timeout=30
    ).strip()


def revision() -> str:
    commit = git("rev-parse", "HEAD")
    if (
        git("branch", "--show-current") != "main"
        or git("status", "--porcelain")
        or git("rev-parse", "refs/remotes/origin/main") != commit
    ):
        raise ValueError("Use a clean main checkout matching origin/main")
    return commit


AUD_VENUES = {"kraken_spot", "independent_reserve", "btc_markets", "coinjar", "okx_spot"}
AUD_OUTCOMES = {
    "primary",
    "backup",
    "disagreement",
    "symbol_unavailable_or_unaligned",
    "uncorroborated",
    "all_observing_none_fresh",
    "impaired_feed_none_fresh",
}


def coherent_aud_evidence(report: dict[str, Any]) -> bool:
    """Reconcile diagnostic counters against the separately counted source polls."""
    data = report["aud_evidence"]
    polls = report["polls"]
    sources = report["aud_trade_source_polls"]
    outcomes = data["outcomes"]
    selected = data["backup_selected_polls"]
    fresh = data["fresh_polls"]
    observing = data["observing_polls"]
    for counts, allowed in (
        (outcomes, AUD_OUTCOMES),
        (fresh, AUD_VENUES),
        (observing, AUD_VENUES),
        (selected, AUD_VENUES - {"kraken_spot"}),
        (report["aud_backup_fresh_polls"], AUD_VENUES - {"kraken_spot"}),
    ):
        if (
            not isinstance(counts, dict)
            or set(counts) - allowed
            or any(type(n) is not int or not 0 <= n <= polls for n in counts.values())
        ):
            return False
    return bool(
        type(data["polls"]) is int
        and data["polls"] == polls == sum(outcomes.values())
        and outcomes.get("primary", 0) == sources.get("kraken_spot", 0)
        and outcomes.get("backup", 0) == sum(selected.values())
        and selected == {k: v for k, v in sources.items() if k != "kraken_spot"}
        and report["aud_backup_fresh_polls"]
        == {k: v for k, v in fresh.items() if k != "kraken_spot"}
        and all(sources.get(k, 0) <= fresh.get(k, 0) <= observing.get(k, 0) for k in AUD_VENUES)
    )


def assess(report: dict[str, Any], *, require_timing: bool = False) -> list[str]:
    """Check raw counts and archive evidence independently of the summary booleans."""
    reasons: list[str] = []
    if report["system"] != "Windows" or not report["python"].startswith("3.12."):
        reasons.append("host")
    elapsed = report["elapsed_seconds"]
    if (
        report["requested_seconds"] != 1800
        or type(elapsed) not in (int, float)
        or not 1800 <= elapsed < 1860
    ):
        reasons.append("duration")
    try:
        verify_schedule(report, require_timing=require_timing)
    except ValueError:
        reasons.append("sampling_evidence")
    if any(
        report[k] is not False
        for k in ("live_execution_enabled", "paper_execution_enabled", "learning_enabled")
    ):
        reasons.append("execution_safeguards")
    if report["stale_seconds"] != 15 or report["deviation_bps"] != 100:
        reasons.append("unexpected_settings")
    counters = report["final_quality_counters"]
    if counters["candle_gap_flag"] is not False or counters["unrepaired_trade_gaps"] != 0:
        reasons.append("unresolved_gaps")
    polls = report["polls"]
    if type(polls) is not int or not 855 <= polls <= 900:
        reasons.append("sampling")
    sources = report["aud_trade_source_polls"]
    if (
        set(sources) - AUD_VENUES
        or any(type(value) is not int or value < 0 for value in sources.values())
        or sum(sources.values()) != report["healthy_polls"]["aud_trade"]
        or sum(sources.values()) + report["midpoint_selected_polls"] > polls
    ):
        reasons.append("aud_provenance")
    if not coherent_aud_evidence(report):
        reasons.append("aud_evidence")
    transports = report["aud_transport_polls"]
    connected = report["healthy_polls"]["aud_stream_connected"]
    if (
        set(transports) - {"rest", "stream"}
        or any(type(n) is not int or n < 0 for n in transports.values())
        or sum(transports.values()) != sources.get("kraken_spot", 0)
        or type(connected) is not int
        or not 0 < connected <= polls
        or transports.get("stream", 0) > connected
    ):
        reasons.append("aud_transport")
    health = report["healthy_polls"]
    if (
        any(
            type(health[key]) is not int or not 0 <= health[key] <= polls
            for key in ("quote_usable", "quote_primary", "quote_backup", "aud_quote", "book_fresh")
        )
        or health["quote_usable"] * 100 <= 95 * polls
        or health["quote_primary"] + health["quote_backup"] != health["quote_usable"]
        or health["quote_primary"] > health["aud_quote"]
        or health["quote_backup"] > min(health["book_fresh"], polls - health["aud_quote"])
        or health["book_fresh"] == 0
        or report["quote_gate_passed"] is not True
    ):
        reasons.append("quote_coverage")
    windows = report["aud_five_minute_windows"]
    if (
        len(windows) != 6
        or any(
            set(w) != {"polls", "trade", "midpoint", "unavailable"}
            or any(type(n) is not int or n < 0 for n in w.values())
            or not 0 < w["polls"] == w["trade"] + w["midpoint"] + w["unavailable"]
            for w in windows
        )
        or sum(w["polls"] for w in windows) != polls
        or sum(w["trade"] for w in windows) != sum(sources.values())
        or sum(w["midpoint"] for w in windows) > report["midpoint_selected_polls"]
        or sum(w["unavailable"] for w in windows) != polls - report["healthy_polls"]["aud"]
    ):
        reasons.append("aud_windows")
    for key in REQUIRED:
        count = report["healthy_polls"][key]
        if type(count) is not int or not 95 * polls <= 100 * count <= 100 * polls:
            reasons.append(key)
    for key in (
        "passed",
        "operational_passed",
        "warmup_passed",
        "sampling_coverage_passed",
        "archive_quality_passed",
        "trade_only_aud_gate_passed",
        "drills_passed",
    ):
        if report[key] is not True:
            reasons.append(key)
    drills = report["reference_drills"]
    if len(drills) != 6 or any(set(period) != SYMBOLS for period in drills):
        reasons.append("drill_coverage")
    else:
        for symbol in sorted(SYMBOLS):
            rows = [period[symbol] for period in drills]
            if sum(row["polls"] for row in rows) != polls or any(
                row["passed"] is not True
                or row["unavailable_polls"]
                or sum(row["fallback_polls"].values()) < 3
                or not 5000 <= row["primary_recovery_ms"] <= 30000
                for row in rows
            ):
                reasons.append(symbol + "_recovery")
    archives = report["archive_replay"]
    if set(archives) != SYMBOLS:
        reasons.append("archive_symbols")
    for symbol, item in archives.items():
        if (
            item["verified"] is not True
            or item["streams_present"] is not True
            or item["counts"].get("kraken_spot/aud_quote", 0) < 1
            or item["counts"].get("independent_reserve/aud_quote", 0) < 1
            or item["counts"].get("independent_reserve/aud_venue", 0) < 1
            or item["counts"].get("btc_markets/aud_venue", 0) < 1
            or item["counts"].get("coinjar/aud_venue", 0) < 1
            or item["counts"].get("okx_spot/aud_venue", 0) < 1
            or item["expected_full_minutes"] < 29
            or item["full_minutes_complete"] is not True
            or item["missing_open_ms"]
            or item["missing_internal_trade_ids"]
            or item["missing_internal_minutes"]
        ):
            reasons.append(symbol + "_archive")
            continue
        segments = item["segments"]
        if (
            not segments
            or segments[0]["start_ms"] != item["start_ms"]
            or segments[-1]["end_ms"] != item["end_ms"]
            or item["end_ms"] - item["start_ms"] < 1800000
            or any(
                a["end_ms"] != b["start_ms"] for a, b in zip(segments, segments[1:], strict=False)
            )
            or any(
                not 0 < s["end_ms"] - s["start_ms"] <= 300000 or s["events"] <= 0 for s in segments
            )
            or sum(s["events"] for s in segments) != item["events"]
        ):
            reasons.append(symbol + "_segments")
    return reasons


def execute() -> dict[str, Any]:
    if platform.system() != "Windows" or sys.version_info[:2] != (3, 12):
        raise ValueError("Requires Windows with Python 3.12")
    commit = revision()
    env = {
        k: v for k, v in os.environ.items() if not k.upper().startswith(("AUTOTRADER_", "PYTHON"))
    }
    env["PIP_CONFIG_FILE"] = os.devnull
    with tempfile.TemporaryDirectory(prefix="m2-check-") as tmp:
        python = Path(tmp) / "Scripts" / "python.exe"
        for args in (
            [sys.executable, "-I", "-m", "venv", tmp],
            [
                str(python),
                "-m",
                "pip",
                "--isolated",
                "install",
                "--require-hashes",
                "--only-binary=:all:",
                "--disable-pip-version-check",
                "-r",
                "requirements-dev.lock",
            ],
        ):
            subprocess.run(
                args, cwd=BACKEND, env=env, check=True, stdout=subprocess.DEVNULL, timeout=600
            )
        print("Running 30-minute public-data check. Keep Windows awake.", file=sys.stderr)
        run = subprocess.run(
            [
                str(python),
                "-m",
                "scripts.market_data_soak",
                "--journal",
                "--seconds",
                "1800",
                "--warmup-seconds",
                "60",
            ],
            cwd=BACKEND,
            env=env,
            text=True,
            stdout=subprocess.PIPE,
            timeout=2400,
            check=False,
        )
    report = json.loads(run.stdout)
    reasons = assess(report)
    if run.returncode != 0:
        reasons.append("process_exit")
    if revision() != commit:
        reasons.append("revision_changed")
    return {
        "commit": commit,
        "owner_check_passed": not reasons,
        "failures": reasons,
        "evidence": report,
    }


def main() -> int:
    try:
        result = execute()
        directory = BACKEND / "logs"
        directory.mkdir(exist_ok=True)
        path = directory / f"m2-{time.time_ns()}.json"
        with path.open("x", encoding="utf-8") as stream:
            json.dump(result, stream, indent=2)
        print(f"Saved backend/logs/{path.name}", file=sys.stderr)
        if result["failures"]:
            evidence = result["evidence"]
            print(
                f"Windows checks failed: {', '.join(result['failures'])}. "
                f"Measured {evidence['polls']} polls (required 855-900).",
                file=sys.stderr,
            )
        print(json.dumps(result))
        return 0 if result["owner_check_passed"] else 1
    except (OSError, ValueError, subprocess.SubprocessError, KeyError, TypeError) as exc:
        print(
            f"Acceptance incomplete ({type(exc).__name__}). Check host, Git, pip and network.",
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
