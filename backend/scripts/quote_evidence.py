"""Count Kraken poll gaps separately from backup selection and disagreement vetoes."""

import argparse
import json
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from app.market_data.models import FeedError
from scripts.review_evidence import require

Row = dict[str, Any]


class QuoteEvidence:
    """Only observe the already computed status. Never infer health between slots."""

    def __init__(self) -> None:
        self.last = -1
        self.polls = self.fresh = self.backup = self.vetoed = 0
        self.streak = self.longest = self.gaps = 0
        self.instrumented = self.skipped_fresh_misses = 0
        self.misses: Counter[str] = Counter()

    def sample(self, aud: Row, slot: int) -> None:
        fresh = aud["quote_fresh"]
        state = aud["quote_state"]
        source = aud["quote_source"]
        veto = aud["basis"] == "disagreement"
        require(type(slot) is int and slot > self.last)
        require(type(fresh) is bool and type(aud["book"]["fresh"]) is bool)
        require(
            state in {"observing", "awaiting_update", "retry", "starting", "stopped", "disabled"}
        )
        require(not fresh or (state == "observing" and aud["quote"] is not None))
        expected = (
            "kraken_spot" if fresh else "independent_reserve" if aud["book"]["fresh"] else None
        )
        require(source == (None if veto else expected))
        require(aud["quote_usable"] is (source is not None))
        diag = aud.get("quote_diagnostics")
        if diag is not None:
            require(type(diag["skipped_fresh"]) is bool)
            self.instrumented += 1
        if self.last + 1 != slot or fresh:
            self.streak = 0
        self.last = slot
        self.polls += 1
        self.fresh += int(fresh)
        self.vetoed += int(fresh and veto)
        self.backup += int(source == "independent_reserve")
        if not fresh:
            self.gaps += int(self.streak == 0)
            self.streak += 1
            self.longest = max(self.longest, self.streak)
            if state == "observing":
                state = "stale" if aud["quote"] is not None else "no_sample"
            self.misses[state] += 1
            if diag and diag["skipped_fresh"]:
                self.skipped_fresh_misses += 1

    def report(self) -> Row:
        return {
            "polls": self.polls,
            "fresh": self.fresh,
            "fresh_but_vetoed": self.vetoed,
            "backup_selected": self.backup,
            "misses_by_state": dict(self.misses),
            "gap_sequences": self.gaps,
            "longest_gap_polls": self.longest,
            "trailing_gap_polls": self.streak,
            "instrumented_polls": self.instrumented,
            "misses_with_fresh_sampled_out_frame": (
                self.skipped_fresh_misses if self.instrumented == self.polls else None
            ),
        }


def replay(path: Path) -> Row:
    from scripts.liquidity_shadow import compare, records

    evidence = QuoteEvidence()

    def observe() -> Iterator[Row]:
        for row in records(path):
            if row["stage"] == "poll":
                data = row["evidence"]
                evidence.sample(data["aud"], data["slot"])
            yield row

    summary = compare(observe())
    require(summary["complete"] and evidence.polls == summary["polls"])
    return evidence.report() | {"missed_slots": summary["scheduled"] - evidence.polls}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("shadow_journal", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(replay(args.shadow_journal), indent=2))
    except (OSError, KeyError, TypeError, ValueError, ArithmeticError, FeedError):
        parser.error("Missing, incomplete or inconsistent shadow evidence")
