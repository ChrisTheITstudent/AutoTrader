"""Run one public-only M3 developer hour from a clean, pinned checkout."""

import argparse
import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import httpx

from app.market_data.aud_venues import BTC_BASE, BTCM, fetch, latest, verify_market
from app.market_data.models import FeedError
from scripts.extended_review import review
from scripts.windows_m3 import verify_checkout

ROOT = Path(__file__).resolve().parents[1]


async def preflight() -> None:
    """Check both public routes. Do not seed the collector with these observations."""
    async with asyncio.timeout(25), httpx.AsyncClient(timeout=8, follow_redirects=False) as client:
        verify_market(await fetch(client, BTC_BASE))
        trades = await fetch(client, BTC_BASE + "/USDT-AUD/trades?limit=10")
        latest(BTCM, trades, time.time_ns() // 1_000_000)


def collect(folder: Path) -> int:
    env = {
        k: v for k, v in os.environ.items() if not k.upper().startswith(("AUTOTRADER_", "PYTHON"))
    }
    env["AUTOTRADER_DEPTH_SAMPLE_MS"] = "250"
    command = [
        sys.executable, "-E", "-s", "-u", "-m", "scripts.market_data_soak",
        "--seconds", "3600", "--warmup-seconds", "60", "--journal", "--shadow-journal",
    ]
    with (folder / "market.out").open("xb") as out, (folder / "market.err").open("xb") as err:
        return subprocess.run(
            command, cwd=ROOT, env=env, stdout=out, stderr=err, timeout=4200, check=False
        ).returncode


def run(expected: str) -> int:
    verify_checkout(expected)
    folder = ROOT / "logs"
    folder.mkdir(mode=0o700, exist_ok=False)
    result: dict[str, Any] = {"commit": expected, "passed": False, "stage": "preflight"}
    # Preserve the attempted revision even if the environment terminates the process.
    (folder / "started.json").write_text(json.dumps(result), encoding="utf-8")
    try:
        asyncio.run(preflight())
        result["stage"] = "collection"
        print("Public endpoints responded. Starting a new one-hour check.", flush=True)
        code = collect(folder)
        result.update(stage="review", exit_code=code)
        (folder / "market.exit").write_text(str(code), encoding="ascii")
        checked = review(folder, code)
        result["stage"] = "revision"
        verify_checkout(expected)
        passed = code == 0 and checked["passed"] is True
        result.update(stage="complete", evidence=checked, passed=passed)
    except KeyboardInterrupt:
        result["failure"] = "interrupted"
    except (OSError, httpx.HTTPError, ValueError, FeedError, subprocess.SubprocessError,
            TypeError, KeyError, ArithmeticError, IndexError, RecursionError) as exc:
        # Never copy a provider's response, request headers or local paths into the summary.
        result["failure"] = type(exc).__name__
    destination = folder / "hour-summary.json"
    with destination.open("x", encoding="utf-8") as output:
        json.dump(result, output, indent=2, allow_nan=False)
    print(f"Stage {result['stage']}. Passed {result['passed']}. Summary saved to {destination}")
    return int(result["passed"] is not True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("commit")
    args = parser.parse_args()
    if sys.version_info[:2] != (3, 12) or sys.maxsize <= 2**32:
        parser.error("Use the locked 64-bit Python 3.12 environment")
    sys.exit(run(args.commit))
