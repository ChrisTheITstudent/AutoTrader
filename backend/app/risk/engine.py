"""Deterministic risk replay on a dedicated offline ledger, with no order submission path."""

import hashlib
import re
from collections.abc import Iterator
from copy import deepcopy
from dataclasses import asdict, dataclass, replace
from decimal import Context, Decimal, localcontext
from threading import Event
from typing import Any

from sqlalchemy import Engine

from app.market_data.models import FeedError, integer, numeric_text
from app.market_data.reference_models import PAIRS
from app.paper.history import TTL, History, LimitDecision, Portfolio, Position, encode
from app.paper.replay import ZERO, Balance, Costs, Intent, Sample, _settle
from app.paper.venue import Rules, positive
from app.risk import journal
from app.risk.evidence import Observation, fresh_at, snapshot
from app.risk.limits import Limits, next_boundary_ms, observe
from app.risk.pricing import Capacity, Market, assess_buy, equity
from app.risk.publication_log import VERSION as PUBLICATION_VERSION
from app.risk.publications import PublishedEvidence, reconcile_published
from app.risk.reconcile import MAX_ARCHIVE_BYTES, archive_times, reconcile
from app.risk.recording import VERSION

Row = dict[str, Any]
POLICY = "offline-risk-v1"
DEFAULT_COSTS = Costs()


@dataclass(frozen=True)
class Reservation:
    order: LimitDecision
    reference_price: str
    initial_equity: Decimal | None
    debit: Decimal
    resting: bool = False
    invalidated: bool = False


def _mark(
    account: Portfolio, market: Market | None, rules: dict[str, Rules],
    costs: Costs, used: Capacity, sold: dict[str, int],
) -> tuple[Decimal | None, str | None]:
    if not any(pos.quantity for pos in account.positions.values()):
        return account.cash_aud, None
    if market is None:
        return None, "unknown_equity"
    try:
        return equity(account, market, rules, costs, used, sold), None
    except FeedError as exc:
        return None, exc.reason


