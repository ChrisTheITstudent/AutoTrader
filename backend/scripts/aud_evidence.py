"""Diagnostic poll counts. Never change provider selection or acceptance."""

import json
import os
import time
from collections import Counter
from pathlib import Path
from typing import Any

from app.market_data.aud_venues import MAX_RECEIPT_AGE_MS, MAX_TRADE_AGE_MS


def age_reason(record: dict[str, Any] | None, observed: int) -> str:
    """Measure cached event and receipt ages at the diagnostic client only."""
    if not record:
        return "no_record"
    event_age = observed - record["trade_ms"]
    receipt_age = observed - record["received_ms"]
    if receipt_age < 0 or event_age < -5000:
        return "clock_skew"
    if receipt_age > MAX_RECEIPT_AGE_MS:
        return "both_old" if event_age > MAX_TRADE_AGE_MS else "receipt_old"
    if event_age > MAX_TRADE_AGE_MS:
        return "event_old"
    return "within_age"


class AudEvidence:
    def __init__(self) -> None:
        self.fresh: Counter[str] = Counter()
        self.observing: Counter[str] = Counter()
        self.rescued: Counter[str] = Counter()
        self.outcomes: Counter[str] = Counter()
        self.gap_start: int | None = None
        self.longest = self.gaps = 0
        self.last = -1
        self.gap_ages: dict[str, Counter[str]] = {}

    def sample(self, aud: dict[str, Any], usable_trade: bool, elapsed_ms: int) -> None:
        if elapsed_ms < 0 or elapsed_ms < self.last:
            raise ValueError("Non-monotonic AUD evidence")
        self.last = elapsed_ms
        primary = "kraken_spot"
        observing = {v["source"] for v in aud["venues"] if v["state"] == "observing"}
        fresh = {v["source"] for v in aud["venues"] if v["fresh"]}
        if "observing" in (aud["trade_state"], aud["stream_state"]):
            observing.add(primary)
        if aud["trade_fresh"]:
            fresh.add(primary)
        self.fresh.update(fresh)
        self.observing.update(observing)
        if usable_trade:
            source = aud["selected_source"]
            if source not in fresh or aud["basis"] != "last_trade":
                raise ValueError("Trade provenance inconsistent")
            outcome = "primary" if source == primary else "backup"
            if source != primary:
                self.rescued[source] += 1
            self.gap_start = None
        else:
            if "observed_ms" in aud:
                records = {v["source"]: v.get("trade") for v in aud["venues"]}
                records[primary] = aud.get("rate")
                for venue, record in records.items():
                    reason = age_reason(record, aud["observed_ms"])
                    self.gap_ages.setdefault(venue, Counter())[reason] += 1
            if self.gap_start is None:
                self.gaps += 1
                self.gap_start = elapsed_ms
            self.longest = max(self.longest, elapsed_ms - self.gap_start)
            if aud["basis"] == "disagreement":
                outcome = "disagreement"
            elif aud["basis"] == "last_trade":
                outcome = "symbol_unavailable_or_unaligned"
            elif fresh:
                outcome = "uncorroborated"
            elif len(observing) == len(aud["venues"]) + 1:
                outcome = "all_observing_none_fresh"
            else:
                outcome = "impaired_feed_none_fresh"
        self.outcomes[outcome] += 1

    def report(self) -> dict[str, Any]:
        return {
            "polls": self.outcomes.total(),
            "outcomes": dict(self.outcomes),
            "fresh_polls": dict(self.fresh),
            "observing_polls": dict(self.observing),
            "backup_selected_polls": dict(self.rescued),
            "trade_gap_count": self.gaps,
            "longest_observed_gap_span_ms": self.longest,
            "gap_open": self.gap_start is not None,
            "gap_age_counts": {key: dict(counts) for key, counts in self.gap_ages.items()},
        }


class Journal:
    """One private diagnostic file per run. Never resume interrupted runs."""

    def __init__(self, directory: Path) -> None:
        directory.mkdir(mode=0o700, exist_ok=True)
        self.path = directory / f"soak-{time.time_ns()}.jsonl"
        fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.close(fd)

    def write(self, stage: str, evidence: dict[str, Any]) -> None:
        record = {"stage": stage, "recorded_ns": time.time_ns(), "evidence": evidence}
        with self.path.open("a", encoding="utf-8") as out:
            out.write(json.dumps(record, allow_nan=False) + "\n")
            out.flush()
            os.fsync(out.fileno())
