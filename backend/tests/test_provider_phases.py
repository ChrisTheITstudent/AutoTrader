"""Only temporary SQLite stores, event hooks and fixed phase markers."""

import sqlite3
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing
from functools import partial
from pathlib import Path
from threading import Event

import pytest
from sqlalchemy import URL, Engine, create_engine, event

from app.forward import provider_gate
from app.forward.provider_gate import ProviderBusy, ProviderGate, Store


@pytest.fixture
def stores(tmp_path: Path) -> Iterator[tuple[ProviderGate, Engine, Engine]]:
    gate = ProviderGate()
    with ExitStack() as stack:
        def engine(name: Store) -> Engine:
            path = tmp_path/(name+".db")
            db = create_engine(URL.create("sqlite", database=str(path)))
            stack.callback(db.dispose)
            with db.begin() as conn:
                conn.exec_driver_sql("CREATE TABLE samples (value TEXT)")
            event.listen(db, "checkout", partial(gate.checkout, store=name))
            event.listen(db, "checkin", gate.checkin)
            event.listen(db, "detach", gate.detach)
            gate.trace(db)
            return db

        yield gate, engine("market"), engine("depth")
        assert not gate._active and not gate._phases


def test_two_stores_use_oldest_loan_phase_and_admission_age(
    stores: tuple[ProviderGate, Engine, Engine], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    gate, market, depth = stores
    when = 100_000_000
    monkeypatch.setattr(provider_gate, "monotonic_ns", lambda: when)
    monkeypatch.setattr(provider_gate, "WAIT", 0)
    entered_commit, entered_execute = Event(), Event()
    event.listen(market, "commit", lambda *_: entered_commit.set())
    event.listen(depth, "before_cursor_execute", lambda *_: entered_execute.set())

    def insert(db: Engine) -> None:
        with db.begin() as conn:
            conn.exec_driver_sql("INSERT INTO samples VALUES (?)", ("private-parameter",))

    with (closing(sqlite3.connect(tmp_path/"market.db")) as reader,
          closing(sqlite3.connect(tmp_path/"depth.db")) as writer,
          ThreadPoolExecutor(2) as pool):
        # Delay the market commit with a reader and the depth insert with a writer.
        reader.execute("BEGIN")
        reader.execute("SELECT * FROM samples").fetchone()
        writer.execute("BEGIN IMMEDIATE")
        try:
            first = pool.submit(insert, market)
            assert entered_commit.wait(3)
            when = 500_000_000
            second = pool.submit(insert, depth)
            assert entered_execute.wait(3)
            when = 900_000_000
            with market.connect(), depth.connect(), pytest.raises(ProviderBusy) as failed:
                with gate.inspect():
                    pytest.fail("Inspection crossed pending writes")
            fault = failed.value.fault
            assert fault is not None and fault.reason == "drain_timeout"
            assert fault.market_active == fault.depth_active == 2
            assert fault.oldest_ms == fault.market_oldest_ms == 800
            assert fault.depth_oldest_ms == 400
            assert fault.market_phase == "commit" and fault.depth_phase == "execute"
            assert "INSERT" not in repr(fault) and "private" not in repr(fault)
        finally:
            reader.rollback()
            writer.rollback()
        first.result(timeout=5)
        second.result(timeout=5)
        for db in (reader, writer):
            assert db.execute("SELECT count(*) FROM samples").fetchone() == (1,)
            assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert gate.fault is fault


@pytest.mark.parametrize("phase", ["commit", "rollback", "other"])
def test_phase_marks_are_per_checkout_and_survive_cleanup(
    stores: tuple[ProviderGate, Engine, Engine], monkeypatch: pytest.MonkeyPatch, phase: str,
) -> None:
    gate, market, _ = stores
    monkeypatch.setattr(provider_gate, "WAIT", 0)

    def inspect(*_: object) -> None:
        with pytest.raises(ProviderBusy), gate.inspect():
            pytest.fail("Inspection crossed a loan")

    with market.connect() as db:
        db.exec_driver_sql("SELECT 1")
        db.commit()
    assert not gate._phases
    with market.connect() as db:
        db.exec_driver_sql("SELECT 2")
        if phase == "other":
            inspect()
        else:
            event.listen(market, phase, inspect)
            if phase == "commit":
                db.commit()
            else:
                db.rollback()
    assert gate.fault is not None and gate.fault.market_phase == phase
    assert gate.fault.depth_phase is None and gate.fault.depth_oldest_ms is None


def test_invalidated_connection_does_not_trigger_an_extra_checkout(
    stores: tuple[ProviderGate, Engine, Engine],
) -> None:
    gate, market, _ = stores
    seen: list[int] = []
    event.listen(market, "checkout", lambda *_: seen.append(1))
    with market.connect() as db:
        db.exec_driver_sql("SELECT 1")
        db.invalidate()
        db.rollback()
    assert seen == [1] and gate.fault is None
    with gate.inspect():
        assert not gate._active and not gate._phases
