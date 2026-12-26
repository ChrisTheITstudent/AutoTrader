"""Crash only spawned test writers. Reopen saved synthetic inputs for every replay."""

import json
import multiprocessing
import os
import re
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from decimal import Decimal
from functools import partial
from pathlib import Path
from unittest.mock import patch

from provider_rig import BTC, ETH
from publication_probe import OPTIONS, partial_case, record, refused
from saved_risk_probe import (
    ORDERS,
    TIMES,
    check_reference,
    compose_database,
    disposable_schema,
    read_ledger,
)
from sqlalchemy import event, inspect, select

from app.db import make_engine
from app.paper.history import LimitDecision, encode
from app.paper.replay import Costs
from app.paper.venue import Limit, Rules
from app.risk import journal
from app.risk.engine import run
from app.risk.publications import PublishedEvidence, scenario_pin


def _plan(count, orders, rules, fx_tick, costs, stop_ms):
    values = dict(count=count, orders=[asdict(o) for o in orders],
                  rules={s: asdict(r) for s, r in rules.items()},
                  fx_tick=fx_tick, costs=asdict(costs), stop_ms=stop_ms)
    return encode(values).encode("ascii")


@dataclass(frozen=True)
class Saved:
    folder: Path
    pin: str  # Passed separately by the parent. Never derive a new pin on restart.

    def replay(self, db, mode):
        plan = (self.folder / "plan.json").read_bytes()
        data = json.loads(plan)
        raw = (self.folder / "events.json").read_bytes()
        segments = [(self.folder / f"archive-{i}").read_bytes() for i in range(data["count"])]
        orders = tuple(
            LimitDecision(**{**row, "limit": Limit(**row["limit"])}) for row in data["orders"]
        )
        rules = {
            s: Rules(symbol=s, **{k: Decimal(v) if v is not None else None
                                  for k, v in row.items() if k != "symbol"})
            for s, row in data["rules"].items()
        }
        options = dict(rules=rules, fx_tick=Decimal(data["fx_tick"]),
                       costs=Costs(**data["costs"]), stop_ms=data["stop_ms"])
        if plan != _plan(len(segments), orders, **options):
            raise ValueError("noncanonical test plan")
        return run(db, segments, PublishedEvidence(raw, self.pin), orders, mode=mode, **options)


def _save(folder, raw, segments, orders, options):
    folder.mkdir()
    for i, segment in enumerate(segments):
        (folder / f"archive-{i}").write_bytes(segment)
    (folder / "events.json").write_bytes(raw)
    plan = _plan(len(segments), orders, **options, costs=Costs(), stop_ms=None)
    (folder / "plan.json").write_bytes(plan)
    return Saved(folder, scenario_pin(raw, segments, orders, **options))


def _open(folder, namespace):
    if namespace is None:
        return make_engine(f"sqlite:///{folder / 'writer.db'}")
    assert re.fullmatch(r"saved_risk_ci_[0-9a-f]{32}", namespace)
    return compose_database().execution_options(schema_translate_map={None: namespace})


def _worker(saved, folder, namespace, mode, sequence, phase):
    """Exit without running cleanup at the specified SQL or driver boundary."""
    db = _open(folder, namespace)
    commit = db.dialect.do_commit
    armed = False

    def after_sql(conn, cursor, statement, params, ctx, many):
        nonlocal armed
        if phase == "schema" and ctx.isddl:
            os._exit(71)
        if not (ctx.isinsert or ctx.isupdate):
            return
        if ctx.compiled_parameters[0].get("sequence") != sequence:
            return
        if phase == "update" and ctx.isupdate:
            os._exit(72)
        if ctx.isinsert:
            if phase == "insert":
                os._exit(73)
            armed = True

    def after_commit(connection):
        commit(connection)
        if armed and phase == "commit":
            os._exit(74)

    try:
        event.listen(db, "after_cursor_execute", after_sql)
        with patch.object(db.dialect, "do_commit", after_commit):
            if mode == "stop":
                journal.emergency_stop(db)
            else:
                saved.replay(db, mode)
    finally:
        db.dispose()


def _start(saved, folder, namespace, mode, sequence=-1, phase=None):
    expected = {"schema": 71, "update": 72, "insert": 73, "commit": 74, None: 0}[phase]
    process = multiprocessing.get_context("spawn").Process(
        target=_worker, args=(saved, folder, namespace, mode, sequence, phase),
    )
    process.start()
    try:
        process.join(45)
        if process.is_alive():
            process.kill()
            process.join()
            raise AssertionError("synthetic recovery process timed out")
        assert process.exitcode == expected, (mode, sequence, phase, process.exitcode)
    finally:
        process.close()


def _reference(saved):
    db = make_engine(f"sqlite:///{saved.folder / 'baseline.db'}")
    try:
        result = saved.replay(db, "new")
        assert saved.replay(db, "verify") == result
        return result, read_ledger(db)
    finally:
        db.dispose()


def _prefix(db, reference, count):
    tip, rows = reference
    db.dispose()
    with db.connect() as connection:
        actual = connection.execute(select(journal.checkpoint)).one()
        committed = connection.execute(
            select(journal.entries).order_by(journal.entries.c.sequence)
        ).all()
    assert committed == rows[:count] and len(committed) == count
    assert actual.manifest == tip.manifest and actual.initial == tip.initial
    assert actual.state == (rows[count - 1].state if count else tip.initial)
    assert actual.sequence == count and actual.stopped == (rows[count - 1].stopped if count else 0)


