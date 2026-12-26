"""Exercise real PostgreSQL crash recovery on a fresh, private, socket-only cluster."""

import os
import subprocess
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import psycopg
import pytest
from process_recovery_probe import exercise_recovery
from saved_risk_probe import disposable_schema
from sqlalchemy import event

from app.config import Settings
from app.db import make_engine
from app.risk import journal


def _binaries():
    # Use only system installations. Never target the configured application server.
    for version in (17, 18, 16, 15, 14):
        path = Path(f"/usr/lib/postgresql/{version}/bin")
        if all((path / name).is_file() for name in ("initdb", "pg_ctl", "pg_checksums")):
            return path
    if os.getenv("GITHUB_ACTIONS") == "true":
        pytest.fail("PostgreSQL server binaries are required for recovery CI")
    pytest.skip("no local PostgreSQL test binaries")


class Cluster:
    """No connection string, data directory or target process from the caller."""

    def __init__(self, binaries, root):
        self.bin = binaries
        self.data = root / "data"
        self.log = root / "server.log"
        self.restarts = 0
        self.running = False
        self.command("initdb", "--no-locale", "--encoding=UTF8", "--data-checksums",
                     "--auth-local=peer", "--auth-host=reject")
        with (self.data / "postgresql.conf").open("a") as conf:
            conf.write(f"\nlisten_addresses = ''\nunix_socket_directories = '{root}'\n")
            conf.write("unix_socket_permissions = 0700\nshared_buffers = '16MB'\n")
        self.engine = make_engine(f"postgresql+psycopg:///postgres?host={root}&port=5432")

    def command(self, tool, *args):
        return subprocess.run(
            [self.bin / tool, "-D", self.data, *args], check=True, timeout=45,
            env={"LC_ALL": "C", "PATH": "/usr/bin:/bin"}, stdout=subprocess.PIPE, text=True,
        )

    def start(self):
        offset = self.log.stat().st_size if self.log.exists() else 0
        self.command("pg_ctl", "-w", "-t", "30", "-l", self.log, "start")
        self.running = True
        with self.engine.connect() as conn:
            row = conn.exec_driver_sql(
                "SELECT pg_postmaster_start_time(), system_identifier, "
                "current_setting('data_directory'), current_setting('listen_addresses'), "
                "current_setting('fsync'), current_setting('synchronous_commit'), "
                "current_setting('full_page_writes'), current_setting('data_checksums'), "
                "pg_is_in_recovery() FROM pg_control_system()"
            ).one()
        assert row[2:] == (str(self.data), "", "on", "on", "on", "on", False)
        if self.restarts:
            assert row[0] > self.started and row[1] == self.identity
            assert b"automatic recovery in progress" in self.log.read_bytes()[offset:]
        self.started, self.identity = row[:2]

    def stop(self, mode):
        self.command("pg_ctl", "-w", "-t", "30", "-m", mode, "stop")
        self.running = False
        self.engine.dispose()
        if mode == "immediate":
            self.restarts += 1


class LostReply(Exception):
    """The application never sees a successful transaction result."""


def _run(cluster, db, saved, mode, sequence=-1, phase=None):
    def action():
        if mode == "stop":
            return journal.emergency_stop(db)
        return saved.replay(db, mode)

    if phase is None:
        return action()

    armed = False
    commit = db.dialect.do_commit

    def crash(connection):
        # Immediate shutdown skips a clean checkpoint. Stop only our own test server.
        cluster.stop("immediate")
        # Confirm the real connection was lost. Prevent an attempted rollback
        # on that dead connection from obscuring the injected interruption.
        with pytest.raises(psycopg.OperationalError):
            connection.driver_connection.execute("SELECT 1")
        connection.invalidate()
        raise LostReply

    def after_sql(conn, cursor, statement, params, ctx, many):
        nonlocal armed
        if phase == "schema" and ctx.isddl:
            crash(conn.connection)
        if not (ctx.isinsert or ctx.isupdate):
            return
        if ctx.compiled_parameters[0].get("sequence") != sequence:
            return
        if (phase == "update" and ctx.isupdate) or (phase == "insert" and ctx.isinsert):
            crash(conn.connection)
        if phase == "commit" and ctx.isinsert:
            armed = True

    def after_commit(connection):
        commit(connection)
        if armed:
            crash(connection)

    before = cluster.restarts
    event.listen(db, "after_cursor_execute", after_sql)
    try:
        with patch.object(db.dialect, "do_commit", after_commit):
            with pytest.raises(LostReply):
                action()
    finally:
        event.remove(db, "after_cursor_execute", after_sql)
        db.dispose()
    assert not cluster.running and cluster.restarts == before + 1
    cluster.start()


def test_private_server_replays_wal_after_immediate_shutdown(tmp_path, monkeypatch, capsys):
    binaries = _binaries()
    settings = Settings()
    assert __debug__ and settings.starting_capital_aud == 50 and settings.mode == "paper"
    assert not any(v for k, v in settings.model_dump().items() if k.endswith("_enabled"))
    # Do not inherit libpq routing, service, credentials or recovery settings.
    for key in tuple(os.environ):
        if key.startswith("PG"):
            monkeypatch.delenv(key)
    with TemporaryDirectory(prefix="m4-", dir="/tmp") as directory:
        cluster = Cluster(binaries, Path(directory))

        @contextmanager
        def writer(name, saved):
            db = disposable_schema(cluster.engine)
            try:
                yield db, partial(_run, cluster, db, saved)
            finally:
                db.dispose()

        try:
            cluster.start()
            exercise_recovery(tmp_path, writer)
            assert cluster.restarts == 19
        finally:
            if cluster.running or (cluster.data / "postmaster.pid").is_file():
                cluster.stop("fast")
        cluster.command("pg_checksums", "--check")
        with capsys.disabled():
            print(f"\nPostgreSQL {binaries.parent.name} verified 19 server crashes, "
                  "WAL recovery, committed prefixes, permanent stops and checksums")