class _Replay:
    """One private, sequential writer. All mutable data is rebuilt from the pinned tape."""

    def __init__(
        self, history: History, rules: dict[str, Rules], costs: Costs, tick: Decimal, policy: str
    ):
        self.policy = policy
        self.history, self.rules, self.costs, self.tick = history, rules, costs, tick
        self.account = Portfolio({s: Position() for s in sorted(rules)})
        self.limits = Limits()
        self.used: Capacity = {}
        self.sold: dict[str, int] = {}
        self.seen: set[str] = set()
        self.pending: Reservation | None = None
        # The isolated midnight order study requires an explicit terminal reply.
        self.hold_unconfirmed = False
        self.previous: Market | None = None
        self.qualified_until: int | None = None

    def state(self) -> str:
        return encode(dict(
            account=asdict(self.account), limits=asdict(self.limits),
            pending=asdict(self.pending) if self.pending else None, sold=self.sold,
            fx_used=[(*k, v) for k, v in sorted(self.used.items())],
        ))

    def _assess(
        self, order: LimitDecision, market: Market | None, reasons: list[str],
        initial: Decimal | None, log: Row,
    ) -> list[str]:
        problems = reasons.copy()
        if order.side == "buy":
            if self.limits.suspended:
                problems.append("daily_suspension")
            if self.limits.blocked or initial is None:
                problems.append("unknown_risk_state")
        if order.symbol not in self.rules or order.side not in ("buy", "sell"):
            return [*problems, "invalid_instrument_or_side"]
        try:
            qty, cap = positive(order.quantity), positive(order.limit.price)
            self.rules[order.symbol].check(qty, cap)
            if qty % Decimal(self.costs.quantity_step):
                raise FeedError("quantity_step")
            if qty * cap < Decimal(self.costs.minimum_usdt):
                raise FeedError("minimum_notional")
            if order.side == "sell":
                if qty > self.account.positions[order.symbol].quantity:
                    problems.append("short_sale")
            elif market is not None and initial is not None and self.limits.equity is not None:
                result = assess_buy(
                    self.account, market, self.rules, self.costs, self.used, self.sold,
                    order, initial, self.limits.opening, self.limits.peak,
                )
                log["assessment"] = result
                problems.extend(result["reasons"])
        except FeedError as exc:
            problems.append(exc.reason)
        return problems

    def _reserve(
        self, order: LimitDecision, market: Market | None, reasons: list[str], log: Row
    ) -> None:
        if order.order_id in self.seen:
            log.update(status="rejected", reasons=["duplicate_order"])
            return
        self.seen.add(order.order_id)
        if self.pending:
            log.update(status="rejected", reasons=["order_outstanding"])
            return
        initial = self.limits.equity
        problems = self._assess(order, market, reasons, initial, log)
        if problems or market is None:
            log.update(status="rejected", reasons=problems)
            return
        side = "asks" if order.side == "buy" else "bids"
        reference = market.books[order.symbol][side][0][0]
        debit = log.get("assessment", {}).get("debit", ZERO)
        self.pending = Reservation(order, reference, initial, debit)
        log.update(status="reserved", reference_price=reference, reserved_aud=debit)

    def _settlement(self, pending: Reservation, market: Market, now: int, log: Row) -> None:
        order = pending.order
        symbol = order.symbol
        other = ZERO
        if order.side == "buy":
            for name, pos in self.account.positions.items():
                if name != symbol and pos.quantity:
                    ask = Decimal(market.books[name]["asks"][0][0])
                    other += max(pos.basis_aud, pos.quantity * ask * Decimal(market.fx.ask))
        pos = self.account.positions[symbol]
        before = Balance(
            self.account.cash_aud, pos.quantity, pos.basis_aud,
            self.account.fees_aud, self.account.realized_aud,
        )
        intent = Intent(
            order.order_id, order.side, order.quantity, order.decision_ms, pending.reference_price
        )
        book = market.books[symbol]
        capacity = self.used.copy()
        fill = _settle(
            Sample(intent, book, market.fx, market.source), symbol, self.costs,
            before, log, capacity, other_exposure=other, available_ms=now,
            limit=order.limit, rules=self.rules[symbol],
        )
        if order.side == "buy" and before.cash_aud - fill.cash_aud > pending.debit:
            raise FeedError("reservation_exceeded")
        self.account = self.account.post(symbol, fill)
        self.used = capacity
        if order.side == "sell":
            self.sold[symbol] = book["update_id"]
        quantity = log["candidate_quantity"]
        remainder = positive(order.quantity) - quantity
        log.update(status="partial" if remainder else "filled",
                   filled_quantity=quantity, cancelled_quantity=remainder)
        if order.limit.cancel_ms is not None:
            log["cancel_outcome"] = "too_late"
        mark, error = _mark(
            self.account, market, self.rules, self.costs, self.used, self.sold
        )
        self.limits = observe(self.limits, now, mark)
        log.update(post_equity=mark, post_mark_error=error)

    def _advance(
        self, pending: Reservation, market: Market | None, now: int,
        reasons: list[str], log: Row,
    ) -> None:
        order = pending.order
        log.update(order_id=order.order_id, status="pending")
        if "unknown_orders" in reasons or "missing_evidence" in reasons:
            self.pending = replace(pending, invalidated=True)
            log.update(status="unresolved", reasons=reasons)
            return
        if pending.invalidated:
            self.pending = None
            log.update(status="cancelled", reasons=["prior_uncertainty"])
            return
        problems = self._assess(order, market, reasons, pending.initial_equity, log)
        if problems or market is None:
            self.pending = None
            log.update(status="rejected", reasons=problems)
            return
        book = market.books[order.symbol]
        limit = order.limit
        arrival = order.decision_ms + self.costs.latency_ms
        cancel = None if limit.cancel_ms is None else limit.cancel_ms + self.costs.latency_ms
        is_rest = limit.policy == "REST"
        eligible = book["event_ms"] >= arrival
        # IOC/FOK ordering is by exchange event. An unrelated observation after
        # cancellation cannot exclude an earlier fill still in transit.
        log.update(arrival_ms=arrival, cancel_effective_ms=cancel,
                   available_ms=now, execution_update=book["update_id"])
        if cancel is not None and (
            (is_rest and now >= cancel)
            or (not is_rest and eligible and cancel < book["event_ms"])
            or (now > arrival + TTL and cancel <= arrival + TTL)
        ):
            self.pending = None
            log.update(status="cancelled", reasons=["cancelled_in_flight"])
            return
        if now > arrival + TTL:
            self.pending = None
            log.update(status="rejected", reasons=["outside_execution_window"])
            return
        if not eligible:
            return
        if is_rest:
            side = "asks" if order.side == "buy" else "bids"
            best, cap = Decimal(book[side][0][0]), positive(limit.price)
            crossed = best < cap if order.side == "buy" else best > cap
            if not pending.resting:
                if crossed or best == cap:
                    self.pending = None
                    log.update(status="rejected", reasons=["would_take_liquidity"])
                else:
                    self.pending = replace(pending, resting=True)
                return
            if not crossed:
                return
        self.pending = None
        try:
            self._settlement(pending, market, now, log)
        except FeedError as exc:
            cancelled = exc.reason in ("ioc_unfilled", "fok_unfilled")
            log.update(status="cancelled" if cancelled else "rejected", reasons=[exc.reason])

    def _tick(
        self, now: int, check: Observation | None, order: LimitDecision | None, stop: bool,
    ) -> Row:
        market, reasons = snapshot(self.history, now, check, self.rules, self.tick)
        # Admission requires the full input set. A fault on an unowned
        # instrument must not hide a verified loss or peak on the holdings.
        valuation = market
        if market is None:
            held = {s: self.rules[s] for s, p in self.account.positions.items() if p.quantity}
            if held and len(held) < len(self.rules):
                valuation, _ = snapshot(self.history, now, check, held, self.tick)
        boundary = None
        prior = self.limits.at_ms
        if prior is not None and next_boundary_ms(prior) <= now:
            midnight = next_boundary_ms(prior)
            if (
                self.previous is not None and self.qualified_until is not None
                and self.qualified_until >= midnight and fresh_at(self.previous, midnight)
            ):
                boundary, _ = _mark(
                    self.account, self.previous, self.rules, self.costs, self.used, self.sold
                )
        return self._apply(now, check, order, stop, market, reasons, valuation, boundary)

    def _apply(
        self, now: int, check: Observation | None, order: LimitDecision | None, stop: bool,
        market: Market | None, reasons: list[str], valuation: Market | None,
        boundary: Decimal | None,
    ) -> Row:
        """Apply one reconciled event. Only the input reader can establish a boundary."""
        if valuation is not None:
            # History never goes back to an earlier quote on the same venue.
            self.used = {
                key: value for key, value in self.used.items()
                if key[0] != valuation.source or key[1] == valuation.fx.event_ms
            }
        mark, error = _mark(self.account, valuation, self.rules, self.costs, self.used, self.sold)
        self.limits = observe(self.limits, now, mark, boundary_equity=boundary, emergency=stop)
        self.previous = valuation
        self.qualified_until = check.qualified_until_ms if check else None
        log: Row = dict(
            policy=self.policy, at_ms=now, observation=asdict(check) if check else None,
            before=asdict(self.account), limits=asdict(self.limits), mark_error=error,
            daily_floor=self.limits.daily_floor, drawdown_floor=self.limits.drawdown_floor,
            boundary_equity=boundary, evidence_errors=reasons,
        )
        if order:
            log["request"] = asdict(order)
        if self.hold_unconfirmed and (self.limits.stopped or self.limits.suspended):
            if self.pending:
                self.pending = replace(self.pending, invalidated=True)
                log["outcome"] = dict(order_id=self.pending.order.order_id,
                                      status="unresolved", reasons=["safety_hold"])
            if order:
                log["decision"] = dict(status="rejected", reasons=["safety_hold"])
        elif self.limits.stopped:
            log["aborted"] = self.pending.order.order_id if self.pending else None
            self.pending = None
        else:
            if self.pending:
                log["outcome"] = {}
                self._advance(self.pending, market, now, reasons, log["outcome"])
            if order and not self.limits.stopped:
                log["decision"] = {}
                self._reserve(order, market, reasons, log["decision"])
        log["terminal_reason"] = self.limits.stop_reason
        return log

    def records(
        self, times: list[int], checks: dict[int, Observation],
        orders: dict[int, LimitDecision], stop_ms: int | None,
    ) -> Iterator[journal.Record]:
        for i, now in enumerate(times, 1):
            with localcontext(Context(prec=160)):
                event = self._tick(now, checks.get(now), orders.get(now), now == stop_ms)
                event["sequence"] = i
                record = encode(event), self.state(), self.limits.stopped
            yield record
            if self.limits.stopped:
                return


