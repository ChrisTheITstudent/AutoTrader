"""Compare saved M4 decisions and paired archives offline. Never issue trading permission."""

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any, NoReturn

from app.market_data import archive
from app.market_data.models import SOURCE, FeedError, integer
from app.market_data.reference_models import BACKUP_SOURCES, PAIRS
from app.paper.history import History
from app.risk.reconcile import (
    MAX_ARCHIVE_BYTES,
    EvidenceMismatch,
    Key,
    Row,
    archive_times,
    reconcile_frame,
    trade_index,
)
from app.risk.recording import MAX_BYTES, Frame, Policy, read_tape


def _window(segments: list[bytes]) -> tuple[int, int]:
    # History already enforces order and contiguity within each symbol. Boundaries
    # between chunks may differ, but both markets must cover the same interval.
    starts: dict[str, int] = {}
    ends: dict[str, int] = {}
    for raw in segments:
        meta = archive.inspect(raw)
        starts.setdefault(meta["symbol"], meta["start_ms"])
        ends[meta["symbol"]] = meta["end_ms"]
    if set(starts) != set(PAIRS) or len(set(starts.values())) != 1 or len(set(ends.values())) != 1:
        raise ValueError("expected paired archive windows")
    return min(starts.values()), max(ends.values())


def _extra_checks(frame: Frame, history: History, trades: dict[Key, Row]) -> set[str]:
    """Check the archived selector and non-executable references for reporting only."""
    issues = set()
    if frame.aud.quote_usable:
        source, quote = history.fx(frame.at_ms)
        if source != frame.aud.quote_source:
            issues.add("quote_venue_mismatch")
        elif frame.aud.quote is None or quote.event_ms != frame.aud.quote["event_ms"]:
            issues.add("quote_mismatch")
    for symbol, item in frame.symbols.items():
        selected = item.selected
        if selected is None or selected["source"] == SOURCE:
            continue
        row = trades.get((str(selected["source"]), symbol, selected["trade_id"]))
        if row is None:
            issues.add("backup_trade_missing")
        elif row != selected:
            if {**row, "received_ms": selected["received_ms"]} == selected:
                issues.add("backup_receipt_mismatch")
            else:
                issues.add("backup_trade_mismatch")
    return issues


def frame_issues(
    frame: Frame, history: History, trades: dict[Key, Row], policy: Policy,
) -> set[str]:
    """The original strict checks for one in-window sample, in their original order."""
    try:
        reconcile_frame(frame, history, trades, policy)
        return _extra_checks(frame, history, trades)
    except EvidenceMismatch as exc:
        return {exc.reason}
    except (ValueError, FeedError):
        return {"invalid_frame"}


def _count_conditions(frame: Frame, counts: Counter[str]) -> None:
    """Count recorded blocks and dependence separately from archive mismatches."""
    if not frame.orders_known:
        counts["unknown_orders"] += 1
    if frame.aud.basis == "disagreement" or frame.aud.conflict is not None:
        counts["aud_disagreement"] += 1
    if not frame.aud.quote_usable:
        counts["no_usable_quote"] += 1
    if not frame.aud.trade_aligned:
        counts["no_aligned_trade"] += 1
    for symbol, item in frame.symbols.items():
        if item.book is None:
            counts[f"{symbol}:missing_depth"] += 1
        disputed = "venue_disagreement" in item.backup_qualification.values()
        if item.state == "disagreement" or item.reason == "cross_venue_deviation_limit" or disputed:
            counts[f"{symbol}:reference_disagreement"] += 1
        if item.selected is None or item.selected.get("source") != SOURCE:
            counts[f"{symbol}:primary_unavailable"] += 1
        if item.state == "fallback":
            counts[f"{symbol}:fallback_selected"] += 1
        for source in BACKUP_SOURCES:
            if item.eligible == [source]:
                counts[f"{symbol}:only_{source}"] += 1


