"""Opt-in public-only smoke/soak; temporary database, never trades or uses credentials."""
import argparse
import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def collect(client: TestClient) -> dict[str, Any]:
    status = client.get("/api/status").json()
    if (
        status["mode"] != "paper" or status["live_execution_enabled"]
        or status["paper_execution_enabled"] or status["learning_enabled"]
    ):
        raise RuntimeError("Execution safeguard failed")
    candles = client.get("/api/market-data/status").json()
    micro = client.get("/api/market-data/micro/status").json()
    depth = client.get("/api/market-data/depth/status").json()
    aud = client.get("/api/market-data/aud/status").json()
    reference = client.get("/api/market-data/reference/status").json()
    if reference["execution_data_available_from_fallback"]:
        raise RuntimeError("Reference execution safeguard failed")
    return {
        "reference": bool(reference["reference_available"]),
        "secondary_ready": bool(reference["redundancy_ready"]),
        "kraken_ready": all(
            any(v["source"] == "kraken_spot" and v["eligible"] for v in item["backup_venues"])
            for item in reference["symbols"]
        ),
        "okx_ready": all(
            any(v["source"] == "okx_spot" and v["eligible"] for v in item["backup_venues"])
            for item in reference["symbols"]
        ),
        "reference_fallback_entries": reference["fallback_entries_this_run"],
        "candles": bool(candles["connected"]),
        "micro": bool(micro["connected"]),
        "depth": bool(depth["connected"]),
        "aud": bool(aud["fresh"] and all(
            item["indicative_aud"] is not None for item in aud["symbols"]
        )),
        "candle_reconnects": candles["reconnects"],
        "micro_reconnects": micro["reconnects"],
        "depth_resyncs": sum(item["resyncs"] for item in depth["symbols"]),
        "depth_sequence_gaps": sum(item["sequence_gaps_this_run"] for item in depth["symbols"]),
        "unrepaired_trade_gaps": micro["unrepaired_gaps_this_run"],
    }


def temporary_db_bytes(directory: Path) -> int:
    total = 0
    for path in directory.glob("soak.db*"):
        try:
            total += path.stat().st_size
        except FileNotFoundError:
            # SQLite can delete its transient journal between glob and stat.
            continue
    return total


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=int, default=300)
    parser.add_argument("--warmup-seconds", type=int, default=45)
    args = parser.parse_args()
    if not 60 <= args.seconds <= 3600 or not 15 <= args.warmup_seconds <= 120:
        parser.error("Use 60-3600 seconds and 15-120 warmup seconds")
    with tempfile.TemporaryDirectory(prefix="autotrader-m2-soak-") as tmp:
        db = Path(tmp) / "soak.db"
        os.environ.update({
            "AUTOTRADER_DATABASE_URL": f"sqlite:///{db.as_posix()}",
            "AUTOTRADER_MODE": "paper",
            "AUTOTRADER_MARKET_DATA_ENABLED": "true",
            "AUTOTRADER_MICRO_DATA_ENABLED": "true",
            "AUTOTRADER_DEPTH_DATA_ENABLED": "true",
            "AUTOTRADER_AUD_REFERENCE_ENABLED": "true",
            "AUTOTRADER_REDUNDANT_REFERENCE_ENABLED": "true",
            "AUTOTRADER_MARKET_DATA_SYMBOLS": '["BTCUSDT","ETHUSDT"]',
            "AUTOTRADER_STARTING_CAPITAL_AUD": "50.00",
        })
        settings = Settings()
        command.upgrade(Config("alembic.ini"), "head")
        with TestClient(create_app(settings)) as client:
            components = ("candles", "micro", "depth", "aud", "reference", "secondary_ready")
            warmup_until = time.monotonic() + args.warmup_seconds
            warmed = False
            latest = collect(client)
            while time.monotonic() < warmup_until:
                latest = collect(client)
                if all(latest[name] for name in components):
                    warmed = True
                    break
                time.sleep(2)
            started, cpu_started = time.monotonic(), time.process_time()
            measured = (*components, "kraken_ready", "okx_ready")
            healthy = dict.fromkeys(measured, 0)
            polls = 0
            peak_db_bytes = 0
            while time.monotonic() - started < args.seconds:
                latest = collect(client)
                polls += 1
                for name in measured:
                    healthy[name] += int(latest[name])
                peak_db_bytes = max(peak_db_bytes, temporary_db_bytes(Path(tmp)))
                time.sleep(2)
            elapsed = time.monotonic() - started
            pct = {name: round(count / polls * 100, 2) for name, count in healthy.items()}
            passed = warmed and all(pct[name] >= 95 for name in components)
            result = {
                "passed": passed, "warmup_passed": warmed, "polls": polls,
                "elapsed_seconds": round(elapsed, 2), "healthy_poll_percent": pct,
                "cpu_process_seconds": round(time.process_time() - cpu_started, 2),
                "peak_temporary_sqlite_bytes": peak_db_bytes,
                "final_quality_counters": {
                    key: value for key, value in latest.items() if key not in measured
                },
                "live_execution_enabled": False,
                "note": "Public-only temporary data; poll-based health, not continuous proof.",
            }
            print(json.dumps(result, indent=2))
            return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
