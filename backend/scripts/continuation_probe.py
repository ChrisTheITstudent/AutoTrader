"""One native sharing and transaction check using only new, disposable databases."""

import ctypes
import os
import secrets
import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing
from pathlib import Path
from threading import Event

from sqlalchemy import URL, create_engine

from scripts import windows_forward as host
from scripts.forward_paper import _bind_providers
from scripts.windows_ancestry import hold_file
from scripts.windows_forward import _plain, _require
from scripts.windows_observer import _profile

_NAMES = ("market.db", "depth.db")


def _sharing(path: Path) -> None:
    if sys.platform != "win32":
        raise ValueError("Windows required")
    from ctypes import wintypes as w

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = (w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE)
    create.restype = w.HANDLE
    # Request write and rename rights separately. Never write, rename or replace.
    for access in (0x40000000, 0x00010000):
        handle = create(str(path), access, 7, None, 3, 0x00200000, None)
        if handle != w.HANDLE(-1).value:
            if handle is not None:
                kernel.CloseHandle(w.HANDLE(handle))
            raise ValueError("unexpected sharing")
        _require(ctypes.get_last_error() == 32)  # ERROR_SHARING_VIOLATION


def _transactions(root: Path, original: os.stat_result) -> None:
    with ExitStack() as cleanup:
        engines = []
        for name in _NAMES:
            engine = create_engine(URL.create("sqlite", database=str(root/name)),
                                   connect_args={"timeout": 0})
            cleanup.callback(engine.dispose)
            with engine.begin() as db:
                db.exec_driver_sql("CREATE TABLE probe(n INTEGER)")
            engines.append(engine)
        gate = _bind_providers(*engines)
        started = Event()

        def inspect() -> None:
            with ExitStack() as scope:
                # Signal under the condition. The writer cannot take it until the
                # gate is waiting for the two loans. Never sleep to guess timing.
                with gate._condition:
                    started.set()
                    scope.enter_context(gate.inspect())
                gate.verify(root)
                _require(host._files(root, live_root=original) == set(_NAMES))

        with ThreadPoolExecutor(1) as worker:
            with engines[0].begin() as commit, engines[1].connect() as rollback:
                for connection in (commit, rollback):
                    connection.exec_driver_sql("INSERT INTO probe VALUES (1)")
                with gate._condition:
                    _require(len(gate._active) == 2)
                task = worker.submit(inspect)
                _require(started.wait(3))
                with gate._condition:
                    _require(gate._inspecting and len(gate._active) == 2)
            task.result(timeout=3)


def verify_platform(base: Path) -> None:
    """Abort before claiming a continuation on any sharing or inspection failure."""
    _require(base == _profile())
    root = base/("M13-Probe-"+secrets.token_hex(16))
    root.mkdir()
    original = _plain(root, directory=True)
    owned: dict[Path, os.stat_result] = {}
    try:
        for name in _NAMES:
            path = root/name
            with path.open("xb") as stream:
                owned[path] = os.fstat(stream.fileno())
        _transactions(root, original)
        for name, count in zip(_NAMES, (1, 0), strict=True):
            path = root/name
            _require(os.path.samestat(owned[path], _plain(path)))
            with hold_file(path):
                _sharing(path)
                with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True, timeout=0)) as db:
                    db.execute("PRAGMA query_only=ON")
                    db.execute("PRAGMA trusted_schema=OFF")
                    _require(db.execute("SELECT count(*) FROM probe").fetchone() == (count,))
                    _require(db.execute("PRAGMA integrity_check(1)").fetchall() == [("ok",)])
    finally:
        # Do not recurse into or remove anything we did not create.
        _require(os.path.samestat(original, _plain(root, directory=True)))
        for path, before in owned.items():
            _require(os.path.samestat(before, _plain(path)))
            path.unlink()
        root.rmdir()
