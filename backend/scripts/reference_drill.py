"""Isolated primary-loss exercises using sampled public observations."""

from collections import Counter
from copy import deepcopy
from typing import Any

from app.market_data.reference_models import (
    BACKUP_SOURCES,
    PAIRS,
    PRIMARY,
    RECOVERY_MS,
    SECONDARY,
    TERTIARY,
    PriceObservation,
    ReferencePolicy,
)

OUTAGE_MS = 10_000
PERIOD_MS = 300_000


class Drill:
    """One policy per symbol and observation period. Never modifies the running service."""

    def __init__(self, symbol: str, stale_ms: int, deviation: int) -> None:
        self.policy = ReferencePolicy(symbol, stale_ms, deviation)
        self.symbol = symbol
        self.loss_ms: int | None = None
        self.restore_ms: int | None = None
        self.recovered_ms: int | None = None
        self.routes: Counter[str] = Counter()
        self.failures: Counter[str] = Counter()
        self.samples = 0
        self.ready: Counter[str] = Counter()
        self.reasons: Counter[str] = Counter()
        self.dual = 0
        self.uncovered = 0
        self.first_unavailable: dict[str, Any] | None = None

    def sample(self, row: dict[str, Any], now: int, elapsed: int) -> None:
        venues = {v["source"]: v for v in row["backup_venues"]}
        if (
            row["symbol"] != self.symbol
            or set(venues) != set(BACKUP_SOURCES)
            or len(row["backup_venues"]) != len(venues)
        ):
            raise RuntimeError("Unexpected reference coverage")
        self.samples += 1
        eligible = {source for source, v in venues.items() if v["eligible"]}
        for source, venue in venues.items():
            if source not in eligible:
                self.reasons[source + "/" + venue["qualification"]] += 1
        self.ready.update(eligible)
        self.dual += int(len(eligible) == 2)
        self.uncovered += int(not eligible)
        if self.recovered_ms is not None:
            return
        backups: dict[str, PriceObservation] = {}
        for source, venue in venues.items():
            if venue["fresh"]:
                backups[source] = PriceObservation(
                    SECONDARY if source == SECONDARY else TERTIARY,
                    self.symbol,
                    venue["venue_symbol"],
                    PAIRS[self.symbol][0],
                    "USDT",
                    "trade" if source == SECONDARY else "aggregate_trade",
                    venue["trade_id"],
                    venue["trade_ms"],
                    venue["received_ms"],
                    venue["price"],
                )
        selected = row["selected"]
        primary = (
            PriceObservation(**selected)
            if selected and selected["source"] == PRIMARY and row["primary_fresh"]
            else None
        )
        hidden = self.loss_ms is not None and elapsed - self.loss_ms < OUTAGE_MS
        # A disagreement clears local agreements. Read the isolated policy before
        # evaluating that sample, without modifying the service or its snapshot.
        before = {}
        if hidden and self.first_unavailable is None:
            before = {
                key: self.policy.qualification(now, backups.get(key)) for key in BACKUP_SOURCES
            }
        decision = self.policy.evaluate(
            now, None if hidden else primary, backups.get(SECONDARY), backups.get(TERTIARY)
        )
        if self.loss_ms is None:
            if decision.state == "primary" and any(
                self.policy.eligible(now, backups.get(source)) for source in eligible
            ):
                self.loss_ms = elapsed
            return
        if hidden:
            if decision.state == "fallback" and decision.selected:
                self.routes[decision.selected.source] += 1
            else:
                self.failures[decision.reason] += 1
                if self.first_unavailable is None:
                    self.first_unavailable = {
                        "since_loss_ms": elapsed - self.loss_ms,
                        "reason": decision.reason,
                        "venues": {
                            key: {
                                "service": "qualified" if v["eligible"] else v["qualification"],
                                "drill_before_decision": before[key],
                                "trade_age_ms": observation_age_ms(now, v.get("trade_ms")),
                                "receipt_age_ms": observation_age_ms(now, v.get("received_ms")),
                            }
                            for key, v in venues.items()
                        },
                    }
            return
        if self.restore_ms is None:
            self.restore_ms = elapsed
        if decision.state == "primary":
            self.recovered_ms = elapsed

    def report(self) -> dict[str, Any]:
        recovery = None
        if self.restore_ms is not None and self.recovered_ms is not None:
            recovery = self.recovered_ms - self.restore_ms
        return {
            "passed": self.routes.total() >= 3
            and not self.failures
            and recovery is not None
            and RECOVERY_MS <= recovery <= 30_000,
            "polls": self.samples,
            "eligible_polls": dict(self.ready),
            "ineligible_reasons": dict(self.reasons),
            "both_eligible_polls": self.dual,
            "no_backup_polls": self.uncovered,
            "fallback_polls": dict(self.routes),
            "unavailable_polls": dict(self.failures),
            "first_unavailable": deepcopy(self.first_unavailable),
            "armed_ms": self.loss_ms,
            "restore_ms": self.restore_ms,
            "recovered_ms": self.recovered_ms,
            "primary_recovery_ms": recovery,
        }


def observation_age_ms(now: int, stamp: object) -> int | None:
    """Preserve missing timestamps and the sign of clock offsets."""
    return now - stamp if type(stamp) is int else None


class Exercises:
    def __init__(self, seconds: int, stale_ms: int, deviation: int) -> None:
        self.periods = [
            {s: Drill(s, stale_ms, deviation) for s in PAIRS}
            for _ in range(max(1, seconds * 1000 // PERIOD_MS))
        ]

    def sample(self, reference: dict[str, Any], now: int, elapsed: int) -> None:
        rows = reference["symbols"]
        if len(rows) != len(PAIRS) or {r["symbol"] for r in rows} != set(PAIRS):
            raise RuntimeError("Unexpected reference symbols")
        period = self.periods[min(elapsed // PERIOD_MS, len(self.periods) - 1)]
        for row in rows:
            period[row["symbol"]].sample(row, now, elapsed)

    def report(self) -> list[dict[str, dict[str, Any]]]:
        return [{s: drill.report() for s, drill in period.items()} for period in self.periods]

    def checkpoint(self, seconds: int) -> dict[str, Any]:
        """Retain the cumulative pass list and identify failures at this boundary."""
        completed = self.report()[:seconds * 1000 // PERIOD_MS]
        return {
            "drills": [row["passed"] for period in completed for row in period.values()],
            "failed_drills_this_period": {
                symbol: row for symbol, row in (completed[-1] if completed else {}).items()
                if not row["passed"]
            },
        }
