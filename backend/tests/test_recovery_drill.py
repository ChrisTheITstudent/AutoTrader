"""Fresh-file recovery only. All fixtures are built from synthetic inputs."""

import shutil
import socket
import sqlite3
from contextlib import closing
from dataclasses import replace

import pytest

from app.audit import AuditIntegrityError
from scripts import recovery_drill as drill

EXPECTED = dict(
    scope="m11_synthetic_recovery", status="verified", initial_aud="50.00",
    databases=3, archives=2, audit_events=2, paper_decisions=1, risk_events=5,
    resume_refusals=2, cash_aud="40.98199100", btc_quantity="0.06",
)


@pytest.fixture(scope="module")
def snapshot(tmp_path_factory):
    root = tmp_path_factory.mktemp("synthetic")
    source, backup = root / "source", root / "backup"
    receipt = drill._snapshot(source, backup)
    # No restore may depend on the original store still being there.
    source.rename(root / "unavailable")
    return backup, receipt


def test_self_contained_no_network_or_configured_database(monkeypatch, tmp_path):
    def blocked(*args):
        raise AssertionError("unexpected network access")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket, "getaddrinfo", blocked)
    monkeypatch.setenv("AUTOTRADER_DATABASE_URL", f"sqlite:///{tmp_path / 'unused.db'}")
    monkeypatch.setenv("AUTOTRADER_MARKET_DATA_ENABLED", "true")
    monkeypatch.chdir(tmp_path)
    assert drill.run() == EXPECTED
    assert not list(tmp_path.iterdir())


def test_reopen_sealed_wal_databases_without_replaying_a_fill(snapshot, tmp_path):
    backup, receipt = snapshot
    target = tmp_path / "restored #1"
    assert drill._restore(backup, target, receipt) == EXPECTED
    assert drill._verify(target, receipt) == EXPECTED
    assert drill._read(target) == drill._read(backup)
    for name in drill._DATABASES:
        uri = (target / name).as_uri() + "?mode=ro&immutable=1"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            if name == "risk.db":
                row = db.execute("SELECT sequence, stopped, record FROM risk_entries "
                                 "ORDER BY sequence DESC LIMIT 1").fetchone()
                assert row[:2] == (5, 1) and '"aborted":"exit"' in row[2]
            elif name == "paper.db":
                assert db.execute("SELECT count(*) FROM paper_entries").fetchone() == (1,)
            else:
                assert db.execute("SELECT count(*) FROM audit_events").fetchone() == (2,)


@pytest.mark.parametrize("damage", [
    "missing", "bit_flip", "truncated", "swap", "sidecar", "oversize", "directory",
])
def test_refuse_damaged_or_mixed_files_before_creating_target(snapshot, tmp_path, damage):
    backup, receipt = snapshot
    files = shutil.copytree(backup, tmp_path / "input")
    target = tmp_path / "destination"
    if damage == "missing":
        (files / "eth.archive").unlink()
    elif damage == "bit_flip":
        path = files / "audit.db"
        data = path.read_bytes()
        path.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
    elif damage == "truncated":
        (files / "risk.db").write_bytes(b"SQLite")
    elif damage == "swap":
        shutil.copyfile(files / "btc.archive", files / "eth.archive")
    elif damage == "sidecar":
        (files / "risk.db-wal").touch()
    elif damage == "oversize":
        with (files / "paper.db").open("wb") as stream:
            stream.truncate(drill._MAX_BYTES + 1)
    else:
        (files / "btc.archive").unlink()
        (files / "btc.archive").mkdir()
    with pytest.raises(ValueError, match="verification failed"):
        drill._restore(files, target, receipt)
    assert not target.exists()


def test_old_audit_checkpoint_rejected_even_for_intact_database(tmp_path, monkeypatch):
    points = []
    startup = drill.record_startup

    def capture_point(db):
        startup(db)
        points.append(drill.checkpoint(db))

    monkeypatch.setattr(drill, "record_startup", capture_point)
    backup = tmp_path / "backup"
    receipt = drill._snapshot(tmp_path / "source", backup)
    assert points[0].count == 1 and points[1] == receipt.audit
    with pytest.raises(AuditIntegrityError):
        drill._restore(backup, tmp_path / "old", replace(receipt, audit=points[0]))


@pytest.mark.parametrize("name,mutation", [
    ("paper.db", "DELETE FROM paper_entries"),
    ("risk.db", "UPDATE risk_checkpoint SET stopped=0"),
])
def test_integrity_check_and_file_hash_alone_are_insufficient(snapshot, tmp_path, name, mutation):
    backup, receipt = snapshot
    files = shutil.copytree(backup, tmp_path / "changed")
    with closing(sqlite3.connect(files / name)) as db:
        db.execute(mutation)
        db.commit()
        altered = drill._contents(db)
    hashes = drill._digests(drill._read(files))
    with pytest.raises(ValueError, match="verification failed"):
        drill._restore(files, tmp_path / "bad-tail", replace(receipt, files=hashes))
    # Even if both sets of checksums are replaced, the original replay must fail.
    contents = list(receipt.contents)
    contents[drill._DATABASES.index(name)] = altered
    with pytest.raises(ValueError, match="mismatch"):
        drill._restore(files, tmp_path / "bad-stop",
                       replace(receipt, files=hashes, contents=tuple(contents)))


def test_never_overwrite_source_or_existing_directory(snapshot, tmp_path):
    backup, receipt = snapshot
    target = tmp_path / "existing"
    target.mkdir()
    (target / "risk.db").write_bytes(b"preserve")
    for destination in (target, backup):
        with pytest.raises(FileExistsError):
            drill._restore(backup, destination, receipt)
    assert (target / "risk.db").read_bytes() == b"preserve"
    assert drill._digests(drill._read(backup)) == receipt.files


def test_interrupted_restore_requires_fresh_destination(snapshot, tmp_path, monkeypatch):
    backup, receipt = snapshot
    target = tmp_path / "partial"
    write = drill._write

    def interrupted(path, data):
        if path.name == "risk.db":
            raise OSError("synthetic write failure")
        write(path, data)

    with monkeypatch.context() as patch:
        patch.setattr(drill, "_write", interrupted)
        with pytest.raises(OSError, match="synthetic write failure"):
            drill._restore(backup, target, receipt)
    assert {p.name for p in target.iterdir()} == {"paper.db"}
    with pytest.raises(ValueError, match="verification failed"):
        drill._verify(target, receipt)
    with pytest.raises(FileExistsError):
        drill._restore(backup, target, receipt)
    assert drill._restore(backup, tmp_path / "retry", receipt) == EXPECTED


def test_locked_destination_refuses_backup_without_retries(tmp_path, monkeypatch):
    backup = tmp_path / "busy"
    write = drill._write
    with closing(sqlite3.connect(":memory:")) as blocker:
        def lock(path, data):
            write(path, data)
            if path == backup / "paper.db":
                blocker.execute("ATTACH DATABASE ? AS busy", (str(path),))
                blocker.execute("BEGIN EXCLUSIVE")

        monkeypatch.setattr(drill, "_write", lock)
        with pytest.raises(ValueError, match="backup interrupted"):
            drill._snapshot(tmp_path / "source", backup)
    assert not (backup / "risk.db").exists()
