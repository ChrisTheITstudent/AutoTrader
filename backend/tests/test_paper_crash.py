"""Run child processes using generated inputs and disposable SQLite storage only."""

import sqlite3

import pytest

from scripts import paper_crash


def test_abrupt_exit_before_and_after_insertion_and_between_transactions(tmp_path, monkeypatch):
    sentinel = tmp_path / "unused.db"
    monkeypatch.setenv("AUTOTRADER_DATABASE_URL", f"sqlite:///{sentinel.as_posix()}")
    result = paper_crash.exercise()
    assert result["paced"] is False
    assert result["prefixes"] == [60, 120, 150, 180]
    report = result["result"]
    assert report["decisions"] == report["filled"] == 180
    assert report["rejected"] == 0
    assert report["balance"]["cash_aud"] == "46.14029420"
    assert report["balance"]["realized_aud"] == "-3.85970580"
    assert not sentinel.exists()


def test_injector_cannot_exit_parent_or_create_ledger(tmp_path):
    path = tmp_path / "unwanted.db"
    with pytest.raises(RuntimeError, match="child process"):
        paper_crash._writer(path, [], (), "before_cursor_execute", 1, None)
    assert not path.exists()


def test_missing_ledger_is_never_created_by_inspection(tmp_path):
    path = tmp_path / "absent.db"
    with pytest.raises(RuntimeError, match="Missing"):
        paper_crash._inspect(path, 1)
    assert not path.exists()


@pytest.mark.parametrize(("sequence", "rows"), [(3, [1, 2]), (2, [1, 3]), (2, [1, 2, 3])])
def test_worker_exit_alone_cannot_prove_recovery(tmp_path, sequence, rows):
    path = tmp_path / "fixture.db"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE paper_checkpoint(id, manifest, sequence, balance)")
        db.execute("INSERT INTO paper_checkpoint VALUES (1, '', ?, '')", (sequence,))
        db.execute("CREATE TABLE paper_entries(sequence)")
        db.executemany("INSERT INTO paper_entries VALUES (?)", [(n,) for n in rows])
    db.close()
    with pytest.raises(RuntimeError, match="committed prefix"):
        paper_crash._inspect(path, 2)


@pytest.mark.parametrize("interrupt", [False, True])
def test_cleanup_reaps_only_the_spawned_writer_before_temporary_storage_is_removed(interrupt):
    actions = []

    class Writer:
        active = False
        exitcode = None

        def start(self):
            self.active = True
            actions.append("start")

        def join(self, timeout):
            actions.append(("join", timeout))
            if timeout == 60 and interrupt:
                raise KeyboardInterrupt

        def is_alive(self):
            return self.active

        def terminate(self):
            actions.append("terminate")

        def kill(self):
            self.active = False
            actions.append("kill")

        def close(self):
            assert not self.active
            actions.append("close")

    with pytest.raises(KeyboardInterrupt if interrupt else RuntimeError):
        paper_crash._run_child(Writer(), 60)
    assert actions == [
        "start", ("join", 60), "terminate", ("join", 5), "kill", ("join", 5), "close"
    ]
