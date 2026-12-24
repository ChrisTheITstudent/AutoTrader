import json
import sys

import pytest

from scripts import review_evidence as audit
from scripts.sampling_evidence import verify_schedule
from scripts.soak_timing import PollTiming


def journal():
    rows = [
        dict(stage="start", recorded_ns=0, evidence=dict(system="Linux", requested_seconds=1800))
    ]
    for m in range(1, 31):
        row = dict(
            elapsed_ms=60000 * m,
            aud_evidence=dict(polls=30 * m),
            healthy_polls={k: 30 * m for k in audit.FIELDS},
            detection=dict(updates=m),
        )
        row["healthy_polls"].update(quote_primary=29 * m, quote_backup=m, aud_quote=29 * m)
        rows.append(dict(stage="partial", recorded_ns=m, evidence=row))
    rows[-1]["stage"] = "final"
    row.update(
        system="Linux",
        requested_seconds=1800,
        elapsed_seconds=1801,
        polls=900,
        kraken_detection=row.pop("detection"),
        operational_passed=True,
        passed=True,
        trade_only_aud_gate_passed=True,
        quote_gate_passed=True,
        drills_passed=True,
        warmup_passed=True,
        archive_quality_passed=True,
        sampling_coverage_passed=True,
        live_execution_enabled=False,
        paper_execution_enabled=False,
        learning_enabled=False,
    )
    return rows


def test_checkpoint_differences_exclude_warmup():
    windows = audit.review(journal())["windows"]
    assert len(windows) == 6 and windows[0]["updates"] is None
    assert windows[1]["updates"] == 5
    assert sum(w["quote_backup"] for w in windows) == 30
    assert all(w["quote_above_95"] and w["polls"] == 150 for w in windows)


def timed_journal(missed=(0, 127, 899)):
    """A late first wake and work overruns, including a terminal overrun."""
    rows = journal()
    timing = PollTiming()
    for slot in range(900):
        if slot in missed:
            continue
        initial_delay = slot == 1 and 0 in missed
        timing.wake(0 if initial_delay else slot, slot, 2.1 if initial_delay else 0.01)
        for key in ("safety", "candles", "micro", "depth", "aud", "reference", "drills"):
            timing.measure(key, 0.001)
        timing.measure("collection", 2.6 if slot + 1 in missed else 0.015)
        timing.measure("db_file_scan", 0.001)
        timing.measure("post_collection", 0.002)
    timing.wake(900, 900, 0, terminal=True)
    for minute, record in enumerate(rows[1:], 1):
        row = record["evidence"]
        skipped = sum(slot < 30 * minute for slot in missed)
        row["missed_slots"] = skipped
        row["aud_evidence"]["polls"] -= skipped
        for key in row["healthy_polls"]:
            if key != "quote_backup":
                row["healthy_polls"][key] -= skipped
    rows[-1]["evidence"].update(
        scheduled_polls=900, polls=900 - len(missed), max_collection_seconds=2.6,
        max_poll_interval_seconds=4.5, poll_timing=timing.report(),
    )
    return rows


def test_supported_timing_versions_and_bounded_omissions():
    rows = timed_journal()
    assert audit.review(rows)["polls"] == 897
    del rows[-1]["evidence"]["poll_timing"]
    assert audit.review(rows)["polls"] == 897
    rows[3]["evidence"]["missed_slots"] = 0
    with pytest.raises(ValueError):
        audit.review(rows)
    many = timed_journal(tuple(range(1, 25, 2)))
    assert many[-1]["evidence"]["poll_timing"]["omitted_missed_slots"] == 4
    assert audit.review(many)["polls"] == 888


def test_odd_duration_terminal_wake_counts_only_remaining_second():
    report = timed_journal((899,))[-1]["evidence"]
    report["requested_seconds"] = 1799
    timing = report["poll_timing"]
    timing.update(skipped_after_work=0, skipped_at_wake=1)
    timing["max_ms"]["wake_lag"] = 1050
    [gap] = timing["gaps"]
    gap.update(skipped_after_work=0, skipped_at_wake=1, wake_lag_ms=1050)
    gap["previous_ms"]["collection"] = 15
    verify_schedule(report, require_timing=True)
    report["requested_seconds"] = 1800
    with pytest.raises(ValueError):
        verify_schedule(report, require_timing=True)


