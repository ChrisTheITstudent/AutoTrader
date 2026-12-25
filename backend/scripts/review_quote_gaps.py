"""Describe observed Kraken quote gaps in one completed shadow journal, offline only."""

import argparse
import json
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from itertools import groupby
from pathlib import Path
from typing import Any

from app.market_data.aud_quote import MAX_AGE, AudQuote
from app.market_data.aud_venues import IR, PAIR
from app.market_data.models import FeedError, integer
from scripts.liquidity_shadow import PRIMARY, compare, records
from scripts.quote_evidence import QuoteEvidence
from scripts.review_evidence import require

Row = dict[str, Any]
PHASES = {"idle", "connecting", "receiving", "saving", "backoff", "stopped"}
FRAMES = {"ack", "published", "sampled_out", "heartbeat", "duplicate"}
BOOK_ERRORS = {"nonadvancing_aud_book", "ReadTimeout", "invalid_quote_spread", "invalid_quote_age"}
Absence = tuple[str, str, str, str]


@dataclass(frozen=True)
class Sample:
    slot: int
    state: str
    retries: int
    phase: str
    frames: Counter[str] | None
    expiry: str | None
    skipped_fresh: bool | None


def read(slot: int, aud: Row, prev: Sample | None) -> Sample:
    require(aud["source"] == PRIMARY and aud["pair"] == PAIR and aud["book"]["source"] == IR)
    require(integer(aud["max_quote_age_ms"]) == MAX_AGE)
    now = integer(aud["observed_ms"])
    retries = integer(aud["quote_recovery"]["retries"])
    require(prev is None or retries >= prev.retries)
    state = "fresh" if aud["quote_fresh"] else aud["quote_state"]
    phase, frames, skipped = "unknown", None, None
    if "quote_diagnostics" in aud:
        diag = aud["quote_diagnostics"]
        phase, skipped = diag["phase"], diag["skipped_fresh"]
        require(phase in PHASES and (not skipped or phase == "receiving"))
        require(isinstance(diag["frames"], dict) and set(diag["frames"]) <= FRAMES)
        frames = Counter({k: integer(v) for k, v in diag["frames"].items()})
        # Connection failures can precede the subscription handshake.
        require(frames["ack"] <= retries + 1 and (not skipped or frames["sampled_out"] > 0))
        if state == "fresh":
            require(frames["published"] > 0 and frames["ack"] > 0)
        if prev and prev.frames is not None:
            require(prev.frames <= frames)
    if prev:
        require((prev.frames is None) == (frames is None))

    # observed_ms is recorded after the status response, not at the venue.
    expiry = None
    if aud["quote"] is not None:
        quote = AudQuote(**aud["quote"])
        require(quote.received_ms <= now)
        if state == "observing":
            state = "stale"
            event = now - quote.event_ms > MAX_AGE
            receipt = now - quote.received_ms > MAX_AGE
            require(event or receipt)
            expiry = "both" if event and receipt else "event_only" if event else "receipt_only"
    elif state == "observing":
        state = "no_sample"
    return Sample(slot, state, retries, phase, frames, expiry, skipped)


def absence(sample: Sample, aud: Row) -> Absence:
    """Describe the last saved backup at read time. Never qualify a stored price."""
    book = aud["book"]
    require(not aud["quote_usable"] and not aud["quote_fresh"] and not book["fresh"])
    state = book["state"]
    require(state in {"starting", "disabled", "observing", "retry", "stopped"})
    error = book.get("error")
    require(error is None or isinstance(error, str))
    # Keep unrecognised exceptions and raw provider messages out of the report.
    label = "none_recorded"
    if error is not None:
        label = error if error in BOOK_ERRORS else "other"
    age = "absent"
    if book["quote"] is not None:
        now = integer(aud["observed_ms"])
        saved = AudQuote(**book["quote"])
        require(saved.received_ms <= now)
        within_age = saved.fresh(now)
        require(state != "observing" or not within_age)
        age = "within_age_limits" if within_age else "expired"
    return sample.state, state, label, age


