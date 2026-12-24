"""Plain-English Windows console updates. Never read live journals or change a result."""

import time
from concurrent.futures import Future, wait
from contextlib import suppress
from typing import Any


def wait_for_workers(jobs: dict[str, Future[int]]) -> dict[str, int]:
    """Observe only the existing futures. The worker timeouts remain in launch()."""
    started = time.monotonic()
    while wait(jobs.values(), timeout=300).not_done:
        minutes = int((time.monotonic() - started) / 60)
        pending = []
        for key, description in (("paper", "practice exercise"), ("market", "price checks")):
            if not jobs[key].done():
                pending.append(description)
        if pending:
            with suppress(OSError):
                print(
                    f"{minutes} minutes elapsed. Still waiting for {' and '.join(pending)}. "
                    "Keep Windows awake until the final report.",
                    flush=True,
                )
    return {name: job.result() for name, job in jobs.items()}


def _count(value: Any) -> int:
    if type(value) is not int or value < 0:
        raise ValueError("Missing counter")
    return value


def explain(report: dict[str, Any]) -> list[str]:
    """Show selected counts from a reviewed report. No paths, IDs, prices or raw errors."""
    if report.get("passed") is not True:
        return ["Checks incomplete or failed. Keep the diagnostic files for review."]
    try:
        market = report["market"]
        scheduled = _count(market["scheduled_polls"])
        observed = _count(market["polls"])
        missed = _count(market["missed_slots"])
        health = market["healthy_polls"]
        primary = _count(health["quote_primary"])
        backup = _count(health["quote_backup"])
        usable = _count(health["quote_usable"])
        trades = _count(health["aud_trade"])
        if not (
            observed + missed == scheduled and observed > 0
            and primary + backup == usable <= observed and trades <= observed
        ):
            raise ValueError("Counter mismatch")
        lines = [
            f"Collected {observed} of {scheduled} scheduled checks. Missed {missed}.",
            f"Usable Australian dollar price quotes in {usable} of {observed} collected checks "
            f"({primary} from Kraken and {backup} from Independent Reserve).",
            f"A recent, matching trade was available in {trades} of {observed} collected checks.",
        ]
        if missed:
            timing = market.get("poll_timing")
            if timing is None:
                lines.append("This report has no breakdown of the missed checks.")
            else:
                work = _count(timing["skipped_after_work"])
                wake = _count(timing["skipped_at_wake"])
                if work + wake != missed:
                    raise ValueError("Timing mismatch")
                lines.append(
                    f"The schedule skipped {work} after earlier work ran long and {wake} "
                    "at a late start. The cause needs review."
                )
        lines.append("These counts cover sampled times only. The exercise uses simulated money.")
        return lines
    except (KeyError, TypeError, ValueError, AttributeError):
        return ["Cannot summarise these counts. Keep the full report for review."]
