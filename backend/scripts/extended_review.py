"""Offline review of a single developer hour. No host qualification or execution."""

import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from app.market_data.models import FeedError
from app.market_data.reference_models import BACKUP_SOURCES
from scripts import liquidity_faults, review_evidence, review_quote_exposure, review_quote_gaps
from scripts.acceptance import AUD_VENUES, REQUIRED, SYMBOLS, coherent_aud_evidence
from scripts.aud_evidence import AudEvidence
from scripts.owner_m3 import callback_errors
from scripts.review_drills import check_market_drills
from scripts.review_evidence import Row, parse, require
from scripts.review_owner_m3 import check_archives, check_flags, integer
from scripts.sampling_evidence import verify_schedule

SECONDS = 3600
POLLS = 1800


def _references(drills: Row) -> Row:
    """Keep normal eligibility separate from choices made during simulated outages."""
    symbols = {}
    for symbol in sorted(SYMBOLS):
        row = drills["symbols"][symbol]
        both = row["both_eligible_polls"]
        symbols[symbol] = {
            "no_backup_polls": row["no_backup_polls"],
            "both_eligible_polls": both,
            "only_eligible_polls": {
                v: row["eligible_polls"].get(v, 0) - both for v in BACKUP_SOURCES
            },
            "drill_fallback_polls": {v: row["fallback_polls"].get(v, 0) for v in BACKUP_SOURCES},
            "drill_unavailable_polls": sum(row["unavailable_polls"].values()),
            "failed_periods": [
                f["period"] for f in drills["failed_drills"] if f["symbol"] == symbol
            ],
        }
    return {
        "any_symbol_without_backup_polls": drills["any_symbol_without_backup_polls"],
        "symbols": symbols,
    }


