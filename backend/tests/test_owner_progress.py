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
