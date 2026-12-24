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
    expired_at_read: bool


def matching_pair(c: Comparison, now: int, cutoff: int) -> str:
    """One Kraken connection must have unambiguous, matching bid, ask and sizes."""

    def fresh(quote: AudQuote | None) -> bool:
        return bool(quote and quote.event_ms <= cutoff and quote.fresh(now))

    tick, book = c.ticker, c.book.quote
    if tick is None or book is None or not fresh(tick) or not fresh(book):
        return "missing"
    if c.changed_at_event or c.changed_size:
        return "ambiguous"
    if not same_prices(tick, book) or not same_sizes(tick, book):
        return "different"
    return "matched"


class Window:
    def __init__(self, observations: list[Observation], guard_ms: int) -> None:
        self.pending = deque(observations)
        self.guard_ns = guard_ms * MS
        self.results: list[tuple[Observation, str]] = []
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
            outcome = matching_pair(c, item.at_ms, cutoff // MS)
            self.results.append((item, outcome))

    def report(self) -> Row:
        # A guarded observation may already have been evaluated before the
        # final record reveals a shorter wall-clock span than elapsed time.
        counts: Counter[str] = Counter()
        probe: Counter[str] = Counter()
        states: Counter[str] = Counter()
        phases: Counter[str] = Counter()
        slots: list[int] = []
        vetoes = 0
        for item, outcome in self.results:
            if item.at_ms * MS >= self.end_ns:
                continue
            probe[outcome] += 1
            active = item.sample.state == "fresh"
            if item.expired_at_read:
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
            else:
                counts["active_only" if active else "neither"] += 1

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
        }


def review(shadow: Path, capture: Path) -> Row:
    observations: list[Observation] = []

    def observe(sample: Sample, row: Row) -> None:
        aud = row["evidence"]["aud"]
        at = integer(aud["observed_ms"])
        require(at > 0 and at * MS <= recorded(row))
        require(not observations or observations[-1].at_ms < at)
        require(len(observations) < 1800)
        expired = sample.state == "fresh" and not AudQuote(**aud["quote"]).fresh(at)
        observations.append(Observation(sample, at, aud["basis"] == "disagreement", expired))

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
