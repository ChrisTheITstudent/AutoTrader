"""Synthetic M13 counting rehearsal. No external evidence, clock, orders or promotion.

Only rehearse() constructs the illustrative timeline. Its proposed hour and lot
rules require owner review before any future trial. Actual credit is always zero.
"""

from dataclasses import dataclass, field, replace

# Same invented counts as the M10 slider. No target or trading cadence.
_CLOSES = (
    7, 11, 0, 15, 8, 6, 13, 4, 8, 8,
    4, 9, 16, 8, 0, 12, 5, 8, 10, 8,
    11, 2, 7, 0, 13, 14, 9, 6, 10, 8,
    0, 10, 4, 5, 16, 14, 11, 12, 5, 3,
    16, 0, 0, 12, 4, 13, 10, 9, 8, 8,
    3, 4, 7, 13, 12, 11, 10, 5, 7, 8,
    0, 8, 2, 7, 3,
)
_FULL = ("observed",) * 24


@dataclass(frozen=True, slots=True)
class Rehearsal:
    """Illustrative counts. review_example means only the three count minima were met."""

    learning_days: int = 0
    paper_days: int = 0
    trades: int = 0
    incomplete_days: int = 0
    duplicates: int = 0
    excluded: int = 0
    unresolved: int = 0
    frozen: bool = False
    damaged: bool = False
    review_example: bool = field(init=False)
    source: str = field(init=False, default="synthetic")
    initial_aud: str = field(init=False, default="50.00")
    credited_learning_days: int = field(init=False, default=0)
    credited_paper_days: int = field(init=False, default=0)
    credited_trades: int = field(init=False, default=0)
    qualified: bool = field(init=False, default=False)

    def __post_init__(self) -> None:
        counts = (self.learning_days, self.paper_days, self.trades, self.incomplete_days,
                  self.duplicates, self.excluded, self.unresolved)
        if (any(type(n) is not int or n < 0 for n in counts)
                or type(self.frozen) is not bool or type(self.damaged) is not bool
                or (self.damaged and (self.frozen or any(counts)))
                or (self.frozen and self.learning_days < 30)
                or (not self.frozen and (self.paper_days or self.trades))):
            raise ValueError("invalid rehearsal result")
        ready = (
            self.frozen and not self.damaged and not self.unresolved
            and self.learning_days >= 30 and self.paper_days >= 60 and self.trades >= 500
        )
        object.__setattr__(self, "review_example", ready)


def _positive(*values: int) -> bool:
    return all(type(value) is int and value > 0 for value in values)


@dataclass(frozen=True, slots=True)
class _Run:
    number: int
    account: str
    version: int

    def __post_init__(self) -> None:
        if (not _positive(self.number, self.version) or type(self.account) is not str
                or self.account not in ("learning", "primary", "challenger")):
            raise ValueError("invalid synthetic identity")


_LEARN = _Run(1, "learning", 1)
_PRIMARY = _Run(2, "primary", 1)


@dataclass(frozen=True, slots=True)
class _Freeze:
    candidate: _Run


@dataclass(frozen=True, slots=True)
class _Fill:
    run: _Run
    execution: int
    lot: int
    minute: int  # Absolute virtual execution minute, distinct from the reporting day.
    side: str
    units: int  # Integer subdivisions of a synthetic position.
    asset: str = "BTCUSDT"
    status: str = "confirmed"

    def __post_init__(self) -> None:
        if (
            type(self.run) is not _Run or not _positive(self.execution, self.lot, self.units)
            or type(self.minute) is not int or self.minute < 0
            or any(type(v) is not str for v in (self.side, self.status, self.asset))
            or self.asset not in ("BTCUSDT", "ETHUSDT") or self.side not in ("buy", "sell")
            or self.status not in ("confirmed", "unknown", "refused", "request", "hypothetical")
        ):
            raise ValueError("invalid synthetic fill")


@dataclass(frozen=True, slots=True)
class _Day:
    number: int
    run: _Run
    hours: tuple[str, ...] = _FULL
    records: tuple[_Fill, ...] = ()

    def __post_init__(self) -> None:
        if (
            not _positive(self.number) or type(self.run) is not _Run
            or type(self.hours) is not tuple or len(self.hours) != 24
            or any(type(h) is not str or h not in ("observed", "gap", "stale", "outage")
                   for h in self.hours)
            or type(self.records) is not tuple or any(type(r) is not _Fill for r in self.records)
        ):
            raise ValueError("invalid synthetic day")


