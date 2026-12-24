"""Validate the sampling evidence independently of the scheduler and pass flags."""

from math import inf
from typing import Any

from scripts.soak_timing import MAX_GAP_RECORDS

Row = dict[str, Any]
READS = {"safety", "candles", "micro", "depth", "aud", "reference", "drills"}
WRITES = {"db_file_scan", "shadow_write", "journal_write"}
REQUIRED = READS | {"wake_lag", "collection", "db_file_scan", "post_collection"}


def _check(ok: bool) -> None:
    if not ok:
        raise ValueError("Inconsistent market sampling evidence")


def _count(value: Any) -> int:
    if type(value) is not int or value < 0:
        raise ValueError("Invalid sampling count")
    return value


def _duration(value: Any) -> float:
    if type(value) not in (int, float) or not 0 <= value < inf:
        raise ValueError("Invalid sampling duration")
    return float(value)


def _phases(values: Row, maxima: Row) -> None:
    _check(isinstance(values, dict) and REQUIRED <= values.keys() <= maxima.keys())
    for key, duration in values.items():
        _check(_duration(duration) <= _duration(maxima[key]))
        if key in READS:
            _check(duration <= values["collection"])
        if key in WRITES:
            _check(duration <= values["post_collection"])


def _skips(row: Row) -> tuple[int, int]:
    return _count(row["skipped_after_work"]), _count(row["skipped_at_wake"])


def _verify_gaps(timing: Row, seconds: int, missed: int) -> None:
    scheduled = (seconds + 1) // 2
    gaps = timing["gaps"]
    maxima = timing["max_ms"]
    omitted = _count(timing["omitted_missed_slots"])
    work, wake = _skips(timing)
    _check(work + wake == missed)
    _check(isinstance(gaps, list) and len(gaps) <= MAX_GAP_RECORDS)
    _check(not omitted or len(gaps) == MAX_GAP_RECORDS)
    # Separate groups have at least one observed slot between them.
    resumed = -1
    for gap in gaps:
        first, skipped = _count(gap["first_missed_slot"]), _count(gap["skipped"])
        after, late = _skips(gap)
        _check(first > resumed and skipped == after + late > 0)
        work -= after
        wake -= late
        _check(work >= 0 and wake >= 0)
        if first:
            _check(_count(gap["previous_slot"]) == first - 1)
            _phases(gap["previous_ms"], maxima)
        else:
            _check(gap["previous_slot"] is None and gap["previous_ms"] == {} and after == 0)
        resumed = first + skipped
        _check(resumed <= scheduled)
        if resumed == scheduled:
            _check(gap["resumed_slot"] is None)
        else:
            _check(_count(gap["resumed_slot"]) == resumed)
        if resumed == scheduled and not late:
            _check(gap["wake_lag_ms"] is None)
        else:
            lag = _duration(gap["wake_lag_ms"])
            _check(lag <= maxima["wake_lag"])
            # An odd-length run has a final one-second slot. Oversleep can pass the end.
            target_seconds = 2 * (resumed - late)
            _check(lag >= 1000 * (min(2 * resumed, seconds) - target_seconds))
            _check(resumed == scheduled or lag <= 2000 * (late + 1))
    _check(work + wake == omitted)
    _check(not omitted or resumed + omitted < scheduled)


def verify_schedule(report: Row, *, require_timing: bool = False) -> None:
    """Allow older reports without optional instrumentation, never a partial schema."""
    try:
        seconds = _count(report["requested_seconds"])
        polls = _count(report["polls"])
        scheduled = (seconds + 1) // 2
        _check(0 < polls <= scheduled)
        for key in ("max_poll_interval_seconds", "max_collection_seconds"):
            if key in report:
                _duration(report[key])
        historical = not require_timing and "poll_timing" not in report
        if historical and "scheduled_polls" not in report and "missed_slots" not in report:
            return
        _check(_count(report["scheduled_polls"]) == scheduled)
        missed = _count(report["missed_slots"])
        _check(missed + polls == scheduled)
        if historical:
            return
        timing = report["poll_timing"]
        maxima = timing["max_ms"]
        _check(isinstance(maxima, dict) and maxima.keys() <= REQUIRED | WRITES)
        _phases(maxima, maxima)
        _duration(report["max_poll_interval_seconds"])
        # Separate collection maxima are rounded to 1 ms and 0.001 ms respectively.
        collection = _duration(report["max_collection_seconds"]) * 1000
        _check(abs(maxima["collection"] - collection) <= 0.501)
        _verify_gaps(timing, seconds, missed)
    except (KeyError, TypeError, OverflowError) as exc:
        raise ValueError("Malformed market sampling evidence") from exc


def verify_checkpoint(row: Row, report: Row, polls: int, previous: int) -> int:
    """The cumulative skip count and observed poll count identify the sampled slot."""
    _check(("missed_slots" in row) == ("missed_slots" in report))
    if "missed_slots" not in row:
        return 0
    skipped = _count(row["missed_slots"])
    _check(previous <= skipped <= report["missed_slots"])
    slot = polls + skipped - 1
    # Integer conversion can truncate a fractional clock difference by a millisecond.
    _check(slot * 2000 <= row["elapsed_ms"] + 1)
    if "poll_timing" in report:
        timing = report["poll_timing"]
        detailed = 0
        for gap in timing["gaps"]:
            if slot < gap["first_missed_slot"]:
                _check(skipped == detailed)
                return skipped
            _check(slot >= gap["first_missed_slot"] + gap["skipped"])
            detailed += gap["skipped"]
        _check(detailed <= skipped <= detailed + timing["omitted_missed_slots"])
    return skipped
