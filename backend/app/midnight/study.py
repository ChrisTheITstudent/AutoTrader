"""Read-only shadow valuation. The original M4 and M6 results remain authoritative."""

import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from decimal import ROUND_CEILING, ROUND_FLOOR, Context, Decimal, localcontext
from typing import Any

from app.backtest.design import BASE, BTC, ETH, FX_TICK, STRESS, instruments
from app.market_data.aud_quote import AudQuote
from app.market_data.models import FeedError
from app.midnight.opening import Opening
from app.midnight.tape import (
    CHANNELS,
    FIRST,
    LAST,
    STEP,
    Plan,
    Row,
    Tape,
    digest,
    identity,
    payload,
    sequence,
    times,
    wire,
)
from app.paper.replay import BPS, UNIT, Costs
from app.risk.evidence import fresh_at
from app.risk.limits import next_boundary_ms, observe
from app.risk.pricing import Market, equity


@dataclass(frozen=True, slots=True)
class Day:
    until_ms: int
    opening_aud: str
    closing_aud: str
    net_aud: str
    return_pct: str


@dataclass(frozen=True, slots=True)
class Review:
    status: str
    reason: str
    peak_aud: str
    suspended: bool
    stop_reason: str | None
    closes: tuple[str, ...]
    days: tuple[Day, ...] = ()
    net_aud: str | None = None
    return_pct: str | None = None
    source: str = field(init=False, default="synthetic")
    qualified: bool = field(init=False, default=False)
    credited_trades: int = field(init=False, default=0)
    credited_learning_days: int = field(init=False, default=0)
    credited_paper_days: int = field(init=False, default=0)


class Refused(ValueError):
    pass


def _require(condition: bool, reason: str) -> None:
    if not condition:
        raise Refused(reason)


def _read(raw: bytes) -> Row:
    row = json.loads(raw.decode("ascii"))
    # Also rejects duplicate JSON keys, alternative encodings and non-finite values.
    if type(row) is not dict or wire(row) != raw:
        raise Refused("encoding")
    return row


def _events(row: Row, at: int, end: int, plan: Plan, lot: Opening) -> Row:
    _require(row["kind"] == "events" and row["at"] == at and row["until"] == end,
             "schedule")
    _require(type(row["feeds"]) is list and len(row["feeds"]) == len(CHANNELS),
             "missing_source")
    expected = payload(plan, lot, at)
    values: Row = {}
    for phase, (name, feed) in enumerate(zip(CHANNELS, row["feeds"], strict=True), 1):
        _require(feed["channel"] == name and feed["phase"] == phase, "ordering")
        _require(feed["event_ms"] == at and feed["received_ms"] == at, "source_clock")
        _require(feed["step_ms"] == STEP and feed["first"] == sequence(at)
                 and feed["last"] == sequence(end) - 1
                 and feed["count"] == feed["last"] - feed["first"] + 1
                 and feed["count"] * STEP == end - at, "sequence_gap")
        # The independent source plan defines all changes, including changes
        # to an asset the account does not hold. A self-consistent file alone
        # cannot authorise a different price, veto, fill or conversion.
        value = feed["value"]
        if name == "orders":
            _require(value["known"] is True and value["pending"] is None, "unknown_orders")
        if name.endswith("_provider"):
            _require(value["fresh"] is True and value["disagreement"] is False, "provider")
        if name == "aud":
            _require(value["aligned"] is True and value["usable"] is True, "conversion")
        _require(wire(value) == wire(expected[name]), "changed_" + name)
        values[name] = value
    return values


def market_at(data: Row, at: int) -> Market:
    books = {
        sym: dict(**data[name], event_ms=at, received_ms=at, sampled_ms=at,
                  update_id=sequence(at))
        for sym, name in ((BTC, "btc_depth"), (ETH, "eth_depth"))
    }
    fx = data["aud"]
    return Market(books, AudQuote(at, at, fx["bid"], fx["ask"], fx["size"], fx["size"]),
                  "kraken_spot", FX_TICK)


def _mark(lot: Opening, plan: Plan, market: Market, when: int) -> Decimal:
    _require(fresh_at(market, when), "expired_market")
    costs = STRESS if plan.stress else BASE
    value = equity(lot.portfolio, market, instruments(), costs, {}, {})
    # Independent arithmetic for this fixed single-level, one-lot example.
    # No post-opening fills or FX consumption. Never apply to general books.
    bid, available = market.books[plan.asset]["bids"][0]
    qty = lot.portfolio.positions[plan.asset].quantity
    _require(0 < qty <= Decimal(available), "depth")
    independent = _proceeds(qty * Decimal(bid), market.fx, costs)
    _require(value == lot.portfolio.cash_aud + independent, "valuation")
    return value


def _proceeds(gross: Decimal, fx: AudQuote, costs: Costs) -> Decimal:
    fee = (gross * costs.taker_bps / BPS).quantize(UNIT, rounding=ROUND_CEILING)
    proceeds = (gross - fee) * Decimal(fx.bid)
    cost = (proceeds * costs.fx_bps / BPS).quantize(UNIT, rounding=ROUND_CEILING)
    return (proceeds - cost).quantize(UNIT, rounding=ROUND_FLOOR)


def _pct(net: Decimal, opening: Decimal) -> str:
    return format(net * 100 / opening, ".12f")