def activity(prev: Sample | None, sample: Sample) -> str:
    """Only credit advances between adjacent samples of the same subscription."""
    frames = sample.frames
    if not prev or prev.frames is None or frames is None or sample.slot != prev.slot + 1:
        return "unknown"
    if prev.retries != sample.retries or prev.frames["ack"] != frames["ack"]:
        return "subscription_changed"
    delta = frames - prev.frames
    if delta["published"] or delta["sampled_out"]:
        return "quote_progress"
    return "heartbeat_without_quote_progress" if delta["heartbeat"] else "no_progress_observed"


def ending(before: Sample | None, after: Sample | None, terminal: bool) -> str:
    if not after:
        return "open_at_end" if terminal else "missing_slot"
    if not before:
        return "unknown_start"
    retried = after.retries > before.retries
    if before.frames is None or after.frames is None:
        return "retry_observed" if retried else "no_retry_observed"
    require(after.frames["published"] > before.frames["published"])
    require((after.frames["ack"] > before.frames["ack"]) == retried)
    if retried:
        return "retry_observed"
    return "same_subscription"


def review(path: Path, *, on_poll: Callable[[Sample, Row], None] | None = None) -> Row:
    evidence = QuoteEvidence()
    samples: list[Sample] = []
    absences: Counter[Absence] = Counter()

    def observe() -> Iterator[Row]:
        for row in records(path):
            if row["stage"] == "poll":
                data = row["evidence"]
                aud, slot = data["aud"], data["slot"]
                evidence.sample(aud, slot)
                samples.append(read(slot, aud, samples[-1] if samples else None))
                if not aud["quote_fresh"] and not aud["book"]["fresh"]:
                    absences[absence(samples[-1], aud)] += 1
                if on_poll is not None:
                    on_poll(samples[-1], row)
            yield row

    summary = compare(observe())
    require(summary["complete"] and len(samples) == summary["polls"])
    scheduled = summary["scheduled"]
    by_slot = {s.slot: s for s in samples}
    phases: dict[str, Counter[str]] = {}
    expiry: Counter[str] = Counter()
    activity_counts: Counter[str] = Counter()
    gaps = []
    # Missing slots and fresh samples both break a run of consecutive misses.
    missed = [s for s in samples if s.state != "fresh"]
    for _, group in groupby(enumerate(missed), key=lambda pair: pair[1].slot - pair[0]):
        sequence = [s for _, s in group]
        first, last = sequence[0].slot, sequence[-1].slot
        for s in sequence:
            phases.setdefault(s.state, Counter())[s.phase] += 1
            if s.expiry:
                expiry[s.expiry] += 1
                activity_counts[activity(by_slot.get(s.slot - 1), s)] += 1
        gaps.append(
            {
                "first_slot": first,
                "last_slot": last,
                "states": [state for state, _ in groupby(s.state for s in sequence)],
                "ending": ending(
                    by_slot.get(first - 1), by_slot.get(last + 1), last == scheduled - 1
                ),
                "sampled_out_fresh_polls": (
                    sum(s.skipped_fresh is True for s in sequence)
                    if sequence[0].frames is not None
                    else None
                ),
            }
        )
    require(len(gaps) == evidence.gaps and absences.total() == evidence.neither)
    return {
        "observation_only": True,
        "market_passed": summary["market_passed"],
        "scheduled": scheduled,
        "missing_slots": scheduled - len(samples),
        "quote_evidence": evidence.report(),
        "neither_fresh_details": [
            {
                "kraken_state": primary,
                "book_state": state,
                "book_error": error,
                "retained_book_at_read": age,
                "polls": polls,
            }
            for (primary, state, error, age), polls in sorted(absences.items())
        ],
        "miss_phases": phases,
        "stale_expiry_at_read": expiry,
        "stale_frame_activity": activity_counts,
        "endings": Counter(g["ending"] for g in gaps),
        "gaps": gaps,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("shadow_journal", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(review(args.shadow_journal), indent=2))
    except (OSError, KeyError, TypeError, ValueError, ArithmeticError, FeedError, RecursionError):
        parser.error("Missing, incomplete or inconsistent shadow evidence")
