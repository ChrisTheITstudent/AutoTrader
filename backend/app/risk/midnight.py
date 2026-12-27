"""M4 replay of the fixed synthetic M13 plan. No account, order or price override."""

import json
from collections.abc import Iterator
from dataclasses import asdict
from decimal import Context, Decimal, localcontext
from threading import Event

from sqlalchemy import Engine

from app.backtest.design import BASE, FX_TICK, STRESS, instruments
from app.backtest.replay import prepare
from app.market_data.models import FeedError
from app.midnight.opening import Opening, opening_window
from app.midnight.study import Refused, Transition, market_at, transitions
from app.midnight.tape import STEP, VERSION, Plan, Row, Tape, digest, wire
from app.paper.history import encode
from app.risk import engine, journal
from app.risk.evidence import fresh_at
from app.risk.limits import next_boundary_ms
from app.risk.pricing import Market
from app.risk.publications import PublishedEvidence, scenario_pin

_POLICY = f"{engine.POLICY}/{VERSION}"


def _opening(
    plan: Plan, lot: Opening,
) -> tuple[str, str, engine._Replay, list[journal.Record]]:
    """Rebuild the original M4 orders, fills, capacity and limits on one worker."""
    prepared = prepare(opening_window(plan.asset, plan.partial))
    segments = list(prepared.segments)
    rules, costs = instruments(), STRESS if plan.stress else BASE
    pin = scenario_pin(
        prepared.publications, segments, prepared.orders, rules=rules, fx_tick=FX_TICK,
        costs=costs, stop_ms=None,
    )
    manifest, worker, events = engine._prepare(
        segments, PublishedEvidence(prepared.publications, pin), prepared.orders,
        rules=rules, fx_tick=FX_TICK, costs=costs, stop_ms=None,
    )
    initial = worker.state()
    prefix = list(events)
    pairs = [(json.loads(e), json.loads(s)) for e, s, _ in prefix]
    if (len(prefix) != 7 or digest(wire(pairs)) != lot.journal
            or worker.account != lot.portfolio or worker.limits != lot.limits
            or worker.pending is not None or worker.seen != {lot.order_id}
            or worker.qualified_until != lot.at_ms):
        raise ValueError("unverified midnight opening")
    worker.policy = _POLICY
    return manifest, initial, worker, prefix


def _close(worker: engine._Replay, at: int) -> tuple[Market, Decimal]:
    """Only a phase-zero record can reach this check. Use the old book and account."""
    previous = worker.previous
    if (worker.limits.at_ms != at - STEP or next_boundary_ms(at - STEP) != at
            or previous is None or not fresh_at(previous, at) or worker.pending is not None
            or worker.limits.blocked or worker.limits.suspended or worker.limits.stopped):
        raise Refused("unverified_midnight")
    close, error = engine._mark(
        worker.account, previous, worker.rules, worker.costs, worker.used, worker.sold,
    )
    if error or close is None or close != worker.limits.equity:
        raise Refused("unverified_close")
    return previous, close


def _apply(worker: engine._Replay, step: Transition) -> Iterator[Row]:
    if step.values is None:
        previous, close = _close(worker, step.at)
        event = worker._apply(step.at, None, None, False, previous, [], previous, close)
        event.update(kind="midnight_close", phase=0)
        yield event
        return
    # A block is a proved sequence of identical inputs, with no open order.
    # Validate the overlapping seventh observation without posting it again.
    for at in dict.fromkeys((step.at, step.end - STEP)):
        market = market_at(step.values, at)
        if not fresh_at(market, at) or worker.pending is not None:
            raise Refused("unverified_mark")
        prior = worker.limits.at_ms
        if prior is None or next_boundary_ms(prior) <= at:
            raise Refused("missing_close")
        if at == prior and worker.qualified_until == at:
            mark, error = engine._mark(
                worker.account, market, worker.rules, worker.costs, worker.used, worker.sold,
            )
            if error or mark is None or mark != worker.limits.equity:
                raise Refused("opening_mismatch")
            continue
        stop = step.values["orders"]["emergency"]
        event = worker._apply(at, None, None, stop, market, [], market, None)
        event.update(kind="midnight_mark", phase=1)
        yield event


