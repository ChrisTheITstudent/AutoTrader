"""Local synthetic lifecycle evidence, with no feed or trading application running."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text

from app import audit
from app.audit import AuditIntegrityError, checkpoint
from app.db import Base, make_engine, recent_events, record_event, record_startup


@pytest.fixture
def journal(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'practice.db'}")
    Base.metadata.create_all(engine)
    try:
        record_startup(engine)
        record_event(engine, "synthetic.checked", {"n": 2, "costs": ["1.00", "0.50"]})
        record_event(engine, "synthetic.stopped", {"n": 3})
        yield engine
    finally:
        engine.dispose()


def test_verified_pagination_and_fresh_engine(journal, tmp_path):
    saved = checkpoint(journal)
    assert saved.count == 3 and len(saved.identity) == 32 and len(saved.digest) == 64
    readonly = make_engine(f"sqlite:///file:{tmp_path / 'practice.db'}?mode=ro&uri=true")
    try:
        assert checkpoint(readonly, saved) == saved
        assert recent_events(readonly, 2) == recent_events(journal, 3)[:2]
        with pytest.raises(AuditIntegrityError):
            record_startup(readonly)
        for wrong in [
            replace(saved, count=1), replace(saved, identity="0" * 32),
            replace(saved, digest="0" * 64),
        ]:
            with pytest.raises(AuditIntegrityError):
                checkpoint(readonly, wrong)
        assert checkpoint(readonly, saved) == saved
    finally:
        readonly.dispose()


@pytest.mark.parametrize("change", [
    "UPDATE audit_events SET occurred_at = '2026-01-01 12:05:00' WHERE id = 1",
    "UPDATE audit_events SET occurred_at = 'invalid' WHERE id = 1",
    "UPDATE audit_events SET event_type = 'other' WHERE id = 1",
    "UPDATE audit_events SET details = '{}' WHERE id = 2",
    """UPDATE audit_events SET details = '{"n":2,"n":3}' WHERE id = 3""",
    "UPDATE audit_events SET details = 'invalid' WHERE id = 3",
    "UPDATE audit_events SET details = details || char(0) || 'invalid' WHERE id = 3",
    "UPDATE audit_events SET details = zeroblob(10000) WHERE id = 3",
    "UPDATE audit_events SET id = 4 WHERE id = 1",
    "DELETE FROM audit_events WHERE id = 2",
    "DELETE FROM audit_events WHERE id = 3",
    "DELETE FROM audit_seals WHERE event_id = 3",
    "INSERT INTO audit_seals SELECT 42, digest FROM audit_seals WHERE event_id = 1",
    "UPDATE audit_seals SET digest = 'changed' WHERE event_id = 2",
    "DELETE FROM audit_head",
    "UPDATE audit_head SET identity = 'changed'",
    "UPDATE audit_head SET count = 1",
    "UPDATE audit_head SET digest = 'changed'",
])
def test_invalid_history_withholds_even_a_good_tail_and_blocks_writes(journal, change):
    with journal.begin() as connection:
        connection.exec_driver_sql(change)
    for operation in (checkpoint, lambda e: recent_events(e, 1), record_startup):
        with pytest.raises(AuditIntegrityError, match="inconsistent"):
            operation(journal)


def test_joint_rollback_requires_an_independent_checkpoint(journal):
    original = checkpoint(journal)
    record_event(journal, "synthetic.suspended", {"n": 4})
    trusted = checkpoint(journal)
    with journal.begin() as connection:
        connection.exec_driver_sql("DELETE FROM audit_events WHERE id = 4")
        connection.exec_driver_sql("DELETE FROM audit_seals WHERE event_id = 4")
        connection.execute(text("UPDATE audit_head SET count = 3, digest = :old"),
                           {"old": original.digest})
    with pytest.raises(AuditIntegrityError):
        record_startup(journal)
    other = make_engine(str(journal.url))
    try:
        with pytest.raises(AuditIntegrityError):
            checkpoint(other, trusted)
        # The DB alone can attest only to internal consistency. A valid replacement
        # suffix must still fail against the original running engine's remembered prefix.
        assert checkpoint(other) == original
        record_event(other, "synthetic.other", {"n": 4})
        record_startup(other)
        with pytest.raises(AuditIntegrityError):
            checkpoint(journal)
    finally:
        other.dispose()


def test_seal_failure_rolls_back_new_event_and_witness(journal):
    saved = checkpoint(journal)
    with journal.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TRIGGER interrupt BEFORE INSERT ON audit_seals "
            "BEGIN SELECT RAISE(ABORT, 'synthetic failure'); END"
        )
    with pytest.raises(AuditIntegrityError):
        record_startup(journal)
    assert checkpoint(journal, saved) == saved
    with journal.begin() as connection:
        connection.exec_driver_sql("DROP TRIGGER interrupt")
    record_startup(journal)
    assert checkpoint(journal).count == 4


def test_concurrent_connections_preserve_all_events(journal):
    other = make_engine(str(journal.url))

    def write(i):
        engine = (journal, other)[i % 2]
        record_event(engine, "synthetic.concurrent", {"i": i})
        checkpoint(engine)

    try:
        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(write, range(24)))
        final = checkpoint(other)
        assert checkpoint(journal, final) == final
        assert final.count == 27
        assert sorted(e["details"]["i"] for e in recent_events(journal, 24)) == list(range(24))
    finally:
        other.dispose()


@pytest.mark.parametrize("invalid", [
    {"inner": [{"access_token": "sensitive"}]},
    {"Api-Key": "sensitive"},
    {"password": "sensitive"},
    {"delay": float("nan")},
    {"oversize": "x" * audit.MAX_DETAILS},
])
def test_refuse_sensitive_or_unbounded_fields_without_echo(journal, invalid):
    before = checkpoint(journal)
    with pytest.raises(AuditIntegrityError) as err:
        record_event(journal, "synthetic.invalid", invalid)
    assert "sensitive" not in str(err.value)
    assert checkpoint(journal, before) == before


def test_capacity_refusal_never_evicts_records(journal, monkeypatch):
    saved = checkpoint(journal)
    monkeypatch.setattr(audit, "MAX_EVENTS", saved.count)
    with pytest.raises(AuditIntegrityError):
        record_startup(journal)
    assert checkpoint(journal) == saved and len(recent_events(journal, 3)) == 3


def test_upgrade_preserves_unsealed_legacy_rows_without_attesting_them(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'legacy.db'}"
    monkeypatch.setenv("AUTOTRADER_DATABASE_URL", url)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    command.upgrade(config, "0008_aud_venue_trades")
    engine = make_engine(url)
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "INSERT INTO audit_events VALUES (1,'2026-01-01 12:00:00','legacy','{}')"
            )
        command.upgrade(config, "head")
        with pytest.raises(AuditIntegrityError):
            record_startup(engine)
        with engine.connect() as connection:
            assert connection.exec_driver_sql("SELECT event_type FROM audit_events").all() == [
                ("legacy",)
            ]
            assert connection.exec_driver_sql("SELECT * FROM audit_seals").all() == []
    finally:
        engine.dispose()
