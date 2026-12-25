"""Reproduce the #78 report, then explain differences without editing the evidence."""

import stat
from collections import Counter
from pathlib import Path
from typing import Any

from app.market_data.models import FeedError
from app.paper.history import History, encode
from app.risk.reconcile import EvidenceMismatch, _quote, archive_times, trade_index
from app.risk.recording import Frame, read_tape
from scripts.m4_aud_detail import trade_details
from scripts.m4_coverage import complete_inputs, timing
from scripts.review_evidence import parse, require
from scripts.review_risk_recording import _window, frame_issues
from scripts.risk_evidence import load_pair

CAPTURE = "f4400d4346bed578086df780fc144ac4592f3b6a"
BUDGET_SECONDS = 300
SLOTS = 150
Report = dict[str, Any]


def _plain(path: Path, *, folder: bool = False) -> None:
    info = path.lstat()
    require(not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    if folder:
        require(stat.S_ISDIR(info.st_mode))
    else:
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1)


def _read(path: Path, limit: int) -> bytes:
    _plain(path)
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    require(0 < len(data) <= limit)
    return data


def _verify_summary(summary: Report, counts: dict[str, int], comparison: Report) -> None:
    # Reconstruct the exact #78 aggregate from the reopened inputs, including vetoes.
    require(counts["frames"] == comparison["frames"] <= SLOTS)
    require(counts["missing_frames"] == comparison["missing_frames"])
    missed = SLOTS - counts["frames"]
    status = "differences" if missed else comparison["status"]
    if counts["complete_inputs"] == 0:
        status = "incomplete"
    expected = {
        "scope": "m4_public_observation", "status": status, "local_reopen_verified": True,
        "budget_seconds": BUDGET_SECONDS, "missed_slots": missed, "timing": counts,
        "archive_comparison": comparison["status"],
        **{key: comparison[key] for key in (
            "unmatched_frames", "symbols_without_archived_depth", "mismatches",
            "recorded_conditions",
        )},
    }
    # Python equality alone would accept 1 where the pilot recorded true.
    require(encode(summary) == encode(expected))


def _quote_result(frame: Frame, history: History) -> str:
    # The strict comparator stops at the first exception. Check the original quote
    # independently even if the original trade or its receipt already failed.
    try:
        event = _quote(frame, history)
        if event is None:
            return "unselected"
        source, quote = history.fx(frame.at_ms)
        if source != frame.aud.quote_source:
            return "different_venue"
        return "exact" if event == quote.event_ms else "different_quote"
    except EvidenceMismatch as exc:
        if exc.reason == "quote_mismatch":
            return "different_quote"
        if exc.reason == "aud_selection_conflict":
            return "selection_conflict"
        return "invalid"
    except FeedError:
        return "unavailable"
    except (ValueError, TypeError, KeyError):
        return "invalid"


def _diagnose(raw: bytes, segments: list[bytes], comparison: Report) -> Report:
    tape = read_tape(raw)
    history = History(segments)
    timeline = archive_times(history)
    trades = trade_index(segments, backups=True)
    selected = trade_details(tape.frames, trades)
    quotes = dict.fromkeys((
        "exact", "unselected", "different_venue", "different_quote", "selection_conflict",
        "unavailable", "invalid",
    ), 0)
    failures: Counter[str] = Counter()
    matched = complete = on_clock = complete_on_clock = covered = hidden = 0
    for frame in tape.frames:
        issues = frame_issues(frame, history, trades, tape.policy)
        failures.update(issues)
        covered += int(frame.at_ms in timeline)
        if not issues:
            matched += 1
            available = complete_inputs(frame)
            complete += int(available)
            complete_on_clock += int(available and frame.at_ms in timeline)
            on_clock += int(frame.at_ms in timeline)
        result = _quote_result(frame, history)
        quotes[result] += 1
        if result not in ("exact", "unselected") and issues.intersection({
            "aud_trade_mismatch", "aud_receipt_mismatch",
        }):
            hidden += 1
    require(len(tape.frames) - matched == comparison["unmatched_frames"])
    require(dict(failures) == comparison["mismatches"])
    require(len(timeline) - covered == comparison["missing_frames"])
    require(len(timeline) == comparison["archive_instants"])
    return {
        "archive_comparison": comparison["status"],
        "frames": len(tape.frames), "matched_frames": matched, "complete_and_matched": complete,
        "archive_instants": len(timeline), "sampled_archive_instants": covered,
        "matched_archive_instants": on_clock,
        "complete_matched_archive_instants": complete_on_clock,
        "trades": selected, "quotes": quotes, "quote_failures_hidden_by_trade": hidden,
    }


def review(backend: Path) -> Report:
    """Read the separate capture directory. The caller prints only counts or a fixed error."""
    logs, data = backend / "logs", backend / "data"
    pair = data / "m4-pilot"
    for folder in (backend, logs, data, pair):
        _plain(folder, folder=True)
    for path in pair.iterdir():
        _plain(path)
    pin = _read(logs / "manifest.sha256", 64)
    window = parse(_read(logs / "window.json", 1024))
    summary = parse(_read(logs / "summary.json", 262_144))
    raw, segments, report = load_pair("pilot", pin.decode("ascii"), data_dir=data)
    require(report["declared_source"] == "historical" and report["declared_revision"] == CAPTURE)
    require(_read(logs / "recording.partial", len(raw)) == raw)
    start, end = _window(segments)
    require(0 < end - start <= BUDGET_SECONDS * 1000)
    require(encode(window) == encode({"revision": CAPTURE, "start_ms": start, "end_ms": end}))
    comparison = report["comparison"]
    require("outside_archive_window" not in comparison["mismatches"])
    _verify_summary(summary, timing(raw, segments), comparison)
    result = _diagnose(raw, segments, comparison)
    require(_read(logs / "manifest.sha256", 64) == pin)
    return {
        "scope": "m4_pilot_diagnosis", "status": "reviewed",
        "original_summary_reproduced": True, **result,
    }
