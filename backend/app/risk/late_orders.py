"""One separate, non-spendable reconciliation per synthetic unresolved journal."""

import json
from dataclasses import asdict, replace
from decimal import Context, Decimal, localcontext
from threading import Event

from sqlalchemy import Engine

from app.db import make_engine
from app.midnight.late_orders import OUTCOMES, VERSION, confirmation
from app.midnight.orders import FIRST, Plan, Row, Tape, record
from app.midnight.tape import digest, wire
from app.paper.history import encode
from app.risk import journal, midnight_orders


def _source(source: Engine, plan: Plan, records: Tape, receipt: str) -> Row:
    if (type(records) is not tuple or len(records) != 15
            or any(type(r) is not bytes for r in records) or records != record(plan)):
        raise ValueError("expected the complete original synthetic inputs")
    original, rows = midnight_orders.verified(source, plan, records)
    state: Row = original["state"]
    if (original["receipt"] != receipt or original["status"] != "unresolved"
            or original["sequence"] != 10 or state["limits"]["suspended"]
            or state["limits"]["stopped"] or rows[-1][0]["at_ms"] != FIRST
            or rows[-1][0]["outcome"]["reasons"] != ["unknown_orders"]
            or rows[-1][1] != state or not state["pending"]["invalidated"]
            or state["pending"]["order"] != asdict(plan.requests()[0])):
        raise ValueError("expected original unresolved order and external receipt")
    return state


def _execution(plan: Plan, original: Row, proof: Row) -> Row:
    # Run a disposable M4 control with the same order and books, changing only
    # order visibility. Never feed a later price or a new order to the source.
    control = replace(plan, path="purchase")
    ticks = tuple(replace(t, orders_known=True) for t in plan.ticks())
    if control.requests() != plan.requests() or ticks != control.ticks():
        raise ValueError("different execution inputs")
    tape = record(control)
    db = make_engine("sqlite://")
    try:
        result = midnight_orders.run(db, control, tape, mode="new")
        checked, rows = midnight_orders.verified(db, control, tape)
    finally:
        db.dispose()
    index = 9 + int(plan.stress)
    event, state = rows[index]
    outcome = event["outcome"]
    if (result != checked or checked["status"] != "complete"
            or dict(rows[index-1][1]["pending"], invalidated=True) != original["pending"]
            or event["before"] != original["account"] or state["pending"] is not None
            or outcome["status"] != "filled" or outcome["order_id"] != proof["order"]["order_id"]
            or outcome["available_ms"] != proof["effective_ms"]
            or outcome["candidate_levels"] != [[proof["price_usdt"], proof["filled"]]]
            or any(outcome[k] != proof[k] for k in ("fx_aud", "exchange_fee_usdt", "fx_fee_aud"))):
        raise ValueError("inconsistent synthetic execution")
    return dict(outcome=outcome, control=result["receipt"], account=state["account"])


def _posting(plan: Plan, original: Row, proof: Row) -> Row:
    if proof["status"] == "filled":
        posting = _execution(plan, original, proof)
    else:
        posting = dict(outcome=None, control=None, account=original["account"])
    account = posting["account"]
    amounts = dict(account["positions"][plan.asset], cash_aud=account["cash_aud"],
                   fees_aud=account["fees_aud"], realised_aud=account["realized_aud"])
    if any(Decimal(proof["statement"][k]) != Decimal(v) for k, v in amounts.items()):
        raise ValueError("late account statement mismatch")
    return dict(posting, status=proof["status"], blocked=True, parent=proof["parent"],
                received_ms=proof["received_ms"], confirmed_ms=proof["statement"]["at_ms"],
                effective_ms=proof["effective_ms"], original_hold=original["pending"])


def _seal_conflict(db: Engine, other: str, initial: str, reply: bytes) -> None:
    # A submitted, canonical opposite answer for this exact parent disqualifies
    # the comparison permanently. Never seal the parent or an unrelated ledger.
    with db.begin() as conn:
        if not getattr(conn.connection.driver_connection, "in_transaction", False):
            conn.exec_driver_sql("BEGIN IMMEDIATE")
        if journal._tables(conn) != set(journal.schema.tables):
            return
        saved = journal._saved(conn)
        if saved.manifest != other or saved.initial != initial:
            return
        count, state, stopped = journal._prefix(conn, saved, None)
        if not stopped:
            # Preserve the conflicting bytes without attributing a simulator
            # conflict to an operator or changing a single account amount.
            refusal = encode(dict(kind="late_conflict", submitted=json.loads(reply)))
            journal._append(conn, other, initial, count, state, (refusal, state, True))
    raise ValueError("conflicting late confirmations, comparison sealed")


def run(
    db: Engine, source: Engine, plan: Plan, records: Tape, reply: bytes, *,
    expected_receipt: str, mode: journal.Mode, expected_sequence: int | None = None,
    shutdown: Event | None = None,
) -> Row:
    """Recheck the original before and after every separate commit or verification."""
    if (db is source or db.dialect.name != "sqlite" or source.dialect.name != "sqlite"
            or type(reply) is not bytes or len(reply) > 4096
            or mode not in ("new", "resume", "verify")
            or (mode == "resume" and type(expected_sequence) is not int)):
        raise ValueError("isolated synthetic reconciliation and checkpoint required")
    choices = [confirmation(plan, expected_receipt, s) for s in OUTCOMES]
    if reply not in choices:
        raise ValueError("unverified late confirmation")
    plan = Plan(**asdict(plan))
    proof = json.loads(reply)
    with localcontext(Context(prec=160)):
        original = _source(source, plan, records, expected_receipt)
        initial = encode(dict(parent=expected_receipt, blocked=True,
                              original_hold=original["pending"], status="unresolved"))
        manifests = [encode(dict(format=VERSION, parent=expected_receipt,
                                 source="synthetic", reply=digest(r))) for r in choices]
        manifest, other = (manifests if reply == choices[0] else manifests[::-1])
        posting = _posting(plan, original, proof)
        item = (reply.decode("ascii"), encode(posting), False)
        try:
            result = journal.run(db, manifest, initial, iter([item]), mode=mode,
                                 expected_sequence=expected_sequence, shutdown=shutdown)
        except ValueError:
            if mode != "verify":
                _seal_conflict(db, other, initial, reply)
            raise
        if result["status"] == "stopped":
            raise journal.JournalStopped("sealed reconciliation")
        _source(source, plan, records, expected_receipt)
        # A conflicting answer or emergency can seal the linked record while
        # we recheck its parent. Refuse an obsolete checkpoint in that case.
        with db.connect() as conn:
            tip = journal._saved(conn)
            if (tip.manifest != manifest or tip.initial != initial or tip.stopped
                    or tip.sequence != result["sequence"] or tip.state != encode(result["state"])):
                raise ValueError("late reconciliation changed")
            journal._prefix(conn, tip, iter([item]))
        result["receipt"] = digest(wire([manifest, result]))
        return result
