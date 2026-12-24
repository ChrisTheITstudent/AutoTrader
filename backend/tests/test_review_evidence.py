import json
import sys

import pytest

from scripts import review_evidence as audit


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
