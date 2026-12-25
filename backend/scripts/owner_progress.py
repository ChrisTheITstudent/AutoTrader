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


def _notes(report: dict[str, Any], *, failed: bool) -> list[str]:
    """Explain only known categories. Never print untrusted error codes or values."""
    lines = []
    flags = report.get("review_flags")
    if isinstance(flags, list):
        if "market_missed_slots" in flags and failed:
            lines.append("The report also flags scheduled checks that did not run.")
        if "kraken_aud_quote_absent_5m" in flags:
            lines.append(
                "At least one five-minute interval had no fresh Kraken quote. "
                "A second provider may have supplied quotes."
            )
        if "aud_provider_disagreement" in flags:
            lines.append("Some providers disagreed too much for a reliable dollar conversion.")
        if "aud_gap_open_at_end" in flags:
            lines.append("The last check lacked a usable trade for the dollar conversion.")
        if "aud_trade_at_minimum" in flags:
            lines.append("Trade coverage was exactly at the minimum required for this check.")
    if not failed:
        return lines
    failures = report.get("failures")
    if not isinstance(failures, list):
        return lines
    known = {item for item in failures if isinstance(item, str)}
    if known & {"execution_safeguards", "unexpected_settings", "revision_changed"}:
        lines.append("The safety settings or program version need review before another run.")
    if known & {"sampling", "sampling_evidence", "sampling_coverage_passed", "duration"}:
        lines.append("The number or timing of scheduled price checks could not be verified.")
    if known & {"quote_coverage", "quote_gate_passed"}:
        lines.append(
            "The report could not confirm enough usable Australian dollar quotes. "
            "A check can run on time and still find only expired prices."
        )
    if known & {"aud_trade", "trade_only_aud_gate_passed"}:
        lines.append(
            "The report could not confirm enough recent, matching trades. "
            "An offer to buy or sell cannot replace a completed trade."
        )
    if "inconsistent_drill_evidence" in known:
        lines.append("The backup test records are missing details or contradict each other.")
    if known & {"drills_passed", "BTCUSDT_recovery", "ETHUSDT_recovery", "drill_coverage"}:
        lines.append(
            "The backup price test was incomplete or failed. It hides the primary price "
            "to check the backup and the return to normal."
        )
    if known & {"paper_accounting", "paper_recovery", "paper_timing", "paper_resources"}:
        lines.append("The separate practice exercise needs review. Keep its saved records.")
    if known & {"mismatched_journal", "archive_quality_passed", "unresolved_gaps"}:
        lines.append("The saved price history or check records could not be verified.")
    return lines


def explain(report: dict[str, Any]) -> list[str]:
    """Show selected counts from a reviewed report. No paths, IDs, prices or raw errors."""
    if report.get("passed") is not True or report.get("failures", []) != []:
        return [
            "Checks incomplete or failed. Keep the diagnostic files for review.",
            *_notes(report, failed=True),
        ]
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
        lines.extend(_notes(report, failed=False))
        lines.append("These counts cover sampled times only. The exercise uses simulated money.")
        return lines
    except (KeyError, TypeError, ValueError, AttributeError):
        return ["Cannot summarise these counts. Keep the full report for review."]