class _Shadow:
    def __init__(self, plan: Plan, lot: Opening) -> None:
        self.plan = plan
        self.lot = lot
        self.limits = lot.limits
        self.days: list[Day] = []
        self.market: Market | None = None
        self.boundary: Decimal | None = None

    def result(self, reason: str = "") -> Review:
        state = self.limits
        context = (str(state.peak), state.suspended, state.stop_reason,
                   tuple(day.closing_aud for day in self.days))
        if reason:
            return Review("withheld", reason, *context)
        _require(len(self.days) == 2, "incomplete")
        initial = Decimal("50.00")
        net = Decimal(self.days[-1].closing_aud) - initial
        _require(net == sum(Decimal(day.net_aud) for day in self.days), "return_chain")
        return Review("verified", "illustration_only", *context, tuple(self.days),
                      format(net, "f"), _pct(net, initial))

    def span(self, data: Row, at: int, end: int) -> None:
        # Every 500 ms emission within a run repeats the same six payloads.
        # Prove the sequence range first. Price, portfolio and risk inputs
        # cannot vary inside that run. Verify the first and final valuations.
        _require(next_boundary_ms(at) >= end, "skipped_midnight")
        for t in dict.fromkeys((at, end - STEP)):
            self.market = market_at(data, t)
            mark = _mark(self.lot, self.plan, self.market, t)
            if t == self.lot.at_ms:
                _require(mark == self.limits.equity, "opening_mismatch")
            self.limits = observe(self.limits, t, mark, boundary_equity=self.boundary,
                                  emergency=data["orders"]["emergency"])
            self.boundary = None
            _require(not self.limits.stopped, "terminal_stop")
            # A study never releases a suspension or resets a stopped account.
            _require(not self.limits.suspended, "daily_suspension")
            _require(not self.limits.blocked, "unverified_mark")

    def close(self, midnight: int) -> None:
        # The transition reader matched the complete canonical phase-zero record.
        if (self.market is None or self.limits.at_ms != midnight - STEP
                or self.boundary is not None):
            raise Refused("boundary_order")
        # No read of the next publication. This is the prior account immediately
        # before any new-day effect, with every channel closed through that cut.
        opening = self.limits.opening
        close = _mark(self.lot, self.plan, self.market, midnight)
        _require(close == self.limits.equity, "unmatched_boundary")
        net = close - opening
        self.days.append(Day(midnight, str(opening), str(close), format(net, "f"),
                             _pct(net, opening)))
        self.boundary = close


@dataclass(frozen=True, slots=True)
class Transition:
    at: int
    end: int
    values: Row | None  # None only for a verified phase-zero close.
    source_sha256: str


def transitions(plan: Plan, lot: Opening, records: Tape) -> Iterator[Transition]:
    """Validate each delivery before either reader can apply its economic effects."""
    header = identity(plan, lot)
    _require(type(records) is tuple and len(records) >= 1, "size")
    _require(type(records[0]) is bytes and records[0] == header, "wrong_run")
    run = chain = digest(header)
    previous = header
    schedule = times()
    cursor = 0
    barrier = False
    # Validate in receipt order. Garbage after a verified stop must not
    # suppress the stop, its preceding peak or an already verified close.
    for raw in records[1:32]:
        _require(type(raw) is bytes and 0 < len(raw) <= 16384, "size")
        if raw == previous:
            continue  # Same delivery, same offset. It adds no coverage or return.
        row = _read(raw)
        _require(row["run"] == run and row["previous"] == chain, "lineage")
        at = schedule[cursor]
        if barrier:
            _require(raw == wire(dict(kind="closed_before", run=run, previous=chain,
                                      at=at, received_ms=at, phase=0,
                                      through={k: sequence(at)-1 for k in CHANNELS})),
                     "unverified_barrier")
            yield Transition(at, at, None, digest(raw))
            barrier = False
        else:
            _require(at < LAST, "extra_record")
            end = schedule[cursor + 1]
            values = _events(row, at, end, plan, lot)
            _require(set(row) == {"kind", "run", "previous", "at", "until", "feeds"}
                     and type(row["at"]) is int and type(row["until"]) is int
                     and all(_exact_schema(feed) for feed in row["feeds"]), "schema")
            yield Transition(at, end, values, digest(raw))
            cursor += 1
            barrier = end in (FIRST, LAST)
        chain = digest(raw)
        previous = raw
    _require(len(records) <= 32, "size")
    _require(schedule[cursor] == LAST and not barrier, "incomplete")


def _consume(shadow: _Shadow, records: Tape) -> Review:
    for step in transitions(shadow.plan, shadow.lot, records):
        if step.values is None:
            shadow.close(step.at)
        else:
            shadow.span(step.values, step.at, step.end)
    return shadow.result()


def _exact_schema(feed: dict[str, Any]) -> bool:
    numbers = {"phase", "first", "last", "count", "event_ms", "received_ms", "step_ms"}
    return (set(feed) == numbers | {"channel", "value"}
            and all(type(feed[k]) is int for k in numbers))


def review(plan: Plan, records: Tape) -> Review:
    """Test the fixed study only. Refused runs release no performance totals."""
    with localcontext(Context(prec=160)):
        shadow = _Shadow(plan, plan.lot())
        try:
            return _consume(shadow, records)
        except Refused as exc:
            return shadow.result(str(exc))
        except (ValueError, ArithmeticError, KeyError, TypeError, IndexError, RecursionError,
                FeedError):
            return shadow.result("invalid_evidence")
