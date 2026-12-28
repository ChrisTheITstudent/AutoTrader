"""A separate, valuation-only M4 ledger. Never reopen a source or submit an order."""

import json
import os
from dataclasses import asdict
from decimal import Context, Decimal, localcontext
from pathlib import Path
from threading import Event

from sqlalchemy import Connection, Engine, select

from app.backtest.design import BASE, FX_TICK, STRESS, instruments
from app.midnight.continuation import TIMES, VERSION, Case
from app.midnight.late_orders import confirmation
from app.midnight.orders import FIRST, STEP, Plan, Row, archives, record
from app.midnight.tape import digest, wire
from app.paper.history import Portfolio, Position, encode
from app.risk import engine, journal, late_orders, midnight_orders
from app.risk.limits import Limits, observe
from app.risk.publications import PublishedEvidence, scenario_pin


def _file(db: Engine, name: str) -> Path:
    if db.dialect.name != "sqlite" or not db.url.database or db.url.query:
        raise ValueError("expected a dedicated SQLite exercise")
    path = Path(db.url.database)
    if (not path.is_absolute() or path.resolve() != path or path.name != name
            or path.is_symlink() or (path.exists() and (
                not path.is_file() or path.stat().st_nlink != 1))):
        raise ValueError("unexpected continuation location")
    return path


def _claim(path: Path, key: bytes, *, new: bool = False) -> None:
    # The same source always names one child. Reserve its identity independently
    # of the child file, even if a later restart loses that file.
    try:
        if new:
            with path.open("xb") as fh:
                fh.write(key)
                fh.flush()
                os.fsync(fh.fileno())
        if (path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1
                or path.stat().st_size != len(key) or path.read_bytes() != key):
            raise ValueError("changed continuation claim")
    except OSError as exc:
        raise ValueError("missing or already claimed continuation") from exc


def _verified(source: Engine, late: Engine, case: Case) -> tuple[Row, Row]:
    tape = record(case.plan)
    proof = confirmation(case.plan, case.parent, case.outcome)
    linked = late_orders.run(late, source, case.plan, tape, proof,
                             expected_receipt=case.parent, mode="verify")
    original, _ = midnight_orders.verified(source, case.plan, tape)
    posting = linked["state"]
    if (linked["status"] != "complete" or linked["sequence"] != 1
            or linked["receipt"] != case.linked or posting["parent"] != case.parent
            or original["receipt"] != case.parent or original["status"] != "unresolved"
            or original["state"]["pending"] != posting["original_hold"]
            or posting["status"] != case.outcome or not posting["blocked"]
            or not FIRST <= posting["effective_ms"] < posting["received_ms"]
            < posting["confirmed_ms"] == TIMES[0] - STEP):
        raise ValueError("unverified continuation receipts")
    return original["state"]["limits"], posting["account"]


def _opening(limits: Row, account: Row) -> tuple[Limits, Portfolio]:
    old = Limits(**{**limits, **{k: Decimal(limits[k]) for k in ("opening", "peak", "equity")}})
    if old.blocked or old.stopped or old.suspended or old.at_ms != FIRST:
        raise ValueError("ineligible parent")
    carry = Portfolio(
        positions={symbol: Position(Decimal(v["quantity"]), Decimal(v["basis_aud"]))
                   for symbol, v in account["positions"].items()},
        cash_aud=Decimal(account["cash_aud"]), fees_aud=Decimal(account["fees_aud"]),
        realized_aud=Decimal(account["realized_aud"]),
    )
    # Preserve the prior risk floors. The known cash is not an equity mark.
    return observe(old, TIMES[0] - STEP, None), carry


def _prepare(case: Case, limits: Row, account: Row) -> tuple[str, str, list[journal.Record]]:
    segments, raw = archives(case.ticks())
    rules, costs = instruments(), STRESS if case.plan.stress else BASE
    stop = TIMES[2] if case.path == "emergency" else None
    pin = scenario_pin(raw, list(segments), (), rules=rules, fx_tick=FX_TICK,
                       costs=costs, stop_ms=stop)
    header, worker, records = engine._prepare(
        list(segments), PublishedEvidence(raw, pin), (), rules=rules, fx_tick=FX_TICK,
        costs=costs, stop_ms=stop,
    )
    worker.limits, worker.account = _opening(limits, account)
    worker.policy += "/" + VERSION
    manifest = encode(dict(format=VERSION, source="synthetic", case=asdict(case),
                           valuation=json.loads(header), prior_gap=True, orders_allowed=False))
    initial = worker.state()
    history: list[journal.Record] = []
    for i, now in enumerate(TIMES):
        prior = worker.limits
        item = next(records, None)
        if item is None:
            raise ValueError("missing continuation mark")
        raw_event, _, _ = item
        event = json.loads(raw_event)
        if (event["at_ms"] != now or event["sequence"] != i + 1 or worker.pending
                or any(k in event for k in ("request", "decision", "outcome"))
                or event["before"] != account
                or worker.limits.boundary_missing):
            raise ValueError("invalid continuation mark")
        observation = event["observation"]
        market = worker.previous
        if event["evidence_errors"] or event["mark_error"] or market is None:
            if i != 2 or case.path not in ("gap", "emergency"):
                raise ValueError("unverified continuation inputs")
            # Even a cash-only path needs simultaneous, qualified evidence.
            worker.limits = observe(prior, now, None, emergency=now == stop)
            event.update(limits=asdict(worker.limits), mark_error="missing_evidence")
        elif (not observation or not observation["orders_known"]
              or worker.qualified_until != now or market.fx.event_ms != now
              or any(book["event_ms"] != now for book in market.books.values())):
            raise ValueError("stale continuation inputs")
        event.update(kind="continuation", prior_gap=True, orders_allowed=False)
        history.append((encode(event), worker.state(), worker.limits.stopped))
        if worker.limits.stopped or worker.limits.suspended or worker.limits.blocked:
            break
    return manifest, initial, history


