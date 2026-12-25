"""Compare concurrent same-host observations offline. No quote or trading output."""

import argparse
import json
from collections import Counter, deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.market_data.aud_quote import AudQuote
from app.market_data.models import FeedError, integer
from scripts import review_kraken, review_quote_gaps
from scripts.review_evidence import require
from scripts.review_kraken import Comparison, recorded, same_prices, same_sizes
from scripts.review_quote_gaps import Sample

MS = 1_000_000
GUARDS_MS = (0, 250, 1000)
Row = dict[str, Any]


@dataclass(frozen=True, slots=True)
class Observation:
    sample: Sample
    at_ms: int
    vetoed: bool
    active: AudQuote | None


def inspect_pair(c: Comparison, now: int, cutoff: int) -> tuple[str, str]:
    """Return broad status and one mutually exclusive reason at the guarded cutoff."""

    def state(quote: AudQuote | None) -> str:
        if quote is None:
            return "absent"
        if quote.event_ms > cutoff or quote.received_ms >= cutoff:
            return "outside_cutoff"
        return "fresh" if quote.fresh(now) else "expired"

    tick, book = c.ticker, c.book.quote
    ticker_state, book_state = state(tick), state(book)
    if tick is None or book is None or ticker_state != "fresh" or book_state != "fresh":
        return "missing", f"ticker_{ticker_state}_book_{book_state}"
    if c.changed_at_event or c.changed_size:
        if c.changed_at_event and c.changed_size:
            return "ambiguous", "same_ms_price_and_size"
        return "ambiguous", "same_ms_price" if c.changed_at_event else "same_ms_size"
    if not same_prices(tick, book):
        return "different", "price_differs" if same_sizes(tick, book) else "price_and_size_differ"
    if not same_sizes(tick, book):
        return "different", "size_differs"
    return "matched", "matched"


def matching_pair(c: Comparison, now: int, cutoff: int) -> str:
    return inspect_pair(c, now, cutoff)[0]


class Window:
    def __init__(self, observations: list[Observation], guard_ms: int) -> None:
        self.pending = deque(observations)
        self.guard_ns = guard_ms * MS
        self.results: list[tuple[Observation, str, str]] = []
        self.end_ns = 0

    def drain(self, origin: int, end: int, boundary: int, c: Comparison) -> None:
        # Hold the earlier frame set fixed, but always test expiry at the poll itself.
        self.end_ns = end
        while self.pending:
            item = self.pending[0]
            at = item.at_ms * MS
            cutoff = at - self.guard_ns
            if cutoff > boundary or at >= end:
                break
            self.pending.popleft()
            if cutoff <= origin:
                continue
            outcome, reason = inspect_pair(c, item.at_ms, cutoff // MS)
            self.results.append((item, outcome, reason))

    def report(self) -> Row:
        # A guarded observation may already have been evaluated before the
        # final record reveals a shorter wall-clock span than elapsed time.
        counts: Counter[str] = Counter()
        probe: Counter[str] = Counter()
        states: Counter[str] = Counter()
        phases: Counter[str] = Counter()
        slots: list[int] = []
        vetoes = 0
        active_slots: list[int] = []
        reasons: Counter[str] = Counter()
        outside_cutoff = active_vetoes = 0
        for item, outcome, reason in self.results:
            if item.at_ms * MS >= self.end_ns:
                continue
            probe[outcome] += 1
            active = item.active
            if active and active.event_ms > item.at_ms:
                # The feed tolerates clock skew. Never use a future event as evidence.
                counts["active_ahead_at_read"] += 1
            elif active and not active.fresh(item.at_ms):
                # An earlier status read can cross the age boundary in transit.
                # Do not retroactively call it a miss or credit it as fresh.
                counts["active_expired_at_read"] += 1
            elif outcome == "matched" and not active:
                counts["probe_only"] += 1
                states[item.sample.state] += 1
                phases[item.sample.phase] += 1
                slots.append(item.sample.slot)
                vetoes += int(item.vetoed)
            elif outcome == "matched":
                counts["both"] += 1
            elif active:
                counts["active_only"] += 1
                reasons[reason] += 1
                active_slots.append(item.sample.slot)
                active_vetoes += int(item.vetoed)
                # The guard clips the probe alone. Describe this timing asymmetry
                # without implying that receipt equals publication on the active feed.
                cutoff = item.at_ms - self.guard_ns // MS
                outside_cutoff += int(active.received_ms >= cutoff or active.event_ms > cutoff)
            else:
                counts["neither"] += 1

        require(reasons.total() == counts["active_only"])
        require(counts.total() == probe.total() > 0)
        return {
            "guard_ms": self.guard_ns // MS,
            "observed": counts.total(),
            "availability": dict(counts),
            "probe_status": dict(probe),
            "probe_only_states": dict(states),
            "probe_only_phases": dict(phases),
            "probe_only_vetoes": vetoes,
            "probe_only_slots": slots,
            "active_only_slots": active_slots,
            "active_only_reasons": dict(reasons),
            "active_only_outside_cutoff": outside_cutoff,
            "active_only_vetoes": active_vetoes,
        }


def review(shadow: Path, capture: Path) -> Row:
    observations: list[Observation] = []

    def observe(sample: Sample, row: Row) -> None:
        aud = row["evidence"]["aud"]
        at = integer(aud["observed_ms"])
        require(at > 0 and at * MS <= recorded(row))
        require(not observations or observations[-1].at_ms < at)
        require(len(observations) < 1800)
        active = AudQuote(**aud["quote"]) if sample.state == "fresh" else None
        observations.append(Observation(sample, at, aud["basis"] == "disagreement", active))

    primary = review_quote_gaps.review(shadow, on_poll=observe)
    windows = [Window(observations, guard) for guard in GUARDS_MS]

    def drain(origin: int, end: int, boundary: int, c: Comparison) -> None:
        for window in windows:
            window.drain(origin, end, boundary, c)

    probe = review_kraken.review(capture, before_frame=drain)
    return {
        "observation_only": True,
        "venues": 1,
        "market_passed": primary["market_passed"],
        "probe_seconds": probe["seconds"],
        "windows": [window.report() for window in windows],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("shadow", type=Path)
    parser.add_argument("capture", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(review(args.shadow, args.capture), indent=2))
    except (OSError, KeyError, TypeError, ValueError, ArithmeticError, FeedError, RecursionError):
        parser.error("Missing, inconsistent or non-overlapping observations")
