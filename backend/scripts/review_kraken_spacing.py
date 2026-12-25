"""Replay two Kraken ticker sampling policies against actual same-host collector reads.

First retains the probe's existing receipt-spaced quote. Fixed retains the newest
eligible event on a two-second clock. For both, a wide or disputed ticker disqualifies
that timestamp and every earlier one. Gains and losses are fixed versus first.
Raw age freshness is diagnostic only. It still requires a prior receipt and a
non-future event. Suppressed counts exclude expired observations.

Both models use the separate probe, never the active subscription. Fixed writes are
ideal clock events with zero processing latency. They do not model durability,
reconnects or scheduling delays. A match is agreement within one venue, never an
independent confirmation, provider qualification or change to the collector result.
"""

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
from scripts.review_kraken_overlap import MS, matching_pair
from scripts.review_quote_gaps import Sample

PERIOD_MS = 2000
PHASES_MS = (0, 500, 1000, 1500)
Row = dict[str, Any]


@dataclass(frozen=True, slots=True)
class Poll:
    at_ms: int
    slot: int
    usable: bool
    veto: bool


@dataclass(frozen=True, slots=True)
class Score:
    poll: Poll
    first_state: str
    freshness: str
    support: str


def state(q: AudQuote | None, now: int, blocked: int) -> str:
    # The app tolerates some clock skew. Here neither future events nor receipts
    # in the cutoff millisecond count as evidence.
    if q is None:
        return "absent"
    if q.event_ms > now or q.received_ms >= now:
        return "outside_cutoff"
    if not q.fresh(now):
        return "expired"
    if q.event_ms <= blocked:
        return "at_disputed_stamp" if q.event_ms == blocked else "before_disputed_stamp"
    return "fresh"


def coverage(first: bool, fixed: bool) -> str:
    if first:
        return "both" if fixed else "lost"
    return "gained" if fixed else "neither"


def totals(counts: Counter[str]) -> dict[str, int]:
    return {
        "first": counts["both"] + counts["lost"],
        "fixed": counts["both"] + counts["gained"],
        "gained": counts["gained"],
        "lost": counts["lost"],
    }