def _sealed(db, saved, expected):
    assert saved.replay(db, "verify")["status"] == "stopped"
    try:
        saved.replay(db, "resume")
    except journal.JournalStopped:
        pass
    else:
        raise AssertionError("reopened a permanently stopped ledger")
    assert journal.emergency_stop(db) == len(expected[1])
    assert read_ledger(db) == expected


def _drawdown(db, start, saved, reference, whole):
    namespace = db.get_execution_options().get("schema_translate_map", {}).get(None)
    for phase in ("schema", "insert"):
        start("new", 0, phase)
        db.dispose()
        assert inspect(db).get_table_names(schema=namespace) == []
    start("new", 0, "commit")
    _prefix(db, reference, 0)
    # First reserve, fill, suspend, cross midnight, set a peak, lose the
    # valuation, then stop. Check every committed prefix before the next exit.
    for seq, phase in (
        (1, "update"), (2, "insert"), (2, "commit"), (5, "commit"),
        (6, "insert"), (6, "commit"), (8, "commit"), (10, "commit"),
        (11, "commit"), (12, "insert"), (12, "commit"),
    ):
        start("resume", seq, phase)
        count = seq if phase == "commit" else seq - 1
        _prefix(db, reference, count)
        if count == 1:
            # Identical economics with different archive boundaries. Even a
            # valid fresh digest cannot substitute for the original manifest.
            raw, segments, alternate = whole
            for pin, reason in ((saved.pin, "invalid offline publication evidence"),
                                (alternate.pin, "risk ledger input mismatch")):
                assert refused(db, segments, PublishedEvidence(raw, pin),
                               ORDERS, "resume") == reason
                _prefix(db, reference, count)
    start("verify")
    _sealed(db, saved, reference)


def _manual(db, start, saved, reference):
    start("new", 5, "insert")
    _prefix(db, reference, 4)
    start("stop", 5, "insert")
    _prefix(db, reference, 4)
    start("stop", 5, "commit")
    tip, rows = read_ledger(db)
    assert rows[:-1] == reference[1][:4] and tip.state == rows[-2].state
    assert json.loads(rows[-1].record)["reason"] == "operator_emergency_stop"
    pending = json.loads(tip.state)
    assert pending["pending"]["order"]["symbol"] == ETH
    assert pending["account"]["positions"][BTC]["quantity"] == "0.06"
    assert pending["account"]["positions"][ETH]["quantity"] == "0"
    start("verify")
    _sealed(db, saved, (tip, rows))


def _partial(db, start, saved, reference):
    start("new", 2, "insert")
    _prefix(db, reference, 1)
    start("resume", 2, "commit")
    _prefix(db, reference, 2)
    start("resume")
    assert read_ledger(db) == reference
    assert saved.replay(db, "verify") == saved.replay(db, "resume")
    assert read_ledger(db) == reference


def exercise_recovery(root, writer):
    """Apply the same 19 fault boundaries to a writer or the database server."""
    raw, _, segments = record()
    whole = _save(root / "whole", raw, segments, ORDERS, OPTIONS)
    baseline, (_, rows) = _reference(whole)
    check_reference(baseline, rows)
    cuts = {BTC: (TIMES[1], TIMES[7]), ETH: (TIMES[4], TIMES[8], TIMES[11])}
    same, _, split = record(cuts=cuts)
    assert same == raw and len(split) == 7
    saved = _save(root / "split", raw, split, ORDERS, OPTIONS)
    result, reference = _reference(saved)
    assert saved.pin != whole.pin and baseline == result and rows == reference[1]
    shared = _save(root / "partial", *partial_case(50, "12.01200000"))
    filled, partial_ledger = _reference(shared)
    assert json.loads(partial_ledger[1][1].record)["outcome"]["status"] == "partial"
    last = json.loads(partial_ledger[1][2].record)["outcome"]
    assert last["status"] == "filled" and last["prior_fx_consumption_usdt"] == "6.00600000"
    assert filled["state"]["account"]["cash_aud"] == "31.96398200"

    with writer("drawdown", saved) as (db, start):
        _drawdown(db, start, saved, reference, (raw, segments, whole))
    with writer("manual", saved) as (db, start):
        _manual(db, start, saved, reference)
    with writer("shared", shared) as (db, start):
        _partial(db, start, shared, partial_ledger)


def compare_process_recovery(root, database=None):
    """Compare independent processes to uninterrupted SQLite, also in Compose CI."""
    @contextmanager
    def writer(name, inputs):
        folder = root / name
        folder.mkdir()
        db = disposable_schema(database) if database is not None else _open(folder, None)
        namespace = db.get_execution_options().get("schema_translate_map", {}).get(None)
        try:
            yield db, partial(_start, inputs, folder, namespace)
        finally:
            db.dispose()

    exercise_recovery(root, writer)
    name = "postgresql" if database is not None else "sqlite"
    print(name, "process exits, split evidence, partial fill and permanent stops verified")
