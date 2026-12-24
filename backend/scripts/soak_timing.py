"""Bounded diagnostics for the two-second soak schedule. No retries or scheduling."""

from typing import Any

MAX_GAP_RECORDS = 8


class PollTiming:
    """Count every skipped slot. Keep only timings, never endpoint data or paths."""

    def __init__(self) -> None:
        self.previous = -1
        self.phases: dict[str, float] = {}
        self.maxima: dict[str, float] = {}
        self.gaps: list[dict[str, Any]] = []
        self.work_skips = self.wake_skips = self.omitted = 0

    def measure(self, phase: str, seconds: float) -> None:
        ms = round(seconds * 1000, 3)
        self.phases[phase] = ms
        self.maxima[phase] = max(ms, self.maxima.get(phase, 0.0))

    def wake(self, target: int, actual: int, late: float, *, terminal: bool = False) -> None:
        """Observe the scheduler's target and actual slot, capped at the run boundary.

        The scheduler has already advanced the target past prior work overruns.
        Any further skip happened before the scheduled wake was observed.
        """
        # Completion beyond the end after the last target is work, not a late wake.
        wake_observed = not terminal or target < actual
        first = self.previous + 1
        if actual > first:
            self.work_skips += target - first
            self.wake_skips += actual - target
            if len(self.gaps) < MAX_GAP_RECORDS:
                self.gaps.append(
                    {
                        "first_missed_slot": first,
                        "skipped": actual - first,
                        "skipped_after_work": target - first,
                        "skipped_at_wake": actual - target,
                        "previous_slot": self.previous if self.previous >= 0 else None,
                        "previous_ms": self.phases,
                        "wake_lag_ms": round(late * 1000, 3) if wake_observed else None,
                        "resumed_slot": None if terminal else actual,
                    }
                )
            else:
                self.omitted += actual - first
        self.previous = actual
        self.phases = {}
        if wake_observed:
            self.measure("wake_lag", late)

    def report(self) -> dict[str, Any]:
        return {
            "max_ms": dict(self.maxima),
            "skipped_after_work": self.work_skips,
            "skipped_at_wake": self.wake_skips,
            "omitted_missed_slots": self.omitted,
            "gaps": list(self.gaps),
        }