@pytest.mark.parametrize(
    "edit",
    [
        lambda t: t.update(skipped_after_work=-1),
        lambda t: t.update(skipped_at_wake=True),
        lambda t: t.update(omitted_missed_slots=1),
        lambda t: t["max_ms"].update(collection=2602),
        lambda t: t["max_ms"].update(candles=float("inf")),
        lambda t: t["max_ms"].update(micro=-0.01),
        lambda t: t["max_ms"].pop("safety"),
        lambda t: t["gaps"].reverse(),
        lambda t: t["gaps"].extend(t["gaps"] * 3),
        lambda t: t["gaps"][0].update(previous_slot=0),
        lambda t: t["gaps"][0].update(wake_lag_ms=1999),
        lambda t: t["gaps"][1].update(resumed_slot=130),
        lambda t: t["gaps"][1].update(previous_slot=120),
        lambda t: t["gaps"][1]["previous_ms"].update(coverage=0),
        lambda t: t["gaps"][1]["previous_ms"].update(aud=float("nan")),
        lambda t: t["gaps"][1]["previous_ms"].update(depth=50),
        lambda t: t["gaps"][-1].update(resumed_slot=900),
        lambda t: t["gaps"][-1].update(wake_lag_ms=1),
    ],
)
def test_reject_malformed_timing_despite_green_summary(edit):
    rows = timed_journal()
    edit(rows[-1]["evidence"]["poll_timing"])
    with pytest.raises(ValueError):
        audit.review(rows)


@pytest.mark.parametrize("minute,skips", [(2, False), (4, 2), (5, 1), (29, 4)])
def test_cumulative_misses_match_recorded_slots(minute, skips):
    rows = timed_journal()
    rows[minute]["evidence"]["missed_slots"] = skips
    with pytest.raises(ValueError):
        audit.review(rows)


@pytest.mark.parametrize(
    "problem",
    [
        "partial",
        "duplicate",
        "reversed",
        "reset",
        "saturation",
        "double",
        "live",
        "false_pass",
        "skip",
    ],
)
def test_reject_unreliable_evidence(problem):
    rows = journal()
    if problem == "partial":
        rows.pop()
    if problem == "duplicate":
        rows[3] = rows[2]
    if problem == "reversed":
        rows[3]["recorded_ns"] = 0
    if problem == "reset":
        rows[3]["evidence"]["detection"]["updates"] = 0
    if problem == "saturation":
        rows[3]["evidence"]["detection"]["updates"] = 4096
    if problem == "double":
        rows[3]["evidence"]["healthy_polls"]["quote_backup"] += 1
    if problem == "live":
        rows[-1]["evidence"]["live_execution_enabled"] = True
    if problem == "false_pass":
        rows[-1]["evidence"]["quote_gate_passed"] = False
    if problem == "skip":
        rows[3]["evidence"]["elapsed_ms"] += 60000
    with pytest.raises(ValueError):
        audit.review(rows)


def test_strict_json():
    for text in [b'{"x":1,"x":0}', b'{"x":NaN}', b"[]"]:
        with pytest.raises(ValueError):
            audit.parse(text)


def test_cli_separates_failures_from_incomplete(tmp_path, monkeypatch):
    path = tmp_path / "input.jsonl"
    monkeypatch.setattr(sys, "argv", ["review", str(path)])
    assert audit.main() == 2
    rows = journal()
    rows[-1]["evidence"]["operational_passed"] = False
    path.write_text("\n".join(map(json.dumps, rows)))
    assert audit.main() == 1
    rows[-1]["evidence"]["operational_passed"] = True
    path.write_text("\n".join(map(json.dumps, rows)))
    assert audit.main() == 0


def test_reconcile_quote_diagnostics_with_independent_totals():
    rows = journal()
    for m, record in enumerate(rows[1:], 1):
        row = record["evidence"]
        row["kraken_quote_evidence"] = dict(
            polls=30 * m, instrumented_polls=30 * m, fresh=29 * m, fresh_but_vetoed=0,
            gap_sequences=m, longest_gap_polls=1, trailing_gap_polls=0,
            backup_selected=m, misses_by_state={"stale": m}, misses_with_fresh_sampled_out_frame=0,
        )
        meta = row if m < 30 else row.setdefault("final_quality_counters", {})
        meta["quote_diagnostics"] = {"retry_causes": {"no_progress": 1}}
        meta["quote_recovery"] = {"retries": 1}
    assert audit.review(rows)["polls"] == 900
    meta["quote_recovery"]["retries"] = 2
    with pytest.raises(ValueError):
        audit.review(rows)
    meta["quote_recovery"]["retries"] = 1
    rows[8]["evidence"]["kraken_quote_evidence"]["misses_by_state"]["stale"] += 1
    with pytest.raises(ValueError):
        audit.review(rows)
    del rows[8]["evidence"]["kraken_quote_evidence"]
    with pytest.raises(ValueError):
        audit.review(rows)