def _continuation(
    worker: engine._Replay, plan: Plan, lot: Opening, records: Tape,
) -> Iterator[journal.Record]:
    sequence = 7
    expected = lot.at_ms
    try:
        for step in transitions(plan, lot, records):
            for event in _apply(worker, step):
                sequence += 1
                event.update(sequence=sequence, source_sha256=step.source_sha256)
                limits = worker.limits
                yield encode(event), worker.state(), limits.stopped
                if limits.stopped or limits.suspended or limits.blocked:
                    return
            expected = step.end
        return
    except Refused as exc:
        reason = str(exc)
    except (ValueError, ArithmeticError, KeyError, TypeError, IndexError, RecursionError,
            FeedError):
        reason = "invalid_evidence"
    # Advance only to the next expected instant. Do not use the failed row's
    # clock, grant a daily budget, settle an order or erase an earlier stop.
    event = worker._apply(expected, None, None, False, None, [reason], None, None)
    event.update(sequence=sequence + 1, kind="midnight_refusal")
    yield encode(event), worker.state(), worker.limits.stopped


def _replay(
    db: Engine, plan: Plan, records: Tape, mode: journal.Mode, shutdown: Event | None,
    expected_sequence: int | None,
) -> tuple[Row, list[tuple[Row, Row]]]:
    if type(plan) is not Plan or type(records) is not tuple or any(
        type(item) is not bytes for item in records
    ):
        raise ValueError("fixed synthetic midnight inputs required")
    if mode == "resume" and expected_sequence is None:
        raise ValueError("expected external checkpoint")
    plan = Plan(**asdict(plan))
    lot = plan.lot()
    opening, initial, worker, prefix = _opening(plan, lot)
    # The manifest binds even an unseen suffix for recovery. It supplies
    # no future valuation or decision to the event reader.
    manifest = encode(dict(
        policy=_POLICY, source="synthetic", start_aud="50.00", plan=asdict(plan),
        opening=json.loads(opening), opening_journal=lot.journal,
        transcript=digest(wire([digest(item) for item in records])),
    ))
    rows: list[tuple[Row, Row]] = []

    def stream() -> Iterator[journal.Record]:
        yield from prefix
        yield from _continuation(worker, plan, lot, records)

    def checked() -> Iterator[journal.Record]:
        for item in stream():
            if mode == "verify":
                rows.append((json.loads(item[0]), json.loads(item[1])))
            yield item

    result = journal.run(
        db, manifest, initial, checked(), mode=mode, shutdown=shutdown,
        expected_sequence=expected_sequence,
    )
    if mode == "verify" and result["sequence"] != len(rows):
        # A sealed manual stop is the only row the journal verifies outside
        # the deterministic stream. Never read new rows after verification.
        if result["status"] != "stopped" or result["sequence"] != len(rows) + 1:
            raise ValueError("inconsistent midnight prefix")
        rows.append((json.loads(journal._MANUAL), result["state"]))
    # Keep this receipt outside the database. A count alone cannot distinguish
    # a final close from a manual stop at the same sequence.
    result["receipt"] = digest(wire([manifest, result]))
    return result, rows


def run(
    db: Engine, plan: Plan, records: Tape, *, mode: journal.Mode,
    shutdown: Event | None = None, expected_sequence: int | None = None,
) -> Row:
    """Persist a synthetic replay. Completion alone never establishes performance."""
    with localcontext(Context(prec=160)):
        return _replay(db, plan, records, mode, shutdown, expected_sequence)[0]


def verified(db: Engine, plan: Plan, records: Tape) -> tuple[Row, list[tuple[Row, Row]]]:
    """Recompute every expected row and compare it to the committed journal."""
    with localcontext(Context(prec=160)):
        return _replay(db, plan, records, "verify", None, None)