def _shadow(path: Path, market: Row, checkpoints: list[Row]) -> tuple[bool, Row]:
    """Recount AUD outcomes at the recorded slots, including every minute boundary."""
    with path.open("rb") as stream:
        header = parse(stream.readline(65537))
    require(integer(header["evidence"]["seconds"]) == SECONDS)
    evidence = AudEvidence()
    totals: Counter[str] = Counter()
    transports: Counter[str] = Counter()
    bins = [Counter[str]() for _ in range(12)]
    usable = [0] * 12
    last = integer(header["recorded_ns"])
    require(checkpoints[0]["recorded_ns"] <= last <= market["capture_start_ms"] * 10**6 + 999999)
    points = {r["evidence"]["aud_evidence"]["polls"]: r for r in checkpoints[1:]}

    def observe(sample: review_quote_gaps.Sample, row: Row) -> None:
        nonlocal last
        data = row["evidence"]
        aud, trade = data["aud"], data["trade"]
        now, stamp = integer(aud["observed_ms"]), integer(row["recorded_ns"])
        require(
            market["capture_start_ms"] <= now <= stamp // 10**6 <= market["archive_sampling_end_ms"]
        )
        require(last < stamp and sample.slot == evidence.outcomes.total())
        last = stamp
        evidence.sample(aud, trade, now)
        if trade and aud["selected_source"] == "kraken_spot":
            transports[aud["trade_transport"]] += 1
        require({item["symbol"] for item in aud["symbols"]} == SYMBOLS and len(aud["symbols"]) == 2)
        aligned = aud["fresh"] and all(s["indicative_aud"] is not None for s in aud["symbols"])
        category = "trade" if trade else "midpoint" if aligned else "unavailable"
        bins[sample.slot // 150].update(("polls", category))
        usable[sample.slot // 150] += int(aud["quote_usable"])
        totals.update(
            aud=int(aligned),
            aud_trade=int(trade),
            aud_quote=int(aud["quote_fresh"]),
            quote_usable=int(aud["quote_usable"]),
            book_fresh=int(aud["book"]["fresh"]),
            quote_primary=int(aud["quote_source"] == "kraken_spot"),
            quote_backup=int(aud["quote_source"] == "independent_reserve"),
            aud_stream_connected=int(aud["stream_state"] == "observing"),
        )
        if point := points.get(evidence.outcomes.total()):
            require(stamp <= point["recorded_ns"])
            health = point["evidence"]["healthy_polls"]
            require(all(health[k] == v for k, v in totals.items()))

    quotes = review_quote_gaps.review(path, on_poll=observe)
    require(not quotes["missing_slots"] and quotes["scheduled"] == POLLS)
    require(quotes["market_passed"] is market["operational_passed"])
    require(quotes["quote_evidence"] == market["kraken_quote_evidence"])
    require(dict(transports) == market["aud_transport_polls"])
    require(transports.keys() <= {"stream", "rest"})
    require(transports["stream"] <= totals["aud_stream_connected"])
    for actual_bin, declared in zip(bins, market["aud_five_minute_windows"], strict=True):
        require(actual_bin == Counter(declared))
    # The collector measures gap duration after the reference read, not the AUD read.
    actual = evidence.report()
    actual["longest_observed_gap_span_ms"] = integer(
        market["aud_evidence"]["longest_observed_gap_span_ms"]
    )
    require(actual == market["aud_evidence"])
    exposure = review_quote_exposure.review(path)
    require(exposure["quote_gate_passed"] is market["quote_gate_passed"])
    require(sum(usable) == exposure["usable"] == totals["quote_usable"])
    evidence_quotes = quotes["quote_evidence"]
    overlap = evidence_quotes["overlap"]
    diagnostics = {
        "usable_both_fresh": exposure["usable_both_fresh"],
        "usable_only_fresh": {
            v: exposure["sources"][v]["sole_fresh"] for v in ("kraken_spot", "independent_reserve")
        },
        "quote_margin_polls": exposure["margin_polls"],
        "fresh_quote_vetoes": evidence_quotes["fresh_but_vetoed"] + overlap["backup_only_vetoed"],
        "neither_fresh": overlap["neither_fresh"],
        "aligned_trade_during_absence": overlap["trade_aligned_during_absence"],
        "longest_joint_gap_polls": overlap["longest_polls"],
        "trailing_joint_gap_polls": overlap["trailing_polls"],
        "trade_gap_open": actual["gap_open"],
        # Minute checkpoints include the first sample of the next window.
        # Use the shadow slots for twelve equally sized, non-overlapping periods.
        "five_minute_windows": [
            {"period": i + 1, "usable_quotes": usable[i], "aligned_trades": b["trade"]}
            for i, b in enumerate(bins)
        ],
    }
    return liquidity_faults.audit(path)["fault_checks_passed"] is True, diagnostics


def _archives(market: Row, failures: list[str]) -> tuple[dict[str, int], dict[str, list[str]]]:
    reports = market["archive_replay"]
    require(set(reports) == SYMBOLS)
    measured = integer(market["archive_sampling_end_ms"])
    require(measured - integer(market["capture_start_ms"]) >= SECONDS * 1000)
    events: dict[str, int] = {}
    missing: dict[str, list[str]] = {}
    quality = True
    for symbol in sorted(SYMBOLS):
        item = reports[symbol]
        if item["verified"] is False:
            require(set(item) == {"verified", "error"} and isinstance(item["error"], str))
            quality = False
            failures.append(symbol + "_archive")
            continue
        require(item["verified"] is True and item["complete_tick_history"] is False)
        require(integer(item["bytes"]) > 0 and item["symbol"] == symbol)
        sources = item["counts"]
        events[symbol] = integer(item["events"])
        require(sum(integer(n) for n in sources.values()) == events[symbol])
        require(all(n > 0 for n in sources.values()))
        segments = item["segments"]
        left = measured - SECONDS * 1000
        require(item["start_ms"] == left)
        for segment in segments:
            require(integer(segment["start_ms"]) == left)
            right = integer(segment["end_ms"])
            require(0 < right - left <= 300000 and integer(segment["events"]) > 0)
            require(re.fullmatch("[0-9a-f]{64}", segment["sha256"]) is not None)
            left = right
        require(left == item["end_ms"] == measured + integer(market["archive_drain_ms"]))
        require(sum(s["events"] for s in segments) == events[symbol])
        streams = all("binance_spot/" + k in sources for k in ("trade", "depth", "quote", "candle"))
        streams = streams and any(
            k in sources for k in ("kraken_spot/reference", "okx_spot/reference")
        )
        require(item["streams_present"] is streams)
        require(isinstance(item["missing_open_ms"], list))
        require(item["full_minutes_complete"] is (not item["missing_open_ms"]))
        good = (
            streams
            and item["full_minutes_complete"]
            and "kraken_spot/aud_quote" in sources
            and "independent_reserve/aud_quote" in sources
            and integer(item["missing_internal_minutes"])
            == integer(item["missing_internal_trade_ids"])
            == 0
        )
        quality = quality and good
        missing[symbol] = sorted(
            v for v in AUD_VENUES - {"kraken_spot"} if v + "/aud_venue" not in sources
        )
        if not good or missing[symbol]:
            failures.append(symbol + "_archive")
    require(market["archive_quality_passed"] is quality)
    if quality:
        check_archives(market)
    return events, missing


def _gates(market: Row, code: int) -> list[str]:
    health = market["healthy_polls"]
    require(integer(market["stale_seconds"]) == 15 and integer(market["deviation_bps"]) == 100)
    require(type(market["warmup_passed"]) is bool and market["sampling_coverage_passed"] is True)
    require(market["quote_gate_passed"] is (health["quote_usable"] * 100 > 95 * POLLS))
    require(market["trade_only_aud_gate_passed"] is (health["aud_trade"] * 100 >= 95 * POLLS))
    require(
        all(
            market["healthy_poll_percent"][k] == round(v / POLLS * 100, 2)
            for k, v in health.items()
        )
    )
    counters = market["final_quality_counters"]
    require(type(counters["candle_gap_flag"]) is bool)
    gaps = integer(counters["unrepaired_trade_gaps"]) or counters["candle_gap_flag"]
    failures = [k for k in REQUIRED if health[k] * 100 < 95 * POLLS]
    if gaps:
        failures.append("unresolved_gaps")
    for gate in ("warmup_passed", "quote_gate_passed", "archive_quality_passed"):
        if not market[gate]:
            failures.append(gate)
    require(market["passed"] is (not failures))
    if not market["drills_passed"]:
        failures.append("drills_passed")
    require(market["operational_passed"] is (not failures))
    require(type(code) is int and code == int(bool(failures)))
    if code:
        failures.append("market_exit")
    if not health["book_fresh"] or not health["aud_stream_connected"]:
        failures.append("aud_backup_or_stream_missing")
    return failures


def _digest(path: Path, limit: int) -> bytes:
    require(path.is_file() and path.stat().st_size <= limit)
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").digest()


def _review(folder: Path, code: int) -> Row:
    (journal,) = folder.glob("soak-*.jsonl")
    (shadow,) = (folder / "shadow").glob("soak-*.jsonl")
    output, errors = folder / "market.out", folder / "market.err"
    limits = {journal: 8000000, shadow: 1802 * 65536, output: 2000000, errors: 32000000}
    before = {p: _digest(p, n) for p, n in limits.items()}
    market = parse(output.read_bytes())
    raw = journal.read_bytes()
    require(raw.endswith(b"\n") and raw.count(b"\n") == 61)
    checkpoints = [parse(line) for line in raw.splitlines()]
    require(
        json.dumps(checkpoints[-1]["evidence"], sort_keys=True)
        == json.dumps(market, sort_keys=True)
    )
    windows = review_evidence.review(checkpoints)["windows"]
    require(market["requested_seconds"] == SECONDS and market["polls"] == POLLS)
    verify_schedule(market, require_timing=True)
    require({"shadow_write", "journal_write"} <= market["poll_timing"]["max_ms"].keys())
    require(integer(market["peak_temporary_sqlite_bytes"]) > 0)
    require(
        type(market["cpu_process_seconds"]) in (int, float) and market["cpu_process_seconds"] > 0
    )
    drills = check_market_drills(market)
    require(drills["periods"] == 12)
    require(coherent_aud_evidence(market))
    health = market["healthy_polls"]
    require(
        sum(integer(n) for n in market["aud_trade_source_polls"].values()) == health["aud_trade"]
    )
    buckets = market["aud_five_minute_windows"]
    require(len(buckets) == 12)
    for b in buckets:
        require(
            integer(b["polls"])
            == 150
            == sum(integer(b[k]) for k in ("trade", "midpoint", "unavailable"))
        )
    require(sum(b["trade"] for b in buckets) == health["aud_trade"])
    require(sum(b["unavailable"] for b in buckets) == POLLS - health["aud"])
    require(
        sum(b["midpoint"] for b in buckets)
        <= integer(market["midpoint_selected_polls"])
        <= POLLS - health["aud_trade"]
    )
    flags = check_flags(market, windows)
    failures = _gates(market, code)
    archives, missing = _archives(market, failures)
    async_errors = callback_errors(errors)
    if async_errors:
        failures.append("async_errors")
    faults_ok, aud = _shadow(shadow, market, checkpoints)
    if not faults_ok:
        failures.append("fault_checks")
    require(all(_digest(p, n) == before[p] for p, n in limits.items()))
    return {
        "passed": not failures,
        "failures": failures,
        "review_flags": flags,
        "exit_code": code,
        "async_error_lines": async_errors,
        "seconds": SECONDS,
        "scheduled": POLLS,
        "polls": POLLS,
        "missed_slots": 0,
        "drills": 24,
        "failed_drills": len(drills["failed_drills"]),
        "kraken_fresh": health["aud_quote"],
        "quote_usable": health["quote_usable"],
        "quote_primary": health["quote_primary"],
        "quote_backup": health["quote_backup"],
        "aud_trade": health["aud_trade"],
        "disagreements": market["aud_disagreement_polls"],
        "archive_events": archives,
        "exposure": {
            "reference": _references(drills),
            "aud": aud,
            "missing_aud_venue_events": missing,
        },
        "fault_checks_passed": faults_ok,
    }


def review(folder: Path, code: int) -> dict[str, Any]:
    """Return only aggregate outcomes. Incomplete or contradictory evidence has no verdict."""
    try:
        return _review(folder, code)
    except (
        OSError,
        ValueError,
        FeedError,
        KeyError,
        TypeError,
        IndexError,
        AttributeError,
        ArithmeticError,
        RecursionError,
    ):
        raise ValueError("Incomplete or inconsistent developer hour") from None
