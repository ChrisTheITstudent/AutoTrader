"""Exercise the two local SQLite pools without public workers or a Windows session."""

import asyncio
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing
from threading import Event

import pytest
from sqlalchemy import URL, create_engine

from app.forward import provider_gate
from app.forward.provider_gate import JournalPresent, ProviderBusy, ProviderGate
from scripts.forward_paper import _bind_providers


@pytest.fixture
def stores(tmp_path):
    with ExitStack() as stack:
        engines = []
        for name in ("market.db", "depth.db"):
            engine = create_engine(URL.create("sqlite", database=str(tmp_path/name)))
            stack.callback(engine.dispose)
            with engine.begin() as db:
                db.exec_driver_sql("CREATE TABLE samples (id INTEGER PRIMARY KEY)")
            engines.append(engine)
        yield _bind_providers(*engines), *engines


def waiting(gate, monkeypatch):
    # Synchronise on the wait itself so no test depends on scheduler speed.
    entered = Event()
    wait = gate._condition.wait

    def signal(timeout=None):
        entered.set()
        return wait(timeout)

    monkeypatch.setattr(provider_gate, "WAIT", 5)
    monkeypatch.setattr(gate._condition, "wait", signal)
    return entered


def test_inspection_drains_both_pools_through_commit_and_rollback(stores, tmp_path, monkeypatch):
    gate, market, depth = stores
    blocked = waiting(gate, monkeypatch)

    def inspect():
        with gate.inspect():
            gate.verify(tmp_path)
            assert not list(tmp_path.glob("*-journal"))

    with ThreadPoolExecutor(1) as pool:
        with market.begin() as first, depth.connect() as second:
            for db in (first, second):
                db.exec_driver_sql("INSERT INTO samples DEFAULT VALUES")
            assert len(list(tmp_path.glob("*-journal"))) == 2
            future = pool.submit(inspect)
            assert blocked.wait(3)
            assert not future.done()
        future.result(timeout=5)
    for engine, count in ((market, 1), (depth, 0)):
        with engine.connect() as db:
            assert db.exec_driver_sql("SELECT count(*) FROM samples").scalar() == count


@pytest.mark.parametrize("index", [1, 2])
@pytest.mark.parametrize("fault", [False, True])
def test_checkout_requires_a_successful_inspection(stores, index, monkeypatch, fault, tmp_path):
    gate = stores[0]
    blocked = waiting(gate, monkeypatch)

    def write():
        with stores[index].begin() as db:
            db.exec_driver_sql("INSERT INTO samples DEFAULT VALUES")

    with ThreadPoolExecutor(1) as pool:
        try:
            with gate.inspect():
                job = pool.submit(write)
                assert blocked.wait(3)
                assert not job.done()
                if fault:
                    (tmp_path/"depth.db-journal").touch()
                gate.verify(tmp_path)
        except JournalPresent:
            assert fault
            with pytest.raises(ProviderBusy):
                job.result(timeout=5)
            assert (tmp_path/"depth.db-journal").exists()
        else:
            assert not fault
            job.result(timeout=5)


@pytest.mark.parametrize("index", [1, 2])
def test_cancelled_awaiter_does_not_release_running_writer(stores, index, tmp_path, monkeypatch):
    gate = stores[0]
    entered, release = Event(), Event()
    monkeypatch.setattr(provider_gate, "WAIT", .01)

    def write():
        with stores[index].begin() as db:
            db.exec_driver_sql("INSERT INTO samples DEFAULT VALUES")
            entered.set()
            assert release.wait(5)

    async def cancel():
        task = asyncio.create_task(asyncio.to_thread(write))
        try:
            assert await asyncio.to_thread(entered.wait, 3)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            with pytest.raises(ProviderBusy), gate.inspect():
                pytest.fail("A cancelled awaiter still owns a database transaction")
        finally:
            release.set()

    asyncio.run(cancel())
    with pytest.raises(ProviderBusy), gate.inspect():
        pytest.fail("The timed-out gate must remain closed after the worker returns")
    path = tmp_path/("market.db" if index == 1 else "depth.db")
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)) as db:
        assert db.execute("SELECT count(*) FROM samples").fetchone() == (1,)


def test_invalidated_handle_returns_only_its_own_record(stores, monkeypatch):
    gate, market, depth = stores
    blocked = waiting(gate, monkeypatch)

    def inspect():
        with gate.inspect():
            pass

    with ThreadPoolExecutor(1) as pool:
        with market.connect(), depth.connect() as db:
            db.invalidate()
            future = pool.submit(inspect)
            assert blocked.wait(3)
        future.result(timeout=5)


def test_checkout_timeout_invalidates_the_in_progress_inspection(stores, monkeypatch):
    gate, market, _ = stores
    monkeypatch.setattr(provider_gate, "WAIT", .01)
    with pytest.raises(ProviderBusy), gate.inspect():
        with pytest.raises(ProviderBusy), market.connect():
            pytest.fail("Checkout must not overlap the scan")


@pytest.mark.parametrize("fault", ["detach", "unmatched", "duplicate"])
def test_unaccounted_connection_fails_future_inspections(stores, fault):
    gate, market, _ = stores
    if fault == "detach":
        with market.connect() as db:
            db.detach()
    elif fault == "duplicate":
        record = object()
        gate.checkout(None, record, None)
        with pytest.raises(ProviderBusy):
            gate.checkout(None, record, None)
        gate.checkin(None, record)
    else:
        gate.checkin(None, object())
    for _ in range(2):
        with pytest.raises(ProviderBusy), gate.inspect():
            pytest.fail("A bookkeeping fault must remain latched")


@pytest.mark.parametrize("name", ["market.db-journal", "depth.db-journal"])
def test_idle_journals_are_never_adopted_or_removed(tmp_path, name):
    gate = ProviderGate()
    path = tmp_path/name
    with gate.inspect():
        gate.verify(tmp_path)
    path.write_bytes(b"evidence")
    with pytest.raises(JournalPresent), gate.inspect():
        gate.verify(tmp_path)
    assert path.read_bytes() == b"evidence"


def test_unreadable_journal_is_not_an_absent_journal(tmp_path, monkeypatch):
    gate = ProviderGate()
    original = type(tmp_path).lstat

    def denied(path):
        if path == tmp_path/"depth.db-journal":
            raise PermissionError
        return original(path)

    monkeypatch.setattr(type(tmp_path), "lstat", denied)
    with pytest.raises(PermissionError), gate.inspect():
        gate.verify(tmp_path)
