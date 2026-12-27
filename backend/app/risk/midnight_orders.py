"""Reconcile the closed synthetic order exercise. Never submit or infer a real order."""

import json
from collections.abc import Iterator
from dataclasses import asdict, replace
from decimal import Context, Decimal, localcontext
from threading import Event

from sqlalchemy import Engine

from app.backtest.design import BASE, FX_TICK, STRESS, instruments
from app.midnight.orders import (
    END,
    FIRST,
    START,
    STEP,
    VERSION,
    Plan,
    Row,
    Tape,
    archives,
    record,
)
from app.midnight.tape import digest, wire
from app.paper.history import encode
from app.risk import engine, journal
from app.risk.evidence import fresh_at
from app.risk.limits import observe
from app.risk.publications import PublishedEvidence, scenario_pin


def _prepare(plan: Plan) -> tuple[str, engine._Replay, Iterator[journal.Record]]:
    segments, publications = archives(plan.ticks())
    orders = plan.requests()
    rules, costs = instruments(), STRESS if plan.stress else BASE
    stop = FIRST if plan.path == "emergency" else None
    pin = scenario_pin(
        publications, list(segments), orders, rules=rules, fx_tick=FX_TICK, costs=costs,
        stop_ms=stop,
    )
    manifest, worker, ticks = engine._prepare(
        list(segments), PublishedEvidence(publications, pin), orders, rules=rules,
        fx_tick=FX_TICK, costs=costs, stop_ms=stop,
    )
    worker.policy += "/" + VERSION
    worker.hold_unconfirmed = True
    return manifest, worker, ticks


def _close(worker: engine._Replay, source: Row) -> Row:
    # This phase is a valuation only. No execution, expiry, cancellation or new capacity.
    previous, pending = worker.previous, worker.pending
    if (previous is None or not fresh_at(previous, FIRST)
            or worker.limits.at_ms != FIRST - STEP or worker.qualified_until != FIRST - STEP
            or worker.limits.blocked or worker.limits.suspended or worker.limits.stopped
            or not pending or pending.invalidated or asdict(pending.order) != source["pending"]):
        raise ValueError("unverified pending order at midnight")
    value, error = engine._mark(
        worker.account, previous, worker.rules, worker.costs, worker.used, worker.sold,
    )
    if error or value is None or value != worker.limits.equity:
        raise ValueError("unverified order close")
    worker.limits = observe(worker.limits, FIRST, value, boundary_equity=value)
    return dict(
        policy=worker.policy, kind="order_close", phase=0, at_ms=FIRST,
        before=asdict(worker.account), limits=asdict(worker.limits), boundary_equity=value,
        mark_error=None, evidence_errors=[], reservation=asdict(pending),
    )


def _check_reply(event: Row, source: Row, worker: engine._Replay) -> None:
    # A simulator confirmation must agree with the independent M4 decision.
    if event.get("request") != source["request"] or (
        "request" in event and event["decision"]["status"] != "reserved"
    ):
        raise ValueError("unreconciled order request")
    reply, outcome = source["reply"], event.get("outcome")
    if not reply or not outcome:
        if reply != outcome:
            raise ValueError("missing order confirmation")
        return
    status = outcome["status"]
    filled = Decimal(outcome.get("filled_quantity", "0"))
    cancelled = Decimal(outcome.get("cancelled_quantity", "0"))
    if status == "cancelled":
        if outcome["reasons"] != ["cancelled_in_flight"]:
            raise ValueError("unconfirmed cancellation")
        cancelled = Decimal("0.060")
    remaining = Decimal(worker.pending.order.quantity) if worker.pending else Decimal(0)
    expected = "unresolved" if reply["status"] in ("halt", "unknown") else reply["status"]
    if (status != expected or outcome["order_id"] != reply["order_id"]
            or (filled, cancelled, remaining) != tuple(
                Decimal(reply[key]) for key in ("filled", "cancelled", "remaining")
            )):
        raise ValueError("unreconciled order confirmation")
    event["confirmation"] = reply


