"""Dedicated offline SQL ledger. Restart by reproducing the committed prefix."""

import json
from dataclasses import asdict
from typing import Any, Literal

from sqlalchemy import Column, Engine, Integer, MetaData, Table, Text, insert, select, update

from app.paper.history import Decision, History, Portfolio, Position, encode, simulate
from app.paper.replay import Costs

DEFAULT_COSTS = Costs()
schema = MetaData()
checkpoint = Table(
    "paper_checkpoint",
    schema,
    Column("id", Integer, primary_key=True, autoincrement=False),
    Column("manifest", Text, nullable=False),
    Column("sequence", Integer, nullable=False),
    Column("balance", Text, nullable=False),
)
entries = Table(
    "paper_entries",
    schema,
    Column("sequence", Integer, primary_key=True, autoincrement=False),
    Column("record", Text, nullable=False),
)


def run(
    engine: Engine,
    segments: list[bytes],
    orders: tuple[Decision, ...],
    *,
    mode: Literal["new", "resume", "verify"],
    costs: Costs = DEFAULT_COSTS,
) -> dict[str, Any]:
    """Use a separate database per fixed input scenario. Never reset on resume."""
    if not orders or mode not in ("new", "resume", "verify"):
        raise ValueError("invalid plan or mode")
    history = History(segments)
    manifest = encode(
        dict(
            version=1,
            archives=history.digests,
            costs=asdict(costs),
            decisions=[asdict(o) for o in orders],
        )
    )
    initial = encode(asdict(Portfolio({s: Position() for s in history.books})))
    if mode == "new":
        schema.create_all(engine)
        with engine.begin() as db:
            if db.scalar(select(entries.c.sequence).limit(1)) is not None:
                raise ValueError("ledger already populated")
            db.execute(
                insert(checkpoint).values(id=1, manifest=manifest, sequence=0, balance=initial)
            )
    results = simulate(history, orders, costs)
    balance = initial
    filled = 0
    with engine.connect() as db:
        state = db.execute(select(checkpoint)).one()
        if state.id != 1 or state.manifest != manifest or not 0 <= state.sequence <= len(orders):
            raise ValueError("ledger input mismatch")
        count = 0
        for row in db.execute(select(entries).order_by(entries.c.sequence)):
            count += 1
            if count > state.sequence or row.sequence != count or row.record != next(results):
                raise ValueError("journal mismatch")
            event = json.loads(row.record)
            balance = encode(event["after"])
            filled += int(event["status"] == "filled")
        if count != state.sequence or balance != state.balance:
            raise ValueError("checkpoint mismatch")
    if mode == "verify" and count != len(orders):
        raise ValueError("incomplete ledger")
    for record in results:
        event = json.loads(record)
        after = encode(event["after"])
        with engine.begin() as db:
            changed = db.execute(
                update(checkpoint)
                .where(
                    checkpoint.c.id == 1,
                    checkpoint.c.sequence == count,
                    checkpoint.c.balance == balance,
                    checkpoint.c.manifest == manifest,
                )
                .values(sequence=count + 1, balance=after)
            )
            if changed.rowcount != 1:
                raise ValueError("concurrent ledger change")
            db.execute(insert(entries).values(sequence=count + 1, record=record))
        balance = after
        filled += int(event["status"] == "filled")
        count += 1
    return dict(
        decisions=count, filled=filled, rejected=count - filled, balance=json.loads(balance)
    )
