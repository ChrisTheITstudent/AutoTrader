"""Abrupt exit and recovery of disposable, simulated SQLite ledgers only."""

import argparse
import json
import multiprocessing
import os
import sys
import tempfile
import time
from multiprocessing.process import BaseProcess
from pathlib import Path
from typing import Any, Literal

from sqlalchemy import event, select

from app.db import make_engine
from app.paper.history import Decision
from app.paper.ledger import checkpoint, entries, run
from scripts.paper_endurance import scenario
from scripts.paper_wall import reconcile

FAULT_EXIT = 73


def _writer(
    path: Path,
    data: list[bytes],
    orders: tuple[Decision, ...],
    stage: str,
    target: int,
    start: float | None,
) -> None:
    if multiprocessing.parent_process() is None:
        raise RuntimeError("Fault injection requires a dedicated child process")
    db = make_engine(f"sqlite:///{path.as_posix()}")

    def before(sequence: int) -> None:
        if start is not None:
            due = start + (sequence - 1) * 10
            time.sleep(max(0, due - time.monotonic()))
            if not 0 <= time.monotonic() - due < 10:
                raise RuntimeError("Missed paper slot")
        if stage == "between" and sequence == target:
            os._exit(FAULT_EXIT)

    def interrupt(conn: Any, cursor: Any, sql: str, params: Any, context: Any, many: bool) -> None:
        if sql.startswith("INSERT INTO paper_entries") and params[0] == target:
            if not conn.in_transaction():
                raise RuntimeError("Expected an open transaction")
            os._exit(FAULT_EXIT)

    if stage in ("before_cursor_execute", "after_cursor_execute"):
        event.listen(db, stage, interrupt)
    try:
        mode: Literal["new", "resume"] = "new" if stage == "before_cursor_execute" else "resume"
        run(db, data, orders, mode=mode, before_post=before)
        if stage != "finish":
            raise RuntimeError("Missing fault")
    finally:
        db.dispose()


def _inspect(path: Path, expected: int) -> None:
    if not path.is_file():
        raise RuntimeError("Missing disposable ledger")
    db = make_engine(f"sqlite:///{path.as_posix()}")
    try:
        with db.connect() as conn:
            if conn.exec_driver_sql("PRAGMA integrity_check").scalars().all() != ["ok"]:
                raise RuntimeError("SQLite integrity failure")
            current = conn.execute(select(checkpoint)).one()
            seq: list[int] = list(
                conn.scalars(select(entries.c.sequence).order_by(entries.c.sequence))
            )
            if current.sequence != expected or seq != list(range(1, expected + 1)):
                raise RuntimeError("Unexpected committed prefix")
    finally:
        db.dispose()


def _run_child(child: BaseProcess, timeout: float) -> int:
    """Reap our own writer before SQLite cleanup, including on user interruption."""
    try:
        child.start()
        child.join(timeout=timeout)
        code = child.exitcode
        if code is None:
            raise RuntimeError("Disposable worker timed out")
        return code
    finally:
        if child.is_alive():
            child.terminate()
            child.join(timeout=5)
        if child.is_alive():
            child.kill()
            child.join(timeout=5)
        if child.is_alive():
            raise RuntimeError("Could not stop disposable worker")
        child.close()


def exercise(*, paced: bool = False) -> dict[str, Any]:
    data, orders = scenario(1, paced=True)
    spawn = multiprocessing.get_context("spawn")
    prefixes = []
    with tempfile.TemporaryDirectory(prefix="paper-crash-") as tmp:
        path = Path(tmp) / "test.db"
        start = time.monotonic()
        for stage, target in (
            ("before_cursor_execute", 61),
            ("after_cursor_execute", 121),
            ("between", 151),
            ("finish", 181),
        ):
            child = spawn.Process(
                target=_writer,
                args=(path, data, orders, stage, target, start if paced else None),
            )
            deadline = start + (target - 1) * 10 + 60
            code = _run_child(child, max(0, deadline - time.monotonic()) if paced else 60)
            if code != (0 if stage == "finish" else FAULT_EXIT):
                raise RuntimeError("Unexpected worker exit")
            _inspect(path, target - 1)
            prefixes.append(target - 1)
            print(f"{stage} verified through {target - 1}", file=sys.stderr, flush=True)
        if paced:
            time.sleep(max(0, start + 1800 - time.monotonic()))
        db = make_engine(f"sqlite:///{path.as_posix()}")
        try:
            result = run(db, data, orders, mode="verify")
            with db.connect() as conn:
                reconcile(
                    [
                        json.loads(row.record)
                        for row in conn.execute(select(entries).order_by(entries.c.sequence))
                    ]
                )
        finally:
            db.dispose()
    elapsed = time.monotonic() - start
    if paced and not 1800 <= elapsed < 1860:
        raise RuntimeError("Unexpected exercise duration")
    return dict(paced=paced, elapsed_s=elapsed, prefixes=prefixes, result=result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--paced", action="store_true")
    print(json.dumps(exercise(paced=parser.parse_args().paced), indent=2))