def compare(
    raw: bytes, segments: list[bytes], *, requests: frozenset[int] | None = None,
) -> dict[str, Any]:
    """Aggregate differences without returning market rows, eligibility or a repaired tape."""
    if not segments or sum(map(len, segments)) > MAX_ARCHIVE_BYTES:
        raise ValueError("invalid archive size")
    tape = read_tape(raw)
    history = History(segments)
    start, end = _window(segments)
    timeline = archive_times(history)
    trades = trade_index(segments, backups=True)
    # A request can occur between two market updates. Never round it to a nearby frame.
    planned = {t for t in requests or () if start <= t < end}
    request_conditions: Counter[str] = Counter()
    request_issues: Counter[str] = Counter()
    request_frames = request_unmatched = 0
    seen: set[int] = set()
    previous = -1
    mismatches: Counter[str] = Counter()
    conditions: Counter[str] = Counter()
    unmatched = 0
    condition_frames = 0
    for frame in tape.frames:
        now = integer(frame.at_ms)
        if now <= previous:
            raise ValueError("duplicate or unordered provider sample")
        previous = now
        seen.add(now)
        # These counters describe claims on the tape, including vetoes on
        # frames that fail comparison. Never derive output keys from arbitrary input.
        if set(frame.symbols) == set(PAIRS):
            _count_conditions(frame, conditions)
            condition_frames += 1
            if now in planned:
                _count_conditions(frame, request_conditions)
                request_frames += 1
        if not start <= now < end:
            mismatches["outside_archive_window"] += 1
            unmatched += 1
            continue
        issues = frame_issues(frame, history, trades, tape.policy)
        if issues:
            unmatched += 1
            mismatches.update(issues)
            if now in planned:
                request_unmatched += 1
                request_issues.update(issues)

    missing = len(timeline - seen)
    absent = sorted(s for s in PAIRS if not history.times[s])
    report: Row = {
        "scope": "archive_comparison_only",
        "status": "differences" if missing or unmatched or absent else "consistent",
        "recording_sha256": hashlib.sha256(raw).hexdigest(),
        "archive_sha256": history.digests,
        "frames": len(seen), "unmatched_frames": unmatched,
        "archive_instants": len(timeline), "missing_frames": missing,
        "symbols_without_archived_depth": absent,
        "mismatches": dict(sorted(mismatches.items())),
        "condition_frames": condition_frames,
        "recorded_conditions": dict(sorted(conditions.items())),
    }
    if requests is not None:
        report["request_coverage"] = {
            "total": len(requests),
            "outside_window": len(requests) - len(planned),
            "missing": len(planned - seen),
            "unmatched": request_unmatched,
            "matched": len(planned & seen) - request_unmatched,
            "mismatches": dict(sorted(request_issues.items())),
            "condition_frames": request_frames,
            "recorded_conditions": dict(sorted(request_conditions.items())),
        }
    return report


def _read(path: Path, limit: int) -> bytes:
    if not path.is_file() or not 0 < path.stat().st_size <= limit:
        raise ValueError("invalid input size")
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("input too large")
    return raw


def read_inputs(recording: Path, paths: list[Path]) -> tuple[bytes, list[bytes]]:
    raw = _read(recording, MAX_BYTES)
    remaining = MAX_ARCHIVE_BYTES
    segments = []
    for path in paths:
        segment = _read(path, min(remaining, archive.MAX_BYTES))
        remaining -= len(segment)
        segments.append(segment)
    return raw, segments


class PrivateParser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        self.exit(2, "Invalid comparison arguments. Use --help for input requirements.\n")


def main() -> int:
    parser = PrivateParser(prog="review_risk_recording", description=__doc__)
    parser.add_argument("--source", choices=("synthetic", "historical"), required=True)
    parser.add_argument("recording", type=Path)
    parser.add_argument("segments", nargs="+", type=Path)
    args = parser.parse_args()
    try:
        result = compare(*read_inputs(args.recording, args.segments))
    except (OSError, ValueError, FeedError, RecursionError, OverflowError):
        print("Comparison incomplete. Check the original recording and paired archives privately.")
        return 2
    print(json.dumps({"declared_source": args.source, **result}, indent=2, allow_nan=False))
    return int(result["status"] != "consistent")


if __name__ == "__main__":
    raise SystemExit(main())
