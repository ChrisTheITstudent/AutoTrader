"""Reproduce slow poll phases and schedule loss with an offline clock."""

import json
from types import SimpleNamespace

import pytest

from scripts import market_data_soak as soak
from scripts.soak_timing import MAX_GAP_RECORDS, PollTiming


class Clock:
    def __init__(self):
        self.now = 0.0
        self.late = 0.0

    def monotonic(self):
        return self.now

    def sleep(self, delay):
        self.now += delay + self.late
        self.late = 0.0


@pytest.fixture
def clock(monkeypatch):
    fake = Clock()
    monkeypatch.setattr(
        soak,
        "time",
        SimpleNamespace(
            monotonic=fake.monotonic,
            sleep=fake.sleep,
            time_ns=lambda: int(fake.now * 1e9),
        ),
    )
    return fake


def test_slow_status_call_preserves_schedule_and_measures_drills(clock):
    timing = PollTiming()
    # Do not enter the app lifespan. In-process status handlers need no live workers.
    client = soak.TestClient(soak.create_app(soak.Settings(database_url="sqlite://")))
    paths = []

    def get(path):
        paths.append(path)
        clock.now += 2.609 if path.endswith("/depth/status") else 0.001
        return client.get(path)

    def sample(*args):
        clock.now += 0.050

    seen = []
    try:
        for slot in soak.poll_slots(0, 6, timing):
            seen.append(slot)
            if slot == 0:
                soak.collect(
                    SimpleNamespace(get=get), SimpleNamespace(sample=sample), timing=timing
                )
    finally:
        client.close()
    assert seen == [0, 2]
    assert paths[0] == "/api/status" and len(paths) == len(set(paths)) == 6
    report = timing.report()
    assert report["skipped_after_work"] == 1 and report["skipped_at_wake"] == 0
    [gap] = report["gaps"]
    assert gap["previous_ms"] == {
        "wake_lag": 0,
        "safety": 1,
        "candles": 1,
        "micro": 1,
        "depth": 2609,
        "aud": 1,
        "reference": 1,
        "drills": 50,
    }
    assert report["max_ms"]["depth"] == 2609
    assert "/api/" not in json.dumps(report)


def test_safety_request_still_aborts_before_other_status_calls(clock):
    requests = []

    def get(path):
        requests.append(path)
        return SimpleNamespace(json=lambda: {"mode": "unsafe"})

    with pytest.raises(RuntimeError, match="safeguard"):
        soak.collect(SimpleNamespace(get=get), timing=PollTiming())
    assert requests == ["/api/status"]


def test_write_overrun_followed_by_late_wake_does_not_backfill(clock):
    timing = PollTiming()
    seen = []
    for slot in soak.poll_slots(0, 10, timing):
        seen.append((slot, clock.now))
        if slot == 0:
            clock.now += 2.25
            timing.measure("journal_write", 2.25)
            clock.late = 2.5
    assert seen == [(0, 0), (3, 6.5), (4, 8)]
    [gap] = timing.report()["gaps"]
    assert gap == {
        "previous_slot": 0,
        "first_missed_slot": 1,
        "resumed_slot": 3,
        "skipped": 2,
        "skipped_after_work": 1,
        "skipped_at_wake": 1,
        "previous_ms": {"wake_lag": 0, "journal_write": 2250},
        "wake_lag_ms": 2500,
    }


@pytest.mark.parametrize(
    "work,late,work_skips,wake_skips", [(20, 0, 3, 0), (0, 20, 0, 3), (2.2, 20, 1, 2)]
)
def test_terminal_gap_is_capped_at_remaining_slots(clock, work, late, work_skips, wake_skips):
    timing = PollTiming()
    for slot in soak.poll_slots(0, 7, timing):
        assert slot == 0
        clock.now += work
        clock.late = late
    report = timing.report()
    assert report["skipped_after_work"] == work_skips
    assert report["skipped_at_wake"] == wake_skips
    [gap] = report["gaps"]
    assert gap["resumed_slot"] is None and gap["skipped"] == 3
    assert gap["wake_lag_ms"] == (20_000 if wake_skips else None)


def test_gap_details_are_bounded_but_totals_reconcile(clock):
    timing = PollTiming()
    seen = []
    for slot in soak.poll_slots(0, 1800, timing):
        seen.append(slot)
        clock.now += 2.2
    report = timing.report()
    assert len(report["gaps"]) == MAX_GAP_RECORDS
    missed = 900 - len(seen)
    assert report["skipped_after_work"] + report["skipped_at_wake"] == missed == 450
    assert sum(row["skipped"] for row in report["gaps"]) + report["omitted_missed_slots"] == missed


def test_late_first_wake_does_not_blame_previous_work(clock):
    timing = PollTiming()
    clock.now = 4.25
    assert list(soak.poll_slots(0, 8, timing)) == [2, 3]
    result = timing.report()
    assert result["skipped_after_work"] == 0 and result["skipped_at_wake"] == 2
    [gap] = result["gaps"]
    assert gap["previous_slot"] is None and gap["previous_ms"] == {}
    assert gap["first_missed_slot"] == 0 and gap["wake_lag_ms"] == 4250


def test_exact_cadence_boundary_counts_real_polls(clock):
    timing = PollTiming()
    seen = []
    for slot in soak.poll_slots(0, 6, timing):
        seen.append(slot)
        clock.now += 2
    result = timing.report()
    assert seen == [0, 1, 2]
    assert result["gaps"] == [] and result["omitted_missed_slots"] == 0
    assert result["skipped_after_work"] == result["skipped_at_wake"] == 0


@pytest.mark.parametrize("start", [0.1, 77.95, 8191.211])
def test_fractional_clock_origin_never_repeats_a_slot(clock, start):
    # For example (4.1 - 0.1) rounds below 4 even at the exact deadline.
    timing = PollTiming()
    clock.now = start
    seen = []
    for slot in soak.poll_slots(start, 1800, timing):
        assert slot == len(seen)
        assert clock.now >= start + 2 * slot
        seen.append(slot)
        clock.now += 0.021
    assert len(seen) == 900
    assert timing.report()["gaps"] == []


def test_fractional_late_wake_assigns_actual_slot(clock):
    clock.now = 0.1
    timing = PollTiming()
    slots = soak.poll_slots(0.1, 8, timing)
    assert next(slots) == 0
    clock.late = 2.0
    assert list(slots) == [2, 3]
    assert timing.report()["skipped_at_wake"] == 1


@pytest.mark.parametrize("duration", [60, 1800, 3600])
def test_final_boundary_never_adds_a_partial_checkpoint(duration):
    if duration > 60:
        assert not soak.partial_due((duration - 60) * 1000 - 1, duration - 60, duration)
        assert soak.partial_due((duration - 60) * 1000, duration - 60, duration)
    assert not soak.partial_due(duration * 1000, duration, duration)
    assert not soak.partial_due(duration * 1000 + 2609, duration, duration)
