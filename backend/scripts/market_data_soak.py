"""Opt-in public-only smoke/soak; temporary database, never trades or uses credentials."""
import argparse
import json
import os
import platform
import sys
import tempfile
import time
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from app.access import ReadAccess
from app.config import Settings
from app.db import make_engine
from app.main import create_app
from app.market_data.archive import capture, replay, save, window_quality
from app.market_data.models import FeedError
from scripts.aud_evidence import AudEvidence, Journal
from scripts.quote_evidence import QuoteEvidence
from scripts.reference_drill import Exercises
from scripts.soak_timing import PollTiming


def _slot_at(started: float, now: float) -> int:
    """Match absolute deadlines even when subtraction rounds a boundary down."""
    candidate = int((now - started) // 2)
    if now < started + 2 * candidate:
        return candidate - 1
    if now >= started + 2 * (candidate + 1):
        return candidate + 1
    return candidate


def poll_slots(started: float, seconds: int, timing: PollTiming | None = None) -> Iterator[int]:
    """Schedule poll starts every two seconds. Skip missed slots without backfilling."""
    end = started + seconds
    slot = 0
    while True:
        deadline = min(end, started + 2 * slot)
        now = time.monotonic()
        while now < deadline:
            time.sleep(deadline - now)
            now = time.monotonic()
        if now >= end:
            if timing is not None:
                total = (seconds + 1) // 2
                timing.wake(min(slot, total), total, now - deadline, terminal=True)
            return
        # A delayed wake belongs to the current slot, never to a past slot.
        actual = _slot_at(started, now)
        if timing is not None:
            timing.wake(slot, actual, now - deadline)
        slot = actual
        yield slot
        slot += 1
        # A slow collection must not cause an immediate catch-up burst.
        now = time.monotonic()
        if started + 2 * slot < now:
            slot = _slot_at(started, now) + 1


def collect(
    client: TestClient, exercises: Exercises | None = None, started: float = 0,
    timing: PollTiming | None = None,
) -> dict[str, Any]:
    def read(phase: str, path: str) -> dict[str, Any]:
        before = time.monotonic()
        data: dict[str, Any] = client.get(path).json()
        if timing is not None:
            timing.measure(phase, time.monotonic() - before)
        return data

    status = read("safety", "/api/status")
    if (
        status["mode"] != "paper" or status["live_execution_enabled"]
        or status["paper_execution_enabled"] or status["learning_enabled"]
    ):
        raise RuntimeError("Execution safeguard failed")
    candles = read("candles", "/api/market-data/status")
    micro = read("micro", "/api/market-data/micro/status")
    depth = read("depth", "/api/market-data/depth/status")
    aud = read("aud", "/api/market-data/aud/status")
    aud["observed_ms"] = time.time_ns() // 1_000_000
    reference = read("reference", "/api/market-data/reference/status")
    if reference["execution_data_available_from_fallback"]:
        raise RuntimeError("Reference execution safeguard failed")
    if exercises is not None:
        before = time.monotonic()
        exercises.sample(reference, time.time_ns() // 1_000_000,
                         int((time.monotonic() - started) * 1000))
        if timing is not None:
            timing.measure("drills", time.monotonic() - before)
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
        "aud_trade": bool(aud["basis"] == "last_trade" and len(aud["symbols"]) == 2 and all(
            item["indicative_aud"] is not None for item in aud["symbols"]
        )),
        "aud_status": aud,
        "aud_quote": aud["quote_fresh"],
        "book_fresh": aud["book"]["fresh"],
        "quote_usable": aud["quote_usable"],
        "quote_backup": aud["quote_source"] == "independent_reserve",
        "quote_primary": aud["quote_source"] == "kraken_spot",
        "book_recovery": {
            k: aud["book"][k] for k in ("state", "error", "failures", "recoveries", "wide_books")
        },
        "quote_recovery": aud["quote_recovery"],
        "quote_diagnostics": aud["quote_diagnostics"],
        "aud_stream_connected": aud["stream_state"] == "observing",
        "aud_detection": aud["detection"],
        "aud_transport": aud["trade_transport"],
        "aud_trade_source": aud["selected_source"] if aud["basis"] == "last_trade" else None,
        "venue_recovery": {
            v["source"]: {"failures": v["failures"], "recoveries": v["recoveries"]}
            for v in aud["venues"]
        },
        "aud_backup_fresh": [v["source"] for v in aud["venues"] if v["fresh"]],
        "aud_disagreement": aud["basis"] == "disagreement",
        "aud_conflict_key": aud.get("conflict_key"),
        "aud_conflict_detail": aud.get("conflict_detail"),
        "midpoint_selected": aud["basis"] == "quote_midpoint",
        "aud": bool(aud["fresh"] and len(aud["symbols"]) == 2 and all(
            item["indicative_aud"] is not None for item in aud["symbols"]
        )),
        "candle_gap_flag": candles["history_gap_detected"],
        "repaired_candles": candles["repaired_candles_this_run"],
        "candle_reconnects": candles["reconnects"],
        "micro_reconnects": micro["reconnects"],
        "depth_refreshes": sum(item["refreshes"] for item in depth["symbols"]),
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


def archive_bounds(capture_start: int, sampling_end: int) -> tuple[int, int]:
    """Keep the measured window and allow a just-closed candle to arrive."""
    start = max(capture_start, sampling_end - 3_600_000)
    remaining_ms = 10_000 - sampling_end % 60_000
    if remaining_ms <= 0:
        return start, sampling_end
    time.sleep(remaining_ms / 1000)
    end = time.time_ns() // 1_000_000
    if end < sampling_end or end // 60_000 != sampling_end // 60_000:
        raise ValueError("Archive clock moved backwards or crossed another minute")
    return start, end


def check_symbol(
    engine: Engine, directory: Path, symbol: str, start: int, end: int,
    sampling_end: int | None = None,
) -> dict[str, Any]:
    # Replay every arrival through end. The original hour defines required candles.
    measured = end if sampling_end is None else sampling_end
    if measured > end or measured // 60_000 != end // 60_000:
        raise ValueError("Archive drain changed required minutes")
    counts: Counter[str] = Counter()
    segments = []
    trades: list[int] = []
    candles: list[int] = []
    total = 0
    required = {"binance_spot/" + key for key in ("trade", "candle", "depth", "quote")}
    # Balance segments to avoid tiny final windows with no observations.
    chunks = max(1, (end - start + 299999) // 300000)
    for index in range(chunks):
        left = start + (end - start) * index // chunks
        right = start + (end - start) * (index + 1) // chunks
        raw = capture(engine, symbol, left, right)
        path = directory / f"{symbol}-{index}.atmarket"
        info = save(path, raw)
        stored = path.read_bytes()
        if stored != raw:
            raise ValueError("Persisted archive differs from capture")
        count = 0
        for event in replay(stored):
            count += 1
            if event["kind"] == "trade":
                trades.append(event["data"]["trade_id"])
            if event["kind"] == "candle":
                candles.append(event["data"]["open_ms"])
        if count != info["events"]:
            raise ValueError("Replay count mismatch")
        total += len(stored)
        counts.update(info["counts"])
        segments.append({key: info[key] for key in ("start_ms", "end_ms", "events", "sha256")})
    return {
        "verified": True, "symbol": symbol, "start_ms": start, "end_ms": end,
        "segments": segments, "bytes": total, "counts": dict(counts),
        "events": sum(counts.values()),
        "streams_present": required.issubset(counts) and any(
            key.endswith("/reference") for key in counts
        ),
        **window_quality(start, measured, trades, candles),
    }


def check_archives(
    settings: Settings, directory: Path, start: int, end: int, sampling_end: int | None = None,
) -> dict[str, Any]:
    """Round-trip both symbols after collector shutdown. No network access here."""
    engine = make_engine(settings.database_url)
    reports = {}
    try:
        for symbol in settings.market_data_symbols:
            try:
                reports[symbol] = check_symbol(engine, directory, symbol, start, end, sampling_end)
            except (OSError, ValueError, FeedError, SQLAlchemyError) as exc:
                reports[symbol] = {"verified": False, "error": type(exc).__name__}
    finally:
        engine.dispose()
    return reports


def partial_due(elapsed_ms: int, next_save: int, seconds: int) -> bool:
    # The final report owns the duration boundary, even if the last read runs long.
    return next_save < seconds and elapsed_ms >= next_save * 1000


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=int, default=300)
    parser.add_argument("--warmup-seconds", type=int, default=45)
    parser.add_argument("--journal", action="store_true",
                        help="Save private minute checkpoints and final evidence under logs")
    parser.add_argument("--shadow-journal", action="store_true",
                        help="Record AUD observations separately for read-only comparisons")
    args = parser.parse_args()
    if not 60 <= args.seconds <= 3600 or not 15 <= args.warmup_seconds <= 120:
        parser.error("Use 60-3600 seconds and 15-120 warmup seconds")
    journal = Journal(Path(__file__).resolve().parents[1] / "logs") if args.journal else None
    if journal:
        print(f"Diagnostic journal: logs/{journal.path.name}", file=sys.stderr, flush=True)
        journal.write("start", {"requested_seconds": args.seconds, "system": platform.system()})
    shadow = Journal(Path(__file__).resolve().parents[1] / "logs" / "shadow") if (
        args.shadow_journal
    ) else None
    if shadow:
        print(f"Shadow journal: {shadow.path}", file=sys.stderr, flush=True)
        shadow.write("start", {"seconds": args.seconds})
    with tempfile.TemporaryDirectory(prefix="autotrader-m2-soak-") as tmp:
        db = Path(tmp) / "soak.db"
        os.environ.update({
            "AUTOTRADER_DATABASE_URL": f"sqlite:///{db.as_posix()}",
            "AUTOTRADER_MODE": "paper",
            "AUTOTRADER_MARKET_DATA_ENABLED": "true",
            "AUTOTRADER_MICRO_DATA_ENABLED": "true",
            "AUTOTRADER_DEPTH_DATA_ENABLED": "true",
            "AUTOTRADER_AUD_QUOTE_ENABLED": "true",
            "AUTOTRADER_AUD_VENUES_ENABLED": "true",
            "AUTOTRADER_AUD_STREAM_ENABLED": "true",
            "AUTOTRADER_AUD_BOOK_ENABLED": "true",
            "AUTOTRADER_AUD_REFERENCE_ENABLED": "true",
            "AUTOTRADER_REDUNDANT_REFERENCE_ENABLED": "true",
            "AUTOTRADER_MARKET_DATA_SYMBOLS": '["BTCUSDT","ETHUSDT"]',
            "AUTOTRADER_STARTING_CAPITAL_AUD": "50.00",
        })
        settings = Settings()
        command.upgrade(Config("alembic.ini"), "head")
        capture_start = time.time_ns() // 1_000_000
        access = ReadAccess()
        with TestClient(
            create_app(settings, access=access), base_url="http://127.0.0.1",
            headers={"Authorization": "Bearer " + access.issue()},
        ) as client:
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
            exercises = Exercises(
                args.seconds, settings.market_data_stale_seconds * 1000,
                settings.reference_max_deviation_bps,
            )
            measured = (*components, "kraken_ready", "okx_ready", "aud_trade",
                        "aud_quote", "aud_stream_connected", "book_fresh",
                        "quote_usable", "quote_primary", "quote_backup")
            midpoint_polls = disagreements = 0
            conflict_samples: dict[str, dict[str, Any]] = {}
            conflicts: Counter[str] = Counter()
            windows: list[dict[str, int]] = []
            transports: Counter[str] = Counter()
            sources: Counter[str] = Counter()
            backup_fresh: Counter[str] = Counter()
            healthy = dict.fromkeys(measured, 0)
            streak = dict.fromkeys(measured, 0)
            longest = dict.fromkeys(measured, 0)
            last_poll, max_interval = started, 0.0
            polls = 0
            checkpoint = 300
            next_save = 60
            evidence = AudEvidence()
            quotes = QuoteEvidence()
            peak_db_bytes = 0
            max_collection_seconds = 0.0
            timing = PollTiming()
            for slot in poll_slots(started, args.seconds, timing):
                if access.remaining() < 60:
                    client.headers["Authorization"] = "Bearer " + access.issue()
                poll_start = time.monotonic()
                latest = collect(client, exercises, started, timing)
                sampled_at = time.monotonic()
                timing.measure("collection", sampled_at - poll_start)
                max_collection_seconds = max(max_collection_seconds, sampled_at - poll_start)
                max_interval = max(max_interval, sampled_at - last_poll)
                last_poll = sampled_at
                polls += 1
                elapsed_ms = int((sampled_at - started) * 1000)
                if shadow:
                    before = time.monotonic()
                    shadow.write("poll", {
                        "slot": slot, "trade": latest["aud_trade"], "aud": latest["aud_status"],
                    })
                    timing.measure("shadow_write", time.monotonic() - before)
                quotes.sample(latest["aud_status"], slot)
                evidence.sample(latest.pop("aud_status"), latest["aud_trade"], elapsed_ms)
                bucket = min(int((sampled_at-started)//300), (args.seconds-1)//300)
                while len(windows) <= bucket:
                    windows.append({"polls":0,"trade":0,"midpoint":0,"unavailable":0})
                window = windows[bucket]
                window["polls"] += 1
                window["trade"] += int(latest["aud_trade"])
                window["midpoint"] += int(latest["midpoint_selected"] and latest["aud"])
                window["unavailable"] += int(not latest["aud"])
                backup_fresh.update(latest["aud_backup_fresh"])
                disagreements += int(latest["aud_disagreement"])
                if latest["aud_disagreement"]:
                    key = latest["aud_conflict_key"] or "unknown"
                    conflicts[key] += 1
                    conflict_samples.setdefault(key, {
                        "first_poll": polls, "detail": latest.get("aud_conflict_detail"),
                    })["last_poll"] = polls
                if latest["aud_trade"]:
                    sources[latest["aud_trade_source"]] += 1
                    if latest["aud_trade_source"] == "kraken_spot":
                        transports[latest["aud_transport"]] += 1
                midpoint_polls += int(latest["midpoint_selected"])
                for name in measured:
                    healthy[name] += int(latest[name])
                    streak[name] = 0 if latest[name] else streak[name] + 1
                    longest[name] = max(longest[name], streak[name])
                before = time.monotonic()
                peak_db_bytes = max(peak_db_bytes, temporary_db_bytes(Path(tmp)))
                timing.measure("db_file_scan", time.monotonic() - before)
                if journal and partial_due(elapsed_ms, next_save, args.seconds):
                    before = time.monotonic()
                    journal.write("partial", {
                        "missed_slots": slot + 1 - polls,
                        "elapsed_ms": elapsed_ms, "healthy_polls": healthy,
                        "aud_evidence": evidence.report(), "detection": latest["aud_detection"],
                        "quote_recovery": latest["quote_recovery"],
                        "quote_diagnostics": latest["quote_diagnostics"],
                        "kraken_quote_evidence": quotes.report(),
                        "venue_recovery": latest["venue_recovery"],
                        "book_recovery": latest["book_recovery"],
                        "windows": windows, "trade_sources": dict(sources),
                        "aud_conflict_counts": dict(conflicts),
                        "aud_conflict_samples": conflict_samples,
                    })
                    timing.measure("journal_write", time.monotonic() - before)
                    next_save = (elapsed_ms // 60000 + 1) * 60
                if sampled_at - started >= checkpoint:
                    print(json.dumps({
                        "detection":latest["aud_detection"],"window":windows[checkpoint//300-1],
                        "partial_seconds": checkpoint, "polls": polls,
                        "healthy_polls": healthy, "aud_trade_sources": dict(sources),
                        "aud_backup_fresh": dict(backup_fresh),
                        **exercises.checkpoint(checkpoint),
                    }), file=sys.stderr, flush=True)
                    checkpoint += 300
                timing.measure("post_collection", time.monotonic() - sampled_at)
            elapsed = time.monotonic() - started
            pct = {name: round(count / polls * 100, 2) for name, count in healthy.items()}
            passed = warmed and all(healthy[name] * 100 >= 95 * polls for name in components)
            sampling_ok = polls >= args.seconds * 0.95 / 2
            passed = passed and sampling_ok
            drills = exercises.report()
            result = {
                "stale_seconds": settings.market_data_stale_seconds,
                "deviation_bps": settings.reference_max_deviation_bps,
                "system": platform.system(), "python": platform.python_version(),
                "capture_start_ms": capture_start, "reference_drills": drills,
                "drills_passed": all(d["passed"] for period in drills for d in period.values()),
                "healthy_polls": healthy,
                "passed": passed, "warmup_passed": warmed, "polls": polls,
                "aud_trade_source_polls": dict(sources),
                "aud_evidence": evidence.report(),
                "aud_transport_polls":dict(transports),
                "aud_five_minute_windows":windows,
                "kraken_quote_evidence": quotes.report(),
                "kraken_detection":latest["aud_detection"],
                "aud_backup_fresh_polls": dict(backup_fresh),
                "aud_disagreement_polls": disagreements,
                "aud_conflict_counts": dict(conflicts),
                "aud_conflict_samples": conflict_samples,
                "midpoint_selected_polls": midpoint_polls,
                "quote_gate_passed": healthy["quote_usable"] * 100 > 95 * polls,
                "trade_only_aud_gate_passed": healthy["aud_trade"] * 100 >= 95 * polls,
                "elapsed_seconds": round(elapsed, 2), "healthy_poll_percent": pct,
                "cpu_process_seconds": round(time.process_time() - cpu_started, 2),
                "peak_temporary_sqlite_bytes": peak_db_bytes,
                "sampling_coverage_passed": sampling_ok,
                "scheduled_polls": (args.seconds + 1) // 2,
                "missed_slots": (args.seconds + 1) // 2 - polls,
                "poll_timing": timing.report(),
                "max_collection_seconds": round(max_collection_seconds, 3),
                "max_poll_interval_seconds": round(max_interval, 3),
                "longest_unhealthy_streak_polls": longest,
                "requested_seconds": args.seconds,
                "paper_execution_enabled": False,
                "learning_enabled": False,
                "final_quality_counters": {
                    key: value for key, value in latest.items() if key not in measured
                },
                "live_execution_enabled": False,
                "note": "Public-only temporary data; poll-based health, not continuous proof.",
            }
            sampling_end = time.time_ns() // 1_000_000
            archive_start, end = archive_bounds(capture_start, sampling_end)
            result["archive_sampling_end_ms"] = sampling_end
            result["archive_drain_ms"] = end - sampling_end
        reports = check_archives(settings, Path(tmp), archive_start, end, sampling_end)
        result["archive_replay"] = reports
        result["archive_quality_passed"] = all(
            item["verified"] and item["streams_present"] and not item["missing_open_ms"]
            and "kraken_spot/aud_quote" in item["counts"]
            and "independent_reserve/aud_quote" in item["counts"]
            and item["missing_internal_trade_ids"] == 0 and item["missing_internal_minutes"] == 0
            for item in reports.values()
        )
        result["passed"] = (
            passed and result["archive_quality_passed"] and not latest["candle_gap_flag"]
            and result["trade_only_aud_gate_passed"] and result["quote_gate_passed"]
            and latest["unrepaired_trade_gaps"] == 0
        )
        result["operational_passed"] = (
            result["passed"] and result["drills_passed"] and args.seconds >= 1800
            and all(item["full_minutes_complete"] is True for item in reports.values())
        )
        if journal:
            journal.write("final", result)
        if shadow:
            shadow.write("final", {
                "polls": polls, "trade": healthy["aud_trade"],
                "market_passed": result["operational_passed"],
            })
        print(json.dumps(result, indent=2))
        return 0 if result["passed"] and result["drills_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