def _version(conn: Connection, path: Path) -> tuple[int, int, int]:
    # Compare SQLite data_version on the same connection. A different
    # connection may have committed a stop while another ledger was read.
    meta = path.stat()
    actual = Path(conn.exec_driver_sql("PRAGMA database_list").one()[2])
    if actual != path or meta.st_nlink != 1 or path.is_symlink():
        raise ValueError("changed continuation database")
    return meta.st_dev, meta.st_ino, int(conn.exec_driver_sql("PRAGMA data_version").scalar_one())


def _run(
    db: Engine, source: Engine, late: Engine, case: Case, *, mode: journal.Mode,
    expected_sequence: int | None, shutdown: Event | None,
) -> tuple[Row, list[tuple[Row, Row]]]:
    if (type(case) is not Case or type(case.plan) is not Plan
            or mode not in ("new", "resume", "verify")
            or (mode == "resume" and (type(expected_sequence) is not int
                                       or expected_sequence not in range(len(TIMES) + 1)))
            or (mode != "resume" and expected_sequence is not None)):
        raise ValueError("expected a fixed continuation and checkpoint")
    case = Case(Plan(**asdict(case.plan)), case.parent, case.linked, case.outcome, case.path)
    origin = _file(source, "source.db")
    linked = _file(late, "late.db")
    child = _file(db, "continuation.db")
    if (origin.parent != linked.parent or origin.parent != child.parent
            or not origin.exists() or not linked.exists()
            or (mode != "new" and not child.exists())):
        raise ValueError("missing or unrelated continuation files")
    if mode == "new" and child.exists() and child.stat().st_size:
        raise ValueError("continuation already exists")
    checked = _verified(source, late, case)
    manifest, initial, history = _prepare(case, *checked)
    claim = origin.with_name("continuation.claim")
    key = wire(dict(parent=case.parent, manifest=digest(manifest.encode("ascii"))))
    _claim(claim, key, new=mode == "new")
    result = journal.run(db, manifest, initial, iter(history), mode=mode,
                         shutdown=shutdown, expected_sequence=expected_sequence)
    count = result["sequence"]
    if (result["status"] == "stopped" and (count != len(history) or not history[-1][2])):
        raise journal.JournalStopped("sealed continuation")
    with source.connect() as src, late.connect() as link, db.connect() as conn:
        guards = ((src, origin), (link, linked), (conn, child))
        versions = [_version(c, name) for c, name in guards]
        if _verified(source, late, case) != checked:
            raise ValueError("changed continuation ancestors")
        _claim(claim, key)
        saved = journal._saved(conn)
        if (saved.manifest != manifest or saved.initial != initial or saved.sequence != count
                or saved.state != encode(result["state"])
                or bool(saved.stopped) != (result["status"] == "stopped")):
            raise ValueError("concurrent continuation change")
        # A manual stop can occupy the exact slot of a scheduled stop.
        # Only an exact committed prefix can supply marks to the reader.
        stored = conn.execute(select(journal.entries).order_by(journal.entries.c.sequence))
        if [(r.sequence, r.record, r.state, r.stopped) for r in stored] != [
            (n, event, snapshot, int(stop))
            for n, (event, snapshot, stop) in enumerate(history[:count], 1)
        ]:
            raise ValueError("changed or manually stopped continuation")
        if versions != [_version(c, name) for c, name in guards]:
            raise ValueError("journals changed during verification")
    state = result["state"]["limits"]
    if result["status"] == "complete" and (state["suspended"] or state["equity"] is None):
        result["status"] = "withheld"
    result.update(prior_gap=True, orders_allowed=False, credit=0)
    result["receipt"] = digest(wire([manifest, result]))
    return result, [(json.loads(e), json.loads(s)) for e, s, _ in history[:count]]


def run(
    db: Engine, source: Engine, late: Engine, case: Case, *, mode: journal.Mode,
    expected_sequence: int | None = None, shutdown: Event | None = None,
) -> Row:
    with localcontext(Context(prec=160)):
        return _run(db, source, late, case, mode=mode,
                    expected_sequence=expected_sequence, shutdown=shutdown)[0]


def verified(
    db: Engine, source: Engine, late: Engine, case: Case,
) -> tuple[Row, list[tuple[Row, Row]]]:
    with localcontext(Context(prec=160)):
        return _run(db, source, late, case, mode="verify", expected_sequence=None, shutdown=None)
