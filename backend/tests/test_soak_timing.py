"""Reproduce slow poll phases and schedule loss with an offline clock."""

import json
from bisect import bisect_right
from random import Random
from types import SimpleNamespace

import pytest

from scripts import market_data_soak as soak
from scripts.sampling_evidence import READS, verify_checkpoint, verify_schedule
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
    access = soak.ReadAccess()
    client = soak.TestClient(
        soak.create_app(soak.Settings(database_url="sqlite://"), access=access),
        base_url="http://127.0.0.1", headers={"Authorization": "Bearer " + access.issue()},
    )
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


@pytest.mark.parametrize("seconds", [1800, 3600])
@pytest.mark.parametrize("inject", [False, True])
def test_schedule_and_checkpoints_across_delays(clock, seconds, inject):
    """Model Windows timing ranges and independently account for every deadline."""
    rng = Random(46)
    started = clock.now = rng.uniform(0.1, 800000)
    deadlines = [started + i for i in range(0, seconds, 2)]
    timing = PollTiming()
    seen = []
    checkpoints = []
    next_minute = 60
    after_work = at_wake = 0
    longest = collection = 0.0
    last = finished = started

    def classify(first, stop):
        nonlocal after_work, at_wake
        for i in range(first, stop):
            if deadlines[first] < finished and deadlines[i] <= finished:
                after_work += 1
            else:
                at_wake += 1

    for slot in soak.poll_slots(started, seconds, timing):
        assert slot == bisect_right(deadlines, clock.now) - 1
        assert not seen or slot > seen[-1]
        classify(seen[-1] + 1 if seen else 0, slot)
        seen.append(slot)
        work = rng.uniform(0.005, 1.250)
        clock.late = rng.uniform(0, 0.032)
        if inject and rng.random() < 0.04:
            work = rng.choice([2.609, 3.997, 4.201, 10.1])
        if inject and rng.random() < 0.04:
            clock.late = rng.choice([1.999, 2.0, 2.001, 4.15, 15, 30])
        for key in READS:
            timing.measure(key, work if key == "safety" else 0)
        timing.measure("collection", work)
        clock.now += work
        collection = max(collection, work)
        longest = max(longest, clock.now - last)
        last = clock.now
        elapsed = int((clock.now - started) * 1000)
        if soak.partial_due(elapsed, next_minute, seconds):
            row = dict(elapsed_ms=elapsed, missed_slots=slot + 1 - len(seen))
            checkpoints.append((len(seen), row))
            next_minute = (elapsed // 60000 + 1) * 60
        post = rng.uniform(0, 0.016)
        timing.measure("post_collection", post)
        timing.measure("db_file_scan", post / 2)
        clock.now += post
        finished = clock.now
    classify(seen[-1] + 1, len(deadlines))
    result = timing.report()
    assert after_work == result["skipped_after_work"]
    assert at_wake == result["skipped_at_wake"]
    assert len(seen) + after_work + at_wake == len(deadlines)
    if inject:
        assert min(after_work, at_wake, result["omitted_missed_slots"]) > 0
    else:
        assert len(seen) == len(deadlines)
    report = dict(
        requested_seconds=seconds, scheduled_polls=len(deadlines),
        missed_slots=after_work + at_wake,
        polls=len(seen), poll_timing=result, max_poll_interval_seconds=round(longest, 3),
        max_collection_seconds=round(collection, 3),
    )
    verify_schedule(report, require_timing=True)
    skipped = 0
    assert len(checkpoints) == seconds // 60 - 1
    for polls, record in checkpoints:
        skipped = verify_checkpoint(record, report, polls, skipped)