def _reject(
    worker: engine._Replay, seq: int, now: int, reason: str, *, emergency: bool = False,
) -> journal.Record:
    # Refuse the next expected event without trusting any fields in a changed record.
    if worker.pending:
        worker.pending = replace(worker.pending, invalidated=True)
    worker.limits = observe(worker.limits, now, None, emergency=emergency)
    event = dict(policy=worker.policy, sequence=seq, at_ms=now, kind="order_refusal",
                 evidence_errors=[reason], limits=asdict(worker.limits),
                 before=asdict(worker.account), mark_error=reason,
                 terminal_reason=worker.limits.stop_reason)
    return encode(event), worker.state(), worker.limits.stopped


def _stream(
    worker: engine._Replay, ticks: Iterator[journal.Record], records: Tape, expected: Tape,
    plan: Plan,
) -> Iterator[journal.Record]:
    # Compare each emission to the declared simulation before applying it. A later
    # difference cannot rewrite an earlier request or release an unresolved hold.
    times = (*range(START, FIRST, STEP), FIRST, *range(FIRST, END + 1, STEP))
    for index, (now, raw) in enumerate(zip(times, expected[1:], strict=True), 1):
        if index >= len(records) or records[index] != raw:
            # The emergency is independently scheduled in the M4 manifest. A damaged
            # same-time confirmation or barrier cannot suppress it.
            yield _reject(worker, index, now, "missing_or_conflicting_order_evidence",
                          emergency=plan.path == "emergency" and now == FIRST)
            return
        source = json.loads(raw)
        if source["phase"] == 0:
            event = _close(worker, source)
        else:
            encoded, _, _ = next(ticks)
            event = json.loads(encoded)
            if event["at_ms"] != now:
                raise ValueError("unexpected M4 order clock")
            event.update(phase=1, kind="order_tick")
            _check_reply(event, source, worker)
        event.update(sequence=index, source_sha256=digest(raw))
        yield encode(event), worker.state(), worker.limits.stopped
        if (worker.limits.stopped or worker.limits.suspended or worker.limits.blocked
                or (worker.pending and worker.pending.invalidated)):
            return
    if next(ticks, None) is not None:
        raise ValueError("unexpected M4 order events")
    if len(records) != len(expected):
        yield _reject(worker, len(expected), END, "trailing_order_evidence")


def _replay(
    db: Engine, plan: Plan, records: Tape, mode: journal.Mode,
    shutdown: Event | None, expected_sequence: int | None,
) -> tuple[Row, list[tuple[Row, Row]]]:
    if (type(plan) is not Plan or type(records) is not tuple or not 1 <= len(records) <= 32
            or any(type(item) is not bytes or len(item) > 8192 for item in records)):
        raise ValueError("fixed synthetic order evidence required")
    if mode == "resume" and expected_sequence is None:
        raise ValueError("expected external checkpoint")
    plan = Plan(**asdict(plan))
    expected = record(plan)
    if records[0] != expected[0]:
        raise ValueError("unverified order manifest")
    opening, worker, ticks = _prepare(plan)
    manifest = encode(dict(
        format=VERSION, source="synthetic", scenario=json.loads(opening), plan=asdict(plan),
        transcript=digest(wire([digest(r) for r in records])),
    ))
    rows: list[tuple[Row, Row]] = []

    def stream() -> Iterator[journal.Record]:
        for item in _stream(worker, ticks, records, expected, plan):
            if mode == "verify":
                rows.append((json.loads(item[0]), json.loads(item[1])))
            yield item

    result = journal.run(
        db, manifest, worker.state(), stream(), mode=mode, shutdown=shutdown,
        expected_sequence=expected_sequence,
    )
    if mode == "verify" and result["sequence"] != len(rows):
        if result["status"] != "stopped" or result["sequence"] != len(rows) + 1:
            raise ValueError("inconsistent order prefix")
        rows.append((json.loads(journal._MANUAL), result["state"]))
    if result["status"] == "complete" and result["state"]["pending"] is not None:
        result["status"] = "unresolved"
    result["receipt"] = digest(wire([manifest, result]))
    return result, rows


def run(
    db: Engine, plan: Plan, records: Tape, *, mode: journal.Mode,
    shutdown: Event | None = None, expected_sequence: int | None = None,
) -> Row:
    with localcontext(Context(prec=160)):
        return _replay(db, plan, records, mode, shutdown, expected_sequence)[0]


def verified(db: Engine, plan: Plan, records: Tape) -> tuple[Row, list[tuple[Row, Row]]]:
    with localcontext(Context(prec=160)):
        return _replay(db, plan, records, "verify", None, None)
