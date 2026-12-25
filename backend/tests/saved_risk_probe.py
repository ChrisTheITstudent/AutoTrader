"""Compare uninterrupted and faulted ledgers from one saved synthetic recording."""

import argparse
import json
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from paper_sql_probe import _check_seal, _interrupt_write
from provider_rig import BTC, ETH, SYMBOLS, Rig, T
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.schema import CreateSchema

from app.config import Settings
from app.db import make_engine
from app.market_data.archive import capture
from app.paper.history import LimitDecision
from app.paper.venue import Limit
from app.risk import journal
from app.risk.engine import run
from app.risk.limits import next_boundary_ms
from app.risk.recording import Feeds, Recorder
from scripts import risk_evidence
from scripts.risk_demo import rules

MIDNIGHT = next_boundary_ms(T)
TIMES = tuple(MIDNIGHT + (i - 7) * 300 for i in range(13))
ORDERS = tuple(
    LimitDecision(f"request-{i}", symbol, "buy", "0.06", TIMES[i], Limit("100", "FOK"))
    for i, symbol in ((0, BTC), (2, ETH), (3, ETH), (7, BTC), (8, BTC))
)


def save_recording(revision):
    rig = Rig()
    try:
        rec = Recorder(Feeds(rig.candles, rig.reference, rig.aud, rig.depth))
        for i, t in enumerate(TIMES):
            rig.tick(t, ask={5: 90, 9: 160, 10: 160, 12: 210}.get(i, 100))
            if i == 10:
                rig.candles.prices.pop(BTC)
            rec.sample(t, orders_known=i != 2)
        segments = [
            capture(rig.db, symbol, start, end)
            for start, end in ((TIMES[0], MIDNIGHT), (MIDNIGHT, TIMES[-1] + 1))
            for symbol in SYMBOLS
        ]
        report = risk_evidence.save(
            "restart", rec.export(), segments, source="synthetic", revision=revision
        )
    finally:
        rig.close()
    assert report["comparison"]["status"] == "consistent"
    assert report["comparison"]["recorded_conditions"] == {
        "unknown_orders": 1, "no_aligned_trade": 1,
    }
    return report["manifest_sha256"]


def replay(db, pin, mode):
    raw, segments, report = risk_evidence.load_pair("restart", pin)
    assert report["comparison"]["status"] == "consistent"
    return run(
        db, segments, raw, ORDERS, mode=mode,
        rules={s: rules(s) for s in SYMBOLS}, fx_tick=Decimal("0.00001"),
    )


def read_ledger(db):
    db.dispose()
    with db.connect() as conn:
        tip = conn.execute(select(journal.checkpoint)).one()
        rows = conn.execute(select(journal.entries).order_by(journal.entries.c.sequence)).all()
    assert tip.sequence == len(rows) == rows[-1].sequence
    assert tip.state == rows[-1].state and tip.stopped == rows[-1].stopped
    return tip, rows


def check_reference(result, rows):
    assert result["status"] == "stopped" and result["sequence"] == len(rows) == 12
    events = [json.loads(r.record) for r in rows]
    states = [json.loads(r.state) for r in rows]
    assert [e["at_ms"] for e in events] == list(TIMES[:-1])  # Rebound ignored.
    assert states[0]["pending"]["debit"] == "9.01800900"
    assert states[0]["account"]["cash_aud"] == "50.00"
    assert states[0]["account"]["fees_aud"] == "0"
    assert events[2]["decision"]["status"] == "rejected"
    assert "unknown_orders" in events[2]["decision"]["reasons"]
    assert states[2]["account"] == states[1]["account"]
    assert states[3]["pending"]["debit"] == "9.01800900"
    assert all(events[i]["outcome"]["status"] == "filled" for i in (1, 4))
    account = states[4]["account"]
    assert account["cash_aud"] == "31.96398200"
    assert Decimal(account["fees_aud"]) == Decimal("0.036018")
    assert account["positions"] == {
        s: {"quantity": "0.06", "basis_aud": "9.01800900"} for s in SYMBOLS
    }
    assert all(s["account"] == account and s["pending"] is None for s in states[4:])
    assert events[5]["limits"]["equity"] == "48.11902456"
    assert all(e["limits"]["suspended"] for e in events[5:])
    for row in events[7:9]:
        assert row["boundary_equity"] is None and row["limits"]["boundary_missing"]
        assert row["decision"]["status"] == "rejected"
        assert "daily_suspension" in row["decision"]["reasons"]
    assert all(e["limits"]["peak"] == "60.68545394" for e in events[9:])
    assert events[10]["limits"]["equity"] is None
    assert events[11]["limits"]["equity"] == "49.91422876"
    assert events[11]["limits"]["stop_reason"] == "drawdown"