class Phase:
    def __init__(self, phase_ms: int, polls: list[Poll]) -> None:
        self.phase_ms = phase_ms
        self.pending = deque(polls)
        self.next_ns = 0
        self.end_ns = 0
        self.blocked = -1
        self.fixed: AudQuote | None = None
        self.writes: list[int] = []
        self.samples: list[Score] = []

    def write(self, q: AudQuote | None) -> None:
        # A permit expires even if the newest ticker cannot be written. Repeated
        # aliases of one event neither consume new writes nor refresh receipt.
        if (
            q is not None
            and state(q, self.next_ns // MS, self.blocked) == "fresh"
            and (self.fixed is None or q.event_ms > self.fixed.event_ms)
        ):
            self.fixed = q
            self.writes.append(self.next_ns)
        self.next_ns += PERIOD_MS * MS

    def sample(self, poll: Poll, c: Comparison) -> None:
        now = poll.at_ms
        tick = c.ticker if matching_pair(c, now, now) == "matched" else None

        def supported(q: AudQuote | None) -> bool:
            return bool(q and tick and same_prices(q, tick) and same_sizes(q, tick))

        first_state = state(c.spaced, now, self.blocked)
        first = c.spaced if first_state == "fresh" else None
        fixed = self.fixed if state(self.fixed, now, self.blocked) == "fresh" else None
        freshness = coverage(first is not None, fixed is not None)
        matched = coverage(supported(first), supported(fixed))
        self.samples.append(Score(poll, first_state, freshness, matched))

    def drain(self, origin: int, end: int, boundary: int, c: Comparison) -> None:
        if not self.next_ns:
            self.next_ns = origin + (self.phase_ms or PERIOD_MS) * MS
        self.end_ns = end
        # Invalidate both stored estimates on a wide or disputed ticker, even
        # if the next clean event arrives before any sample and is sampled out.
        if c.ticker is None or c.changed_at_event or c.changed_size:
            self.blocked = max(self.blocked, c.ticker_event)

        # The callback sees only earlier frames on BOTH clocks. Break exact
        # ties as poll, then scheduled write, then incoming frame.
        cutoff = min(boundary, end - 1)
        while True:
            if self.pending and self.pending[0].at_ms * MS <= min(cutoff, self.next_ns):
                poll = self.pending.popleft()
                if poll.at_ms * MS > origin:
                    self.sample(poll, c)
            elif self.next_ns <= cutoff:
                self.write(c.ticker)
            else:
                break

    def first_arrival_diagnostics(self) -> dict[str, int]:
        # The first-arrival filter clears on wide ticker frames. A retained
        # age-fresh quote can therefore only be blocked by a same-ms conflict.
        counts = Counter(s.first_state for s in self.samples if s.poll.at_ms * MS < self.end_ns)
        suppressed = counts["at_disputed_stamp"] + counts["before_disputed_stamp"]
        return {
            "raw_age_fresh": counts["fresh"] + suppressed,
            "age_fresh_suppressed_by_conflict": suppressed,
            "suppressed_at_latest_disputed_stamp": counts["at_disputed_stamp"],
            "suppressed_before_latest_disputed_stamp": counts["before_disputed_stamp"],
            "expired": counts["expired"],
            "absent": counts["absent"],
            "outside_cutoff": counts["outside_cutoff"],
        }

    def report(self) -> Row:
        fresh: Counter[str] = Counter()
        matched: Counter[str] = Counter()
        gains: list[int] = []
        losses: list[int] = []
        vetoed: list[int] = []
        unusable = vetoes = 0
        for score in self.samples:
            poll, support = score.poll, score.support
            # The final wall clock may shorten the nominal probe window.
            if poll.at_ms * MS >= self.end_ns:
                continue
            fresh[score.freshness] += 1
            matched[support] += 1
            unusable += int(not poll.usable)
            vetoes += int(poll.veto)
            if poll.veto:
                if support == "gained":
                    vetoed.append(poll.slot)
            elif not poll.usable:
                if support == "gained":
                    gains.append(poll.slot)
                elif support == "lost":
                    losses.append(poll.slot)
        require(fresh.total() == matched.total() > 0)
        return {
            "phase_ms": self.phase_ms,
            "observed": fresh.total(),
            "fixed_writes": sum(at < self.end_ns for at in self.writes),
            "fresh": totals(fresh),
            "matched_prices_and_sizes": totals(matched),
            "active_unusable": unusable,
            "active_vetoes": vetoes,
            "unusable_matched_gain_slots": gains,
            "unusable_matched_loss_slots": losses,
            "vetoed_matched_gain_slots": vetoed,
        }


def review(shadow: Path, capture: Path) -> Row:
    polls: list[Poll] = []

    def observe(sample: Sample, row: Row) -> None:
        aud = row["evidence"]["aud"]
        at = integer(aud["observed_ms"])
        require(0 < at * MS <= recorded(row) and len(polls) < 1800)
        require(not polls or polls[-1].at_ms < at)
        veto = aud["basis"] == "disagreement" or bool(aud.get("conflict_key"))
        require(not veto or not aud["quote_usable"])
        polls.append(Poll(at, sample.slot, aud["quote_usable"], veto))

    primary = review_quote_gaps.review(shadow, on_poll=observe)
    require(not primary["missing_slots"])
    phases = [Phase(offset, polls) for offset in PHASES_MS]

    def drain(origin: int, end: int, boundary: int, c: Comparison) -> None:
        for phase in phases:
            phase.drain(origin, end, boundary, c)

    probe = review_kraken.review(capture, before_frame=drain)
    # Receipt spacing is independent of the alternative clock phase.
    diagnostics = phases[0].first_arrival_diagnostics()
    require(all(p.first_arrival_diagnostics() == diagnostics for p in phases[1:]))
    return {
        "observation_only": True,
        "venues": 1,
        "market_passed": primary["market_passed"],
        "scheduled": primary["scheduled"],
        "probe_seconds": probe["seconds"],
        "interval_ms": PERIOD_MS,
        "first_arrival_diagnostics": diagnostics,
        "phases": [phase.report() for phase in phases],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("shadow", type=Path)
    parser.add_argument("capture", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(review(args.shadow, args.capture), indent=2))
    except (OSError, KeyError, TypeError, ValueError, ArithmeticError, FeedError, RecursionError):
        parser.error("Need complete, consistent, overlapping observations with no missed slots")