def _prepare(
    segments: list[bytes], observations: tuple[Observation, ...] | bytes | PublishedEvidence,
    orders: tuple[LimitDecision, ...], *, rules: dict[str, Rules], fx_tick: Decimal,
    costs: Costs, stop_ms: int | None,
) -> tuple[str, _Replay, Iterator[journal.Record]]:
    """Build the same verified replay for the ordinary ledger and the M13 opening."""
    if not segments or sum(map(len, segments)) > MAX_ARCHIVE_BYTES or len(orders) > 10_000:
        raise ValueError("invalid risk replay size")
    segments = list(segments)
    history = History(segments)
    source: Row = {}
    policy = POLICY
    if isinstance(observations, PublishedEvidence):
        policy = f"{POLICY}/{PUBLICATION_VERSION}"
        rules, orders = deepcopy((rules, orders))
        source.update(scenario_sha256=observations.pin, source="synthetic")
        observations = reconcile_published(
            observations, segments, history, orders, rules=rules, fx_tick=fx_tick,
            costs=costs, stop_ms=stop_ms,
        )
    elif isinstance(observations, bytes):
        policy = f"{POLICY}/{VERSION}"
        source["recording_sha256"] = hashlib.sha256(observations).hexdigest()
        observations = reconcile(observations, segments, history)
    elif any(type(o) is not Observation for o in observations):
        raise ValueError("expected original provider recording or legacy scenario")
    rules, observations, orders = deepcopy((rules, observations, orders))
    if (
        not history.books or set(history.books) != set(rules)
        or any(k not in PAIRS or v.symbol != k for k, v in rules.items())
        or not isinstance(fx_tick, Decimal) or not fx_tick.is_finite()
        or not Decimal("1e-18") <= fx_tick <= Decimal("1e24")
    ):
        raise ValueError("unverified instrument or conversion rules")
    with localcontext(Context(prec=160)):
        if (
            costs.latency_ms < DEFAULT_COSTS.latency_ms
            or costs.taker_bps < DEFAULT_COSTS.taker_bps
            or costs.fx_bps < DEFAULT_COSTS.fx_bps
            or positive(costs.minimum_usdt) < positive(DEFAULT_COSTS.minimum_usdt)
            or positive(costs.quantity_step) % positive(DEFAULT_COSTS.quantity_step)
        ):
            raise ValueError("simulation assumptions below baseline")
        for rule in rules.values():
            fields = (rule.min_price, rule.max_price, rule.tick, rule.min_qty,
                      rule.max_qty, rule.step, rule.minimum)
            for value in fields + (() if rule.maximum is None else (rule.maximum,)):
                if not isinstance(value, Decimal):
                    raise ValueError("invalid venue rule type")
                numeric_text(value)
            if (
                rule.min_price > rule.max_price or rule.min_qty > rule.max_qty
                or rule.maximum is not None and rule.maximum < rule.minimum
            ):
                raise ValueError("inconsistent venue rules")
    timeline = archive_times(history)
    checks: dict[int, Observation] = {}
    plan: dict[int, LimitDecision] = {}
    for item in observations:
        if checks and item.at_ms <= next(reversed(checks)):
            raise ValueError("duplicate or unordered observation")
        if not set(item.references) <= set(rules):
            raise ValueError("unexpected evidence symbol")
        checks[item.at_ms] = item
    for order in orders:
        if (
            not isinstance(order, LimitDecision)
            or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", order.order_id)
            or plan and order.decision_ms <= next(reversed(plan))
        ):
            raise ValueError("invalid or unordered risk plan")
        plan[integer(order.decision_ms)] = order
    timeline.update(checks)
    timeline.update(plan)
    if stop_ms is not None:
        timeline.add(integer(stop_ms))
    if not timeline:
        raise ValueError("empty risk replay")
    evidence = encode([asdict(check) for check in observations])
    manifest = encode(dict(
        policy=policy, **source, start_aud="50.00", day="Australia/Brisbane UTC+10",
        archives=history.digests, evidence_sha256=hashlib.sha256(evidence.encode()).hexdigest(),
        orders=[asdict(o) for o in orders], rules={s: asdict(r) for s, r in rules.items()},
        fx_tick=fx_tick, costs=asdict(costs), stop_ms=stop_ms,
    ))
    worker = _Replay(history, rules, costs, fx_tick, policy)
    return manifest, worker, worker.records(sorted(timeline), checks, plan, stop_ms)


def run(
    engine: Engine, segments: list[bytes],
    observations: tuple[Observation, ...] | bytes | PublishedEvidence,
    orders: tuple[LimitDecision, ...], *, rules: dict[str, Rules], fx_tick: Decimal,
    mode: journal.Mode, costs: Costs = DEFAULT_COSTS, stop_ms: int | None = None,
    shutdown: Event | None = None,
) -> Row:
    """Replay a pinned offline scenario. No callback can authorise a fill."""
    manifest, worker, records = _prepare(
        segments, observations, orders, rules=rules, fx_tick=fx_tick, costs=costs, stop_ms=stop_ms,
    )
    result = journal.run(
        engine, manifest, worker.state(), records,
        mode=mode, shutdown=shutdown,
    )
    if result["status"] == "complete" and result["state"]["pending"] is not None:
        result["status"] = "unresolved"
    return result