def check_recovery(db, pin, reference, result):
    tip, rows = reference
    # Check the committed prefix before each retry, including a lost seal reply.
    faults = (
        (2, False), (5, True), (6, True), (8, False), (8, True),
        (10, True), (11, True), (12, False), (12, True),
    )
    for index, (sequence, committed) in enumerate(faults):
        mode = "resume" if index else "new"
        _interrupt_write(
            db, lambda mode=mode: replay(db, pin, mode), sequence, after_commit=committed,
        )
        current, prefix = read_ledger(db)
        assert current.manifest == tip.manifest and current.initial == tip.initial
        assert prefix == rows[:sequence if committed else sequence - 1]
    assert read_ledger(db) == reference
    assert replay(db, pin, "verify") == result
    try:
        replay(db, pin, "resume")
    except journal.JournalStopped:
        pass
    else:
        raise AssertionError("resumed a permanent drawdown stop")
    assert read_ledger(db) == reference
    print(db.dialect.name, "saved replay matched all 12 rows through 9 write faults and drawdown")


def check_manual_stop(db, pin, reference):
    def again(mode):
        return replay(db, pin, mode)

    # Roll back the second buy. Lose the reply when the operator seals its reservation.
    _interrupt_write(db, lambda: again("new"), 5, after_commit=False)
    before, rows = read_ledger(db)
    assert rows == reference[1][:4]
    _interrupt_write(db, lambda: journal.emergency_stop(db), 5, after_commit=True)
    state = _check_seal(db, again, 5)
    assert state == json.loads(before.state) and state["pending"]["order"]["symbol"] == ETH
    assert state["account"]["cash_aud"] == "40.98199100"
    assert state["account"]["positions"][BTC]["quantity"] == "0.06"
    stopped, sealed = read_ledger(db)
    assert sealed[:-1] == rows and stopped.state == before.state
    print(db.dialect.name, "saved replay retained BTC and the sealed ETH reservation")
    return stopped, sealed


def disposable_schema(database: Engine) -> Engine:
    namespace = "saved_risk_ci_" + uuid4().hex
    with database.begin() as connection:
        connection.execute(CreateSchema(namespace))
    return database.execution_options(schema_translate_map={None: namespace})


def compare_ledgers(root, revision, database=None):
    with patch.object(risk_evidence, "DATA_DIR", root / "inputs"):
        pin = save_recording(revision)
        baseline = make_engine(f"sqlite:///{root / 'baseline.db'}")
        try:
            result = replay(baseline, pin, "new")
            reference = read_ledger(baseline)
            check_reference(result, reference[1])
            assert replay(baseline, pin, "verify") == result
        finally:
            baseline.dispose()
        recovery = make_engine(f"sqlite:///{root / 'recovery.db'}")
        manual = make_engine(f"sqlite:///{root / 'manual.db'}")
        try:
            check_recovery(recovery, pin, reference, result)
            sealed = check_manual_stop(manual, pin, reference)
        finally:
            recovery.dispose()
            manual.dispose()
        if database is not None:
            check_recovery(disposable_schema(database), pin, reference, result)
            assert check_manual_stop(disposable_schema(database), pin, reference) == sealed
            print("postgresql saved risk checkpoints and journals matched SQLite")


def compose_database():
    """Check the disposable test target again in each new process before connecting."""
    settings = Settings()
    database = make_engine(settings.database_url)
    if (
        not __debug__ or database.dialect.name != "postgresql"
        or database.url.host != "db" or database.url.database != "autotrader"
        or settings.starting_capital_aud != 50
        or any(v for k, v in settings.model_dump().items() if k.endswith("_enabled"))
    ):
        database.dispose()
        raise RuntimeError("expected isolated Compose CI with feeds off and assertions on")
    return database


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--disposable-compose", required=True, metavar="REVISION")
    args = parser.parse_args()
    database = compose_database()
    try:
        from process_recovery_probe import compare_process_recovery
        from publication_probe import compare_publications

        with TemporaryDirectory() as tmp:
            compare_ledgers(Path(tmp), args.disposable_compose, database)
            compare_publications(Path(tmp), database)
            compare_process_recovery(Path(tmp), database)
    finally:
        database.dispose()