def _round_trips(
    seen: dict[int, tuple[_Fill, int]], complete: set[int],
) -> tuple[int, int, int]:
    """One confirmed opening per lot. Require full closure and a covered holding interval."""
    groups: dict[int, list[tuple[_Fill, int]]] = {}
    # This fixture has only one execution per asset per minute. Ambiguous aliases
    # of a fill under fresh execution and lot identifiers cannot add a trade.
    slots: set[tuple[str, int]] = set()
    for record, reported in seen.values():
        if record.status == "confirmed":
            slot = record.asset, record.minute
            if slot in slots:
                raise ValueError("ambiguous execution")
            slots.add(slot)
        if record.status != "refused":
            groups.setdefault(record.lot, []).append((record, reported))
    trades = excluded = unresolved = 0
    for group in groups.values():
        rows = sorted(group, key=lambda pair: pair[0].minute)
        if any(r.status == "unknown" for r, _ in rows):
            unresolved += 1
            continue
        first = rows[0][0]
        if first.side != "buy":
            raise ValueError("unmatched close")
        remaining, last = first.units, first.minute
        for sale, _ in rows[1:]:
            if (sale.side != "sell" or sale.asset != first.asset or sale.minute <= last
                    or sale.units > remaining):
                raise ValueError("inconsistent lot history")
            remaining -= sale.units
            last = sale.minute
        if remaining:
            unresolved += 1
        elif all(d in complete for d in range(first.minute // 1440 + 1,
                                              max(t for _, t in rows) + 1)):
            trades += 1
        else:
            excluded += 1
    return trades, unresolved, excluded


def _replay(events: tuple[_Day | _Freeze, ...]) -> Rehearsal:
    if type(events) is not tuple:
        raise ValueError("invalid event history")
    learning = elapsed = duplicates = ignored = 0
    frozen_at = 0
    current = _LEARN
    accepted: set[int] = set()
    seen: dict[int, tuple[_Fill, int]] = {}
    replayed: set[_Fill] = set()
    for event in events:
        if type(event) is _Freeze:
            candidate = event.candidate
            if (frozen_at or learning < 30 or type(candidate) is not _Run
                    or candidate.number == _LEARN.number or candidate.account != "primary"):
                raise ValueError("invalid candidate freeze")
            current, frozen_at = candidate, elapsed
            continue
        if type(event) is not _Day or event.number != elapsed + 1 or event.run != current:
            raise ValueError("missing day or changed run")
        elapsed += 1
        if not frozen_at:
            if event.records:
                raise ValueError("trades during learning")
            learning += int(event.hours == _FULL)
            continue
        if event.hours == _FULL:
            accepted.add(elapsed)
        for r in event.records:
            if r.run != current or r.status in ("request", "hypothetical"):
                ignored += 1
                continue
            if not frozen_at < r.minute // 1440 + 1 <= elapsed:
                raise ValueError("execution outside paper history")
            if r in replayed:
                duplicates += 1
                continue
            prior = seen.get(r.execution)
            if prior is not None:
                if (prior[0].status != "unknown" or r.status not in ("confirmed", "refused")
                        or replace(r, status="unknown") != prior[0]):
                    raise ValueError("conflicting execution")
            replayed.add(r)
            seen[r.execution] = r, elapsed
            ignored += int(r.status == "refused")
    trades, unresolved, excluded = _round_trips(seen, accepted)
    return Rehearsal(learning, len(accepted), trades, elapsed - learning - len(accepted),
                     duplicates, ignored + excluded, unresolved, bool(frozen_at))


def _example(days: int, scenario: str) -> tuple[_Day | _Freeze, ...]:
    events: list[_Day | _Freeze] = [_Day(i+1, _LEARN) for i in range(min(days, 30))]
    if days < 30:
        return tuple(events)
    events.append(_Freeze(_PRIMARY))
    first = _Fill(_PRIMARY, 2, 1, 30 * 1440 + 1, "sell", 10)
    lot = 0
    for day in range(31, days+1):
        entries: list[_Fill] = []
        for i in range(_CLOSES[day-31]):
            lot += 1
            minute = (day-1) * 1440 + i * 2
            entries.extend((
                _Fill(_PRIMARY, lot * 2 - 1, lot, minute, "buy", 10),
                _Fill(_PRIMARY, lot * 2, lot, minute + 1, "sell", 10),
            ))
        hours = _FULL
        if day == 31 and scenario == "outage":
            hours = ("outage", *_FULL[1:])
        if day == 32:
            entries.append(replace(first, units=9) if scenario == "damaged" else first)
        if day == 33:
            entries.append(replace(first, run=replace(_PRIMARY, account="challenger")))
        if day == 34:
            entries.append(replace(first, run=replace(_PRIMARY, version=2)))
        if day == 35:
            entries.append(replace(first, status="request", execution=1001))
        if day == 95 and scenario == "unknown":
            entries[-1] = replace(entries[-1], status="unknown")
        events.append(_Day(day, _PRIMARY, hours, tuple(entries)))
    return tuple(events)


def rehearse(days: int = 90, scenario: str = "normal") -> Rehearsal:
    """Replay a fixed invented prefix. Even the complete example earns zero credit."""
    if (type(days) is not int or not 0 <= days <= 95 or type(scenario) is not str
            or scenario not in ("normal", "outage", "unknown", "damaged")):
        raise ValueError("unknown rehearsal")
    try:
        return _replay(_example(days, scenario))
    except ValueError:
        return Rehearsal(damaged=True)
