"""No real waits, processes, market data, or private files."""

from concurrent.futures import Future
from types import SimpleNamespace

import pytest

from scripts import owner_progress as monitor


def test_worker_progress_preserves_individual_exit_codes(monkeypatch, capsys):
    jobs = {"paper": Future(), "market": Future()}
    times = iter([0, 300, 600])
    monkeypatch.setattr(monitor, "time", SimpleNamespace(monotonic=lambda: next(times)))
    rounds = []

    def wait(tasks, *, timeout):
        assert set(tasks) == set(jobs.values()) and timeout == 300
        rounds.append(True)
        if len(rounds) == 2:
            jobs["paper"].set_result(0)
        if len(rounds) == 3:
            jobs["market"].set_result(124)
        return SimpleNamespace(not_done={j for j in tasks if not j.done()})

    monkeypatch.setattr(monitor, "wait", wait)
    assert monitor.wait_for_workers(jobs) == {"paper": 0, "market": 124}
    first, second = capsys.readouterr().out.splitlines()
    assert "5 minutes" in first and "practice exercise and price checks" in first
    assert "10 minutes" in second and "price checks" in second and "practice" not in second


def report(missed=3):
    observed = 900 - missed
    return {
        "passed": True,
        "market": {
            "scheduled_polls": 900,
            "polls": observed,
            "missed_slots": missed,
            "healthy_polls": {
                "quote_primary": observed - 56, "quote_backup": 56, "quote_usable": observed,
                "aud_trade": observed - 12,
            },
            "poll_timing": {"skipped_after_work": int(missed > 0),
                            "skipped_at_wake": max(0, missed - 1)},
            "secret": "private-id",
        },
    }


def test_separate_scheduled_collected_and_usable_denominators():
    r = report()
    lines = " ".join(monitor.explain(r))
    assert "897 of 900" in lines and "Missed 3" in lines
    assert "897 of 897" in lines and "841 from Kraken" in lines and "56 from Independent" in lines
    assert "885 of 897" in lines and "skipped 1" in lines and "2 at a late start" in lines
    assert "private-id" not in lines
    del r["market"]["poll_timing"]
    assert "no breakdown" in " ".join(monitor.explain(r))
    full = " ".join(monitor.explain(report(0)))
    assert "Missed 0" in full and "sampled times only" in full


@pytest.mark.parametrize("field", ["polls", "missed_slots", "quote_usable", "skipped_at_wake"])
def test_no_success_language_on_failed_or_incomplete_evidence(field):
    r = report()
    r["passed"] = False
    assert "incomplete or failed" in monitor.explain(r)[0]
    r["passed"] = True
    market = r["market"]
    for section in (market, market["healthy_polls"], market["poll_timing"]):
        if field in section:
            section[field] = 0
    assert "Cannot summarise" in monitor.explain(r)[0]


def test_report_explains_distinct_gaps_without_echoing_failures():
    result = report()
    result.update(
        passed=False,
        failures=["quote_coverage", "ETHUSDT_recovery", "drills_passed", "aud_trade",
                  "trade_only_aud_gate_passed", "private-id", {"path": "private-path"}],
        review_flags=["market_missed_slots", "aud_gap_open_at_end", "private-flag"],
    )
    lines = " ".join(monitor.explain(result))
    assert "did not run" in lines and "expired prices" in lines
    assert "last check" in lines and "completed trade" in lines
    assert lines.count("backup price test") == lines.count("matching trades") == 1
    assert "private" not in lines and "Collected" not in lines and "passed" not in lines
    assert "ETHUSDT" not in lines and "897" not in lines


def test_report_flags_can_appear_on_a_reviewed_aggregate_pass():
    result = report(0)
    flags = ["kraken_aud_quote_absent_5m", "aud_provider_disagreement", "private-id"]
    result.update(review_flags=flags, failures=[])
    lines = " ".join(monitor.explain(result))
    assert "five-minute" in lines and "disagreed" in lines and "Collected 900" in lines
    assert "private-id" not in lines and "incomplete" not in lines
    assert result["review_flags"] == flags and result["passed"] is True


def test_contradictory_or_unreadable_failure_list_never_displays_success():
    for faults in (["paper_accounting", "revision_changed", "mismatched_journal"],
                   "private-id", {"private-id": 1}, None):
        result = report(0)
        result["failures"] = faults
        lines = " ".join(monitor.explain(result))
        assert "incomplete or failed" in lines and "Collected" not in lines
        assert "private-id" not in lines
        if isinstance(faults, list):
            assert "safety" in lines and "practice" in lines and "saved price" in lines


def test_drill_contradiction_explained_without_a_success_message():
    result = report(0)
    result.update(passed=False, failures=["inconsistent_drill_evidence"])
    lines = " ".join(monitor.explain(result))
    assert "contradict" in lines and "passed" not in lines and "Collected" not in lines
