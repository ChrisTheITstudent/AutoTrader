"""Reproduce Windows sampling drift without a half-hour test delay."""

from types import SimpleNamespace

import pytest

from scripts import market_data_soak as soak


class Clock:
    def __init__(self):
        self.now = 1200.0
        self.late = 0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        assert seconds > 0
        self.now += seconds + self.late
        self.late = 0


@pytest.fixture
def clock(monkeypatch):
    fake = Clock()
    monkeypatch.setattr(soak, "time", SimpleNamespace(monotonic=fake.monotonic, sleep=fake.sleep))
    return fake


def test_windows_overhead_does_not_accumulate(clock):
    start = clock.now
    overhead = 0.227
    old_polls = 0
    while clock.now - start < 1500:
        clock.now += 2 + overhead
        old_polls += 1
    assert old_polls == 674
    clock.now = start
    seen = []
    for i in soak.poll_slots(start, 1800):
        assert clock.now == start + 2 * i
        seen.append(i)
        clock.now += overhead
    assert seen == list(range(900))
    assert clock.now == start + 1800


@pytest.mark.parametrize("duration", [60, 61, 1800, 3600])
def test_jitter_and_writes_stay_inside_schedule(clock, duration):
    start = clock.now
    seen = []
    for i in soak.poll_slots(start, duration):
        seen.append(i)
        clock.now += 0.36 if i % 30 == 0 else 0.121
        clock.late = 0.015
    assert seen == list(range((duration + 1) // 2))
    assert duration <= clock.now - start < duration + 0.02


def test_overrun_skips_missed_polls(clock):
    start = clock.now
    seen = []
    for i in soak.poll_slots(start, 12):
        seen.append((i, clock.now - start))
        if i == 0:
            clock.now += 4.3
    assert seen == [(0, 0), (3, 6), (4, 8), (5, 10)]


def test_system_pause_never_replays_old_slots(clock):
    seen = []
    for i in soak.poll_slots(clock.now, 12):
        seen.append(i)
        if i == 0:
            clock.late = 4.5
        if i == 3:
            clock.late = 30
    assert seen == [0, 3]


def test_slow_host_still_fails_sampling_requirement(clock):
    count = 0
    for _ in soak.poll_slots(clock.now, 1800):
        count += 1
        clock.now += 2.2
    assert count == 450 and count < 855


def test_replay_owner_average_overhead_against_six_observed_windows(clock):
    # Model aggregate per-iteration overhead. Individual poll timings are unknown.
    overhead = 1801.27 / 808 - 2
    old = [0] * 6
    start = clock.now
    while clock.now - start < 1800:
        clock.now += overhead
        old[int((clock.now - start) // 300)] += 1
        clock.now += 2
    assert old == [135, 135, 134, 135, 134, 135]
    clock.now = start
    new = [0] * 6
    for _ in soak.poll_slots(start, 1800):
        clock.now += overhead
        new[int((clock.now - start) // 300)] += 1
    assert new == [150] * 6
    assert clock.now - start == 1800
