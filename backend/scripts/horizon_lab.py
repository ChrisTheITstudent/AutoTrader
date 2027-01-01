"""Owner-started companion. The paper writer and its public workers run separately."""

import asyncio
import json
import logging
import socket
import sqlite3
import sys
from contextlib import suppress
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from time import monotonic

import uvicorn

from app.horizons.lab import Lab
from app.horizons.reader import Publishing
from app.horizons.web import ADDRESS, ORIGIN, Viewer
from app.market_data.source import now_ms
from scripts import paper_diagnostics as diagnostics
from scripts.windows_forward import PAIRED_TRIALS, _supervised, stopped


class _Reason(StrEnum):
    SUPERVISION = "supervision"
    CLOCK = "clock_regression"
    STOP = "writer_stop"
    BUSY = "publication_unavailable"
    PROGRESS = "no_verified_progress"
    STALE = "publication_stalled"


class _LabStop(ValueError):
    def __init__(self, reason: _Reason) -> None:
        super().__init__(reason.value)
        self.reason = reason


@dataclass
class _Progress:
    # Keep only the most recent fully verified boundary, never a partial batch.
    count: int | None = None
    at: int | None = None
    incident: int | None = None


def _reason(exc: BaseException) -> str:
    reasons = set()
    for cause in diagnostics.failures(exc):
        if type(cause) is _LabStop and type(cause.reason) is _Reason:
            reasons.add(cause.reason.value)
        elif isinstance(cause, PermissionError):
            reasons.add("access_denied")
        elif isinstance(cause, OSError):
            reasons.add("io")
        elif isinstance(cause, sqlite3.Error):
            reasons.add("database")
        elif isinstance(cause, ValueError):
            reasons.add("validation")
    if len(reasons) == 1:
        return reasons.pop()
    return "multiple" if reasons else "unknown"


def _stop_line(stage: str, exc: BaseException, state: _Progress) -> str:
    if stage not in ("preflight", "listener", "follow"):
        stage = "unknown"
    data: dict[str, object] = dict(
        scope="m13_lab_stop", version=1, release="M13-72", stage=stage,
        reason="unknown", restart_authorised=False, last_verified=diagnostics._number(state.count),
        incident_aest=None, sample_age_ms=None,
    )
    with suppress(Exception):
        data["reason"] = _reason(exc)
        data.update(diagnostics.io_fields(exc))
    with suppress(Exception):
        when = state.incident if state.incident is not None else now_ms()
        data["incident_aest"] = diagnostics.aest(when//1000)
        if state.at is not None:
            data["sample_age_ms"] = diagnostics._number(when-state.at)
    return json.dumps(data, separators=(",", ":"))


def _monitor() -> None:
    if not _supervised() or not all(s and s.isatty() for s in (
            sys.stdin, sys.stdout, sys.stderr)):
        raise _LabStop(_Reason.SUPERVISION)


async def follow(
    view: Viewer, server: uvicorn.Server, *, paired_root: Path | None = None,
    state: _Progress | None = None,
) -> None:
    last = now_ms()
    advanced_at = last
    seq = 0
    busy = None
    progress = -1
    try:
        while not server.should_exit:
            _monitor()
            now = now_ms()
            if now < last:
                raise _LabStop(_Reason.CLOCK)
            last = now
            if not server.started:
                await asyncio.sleep(0.02)
                continue
            if paired_root is not None and stopped(paired_root):
                raise _LabStop(_Reason.STOP)
            if not view.access.remaining():
                print(f"Horizon lab only. Type {ORIGIN}/ in the address bar.")
                print("Ctrl+C here closes only the lab. Keep this one-hour lab code private.")
                print(view.access.issue(), flush=True)
            try:
                ready = view.lab.advance(now_ms)
                busy = None
            except Publishing:
                if busy is None:
                    busy = monotonic()
                if monotonic()-busy > 30:
                    raise _LabStop(_Reason.BUSY) from None
                await asyncio.sleep(0.15)
                continue
            reader = view.lab.reader
            if ready and state is not None:
                state.count = reader.run.count
                state.at = reader.at
            if paired_root is not None:
                if reader.seq > seq:
                    seq, advanced_at = reader.seq, now
                if not ready and now-advanced_at > 30_000:
                    raise _LabStop(_Reason.PROGRESS)
                if ready and reader.active and now-reader.at > 30_000:
                    raise _LabStop(_Reason.STALE)
            if not ready and reader.seq < reader.tail:
                if reader.seq//1000 != progress:
                    progress = reader.seq//1000
                    print(f"Verifying history. {reader.seq} of {reader.tail} events.", flush=True)
                await asyncio.sleep(0.1 if paired_root is not None else 0.01)
            else:
                await asyncio.sleep(0.5)
    except Exception:
        if state is not None:
            with suppress(Exception):
                state.incident = now_ms()
        raise
    finally:
        view.access.revoke()
        server.should_exit = True


async def serve(root: Path, listener: socket.socket, revision: str,
                *, state: _Progress | None = None) -> None:
    paired = root.name in PAIRED_TRIALS
    lab = Lab(root, now_ms(), revision, fixed=True) if paired else Lab(root, now_ms(), revision)
    view = Viewer(lab)
    server = uvicorn.Server(uvicorn.Config(
        view, host=ADDRESS[0], port=ADDRESS[1], proxy_headers=False, access_log=False,
        log_config=None, lifespan="off", ws="none", server_header=False,
        timeout_keep_alive=3, timeout_graceful_shutdown=1, limit_concurrency=8,
    ))

    async def reader() -> None:
        try:
            await server.serve(sockets=[listener])
        finally:
            server.should_exit = True

    async with asyncio.TaskGroup() as group:
        group.create_task(reader())
        group.create_task(follow(view, server, paired_root=root if paired else None, state=state))


def main() -> int:
    logging.disable(logging.CRITICAL)
    from scripts.windows_lab import preflight

    stage = "preflight"
    state = _Progress()
    try:
        if sys.platform != "win32":
            raise ValueError("Windows required")
        root, revision = preflight()
        _monitor()
        stage = "listener"
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            listener.bind(ADDRESS)
            stage = "follow"
            asyncio.run(serve(root, listener, revision, state=state))
    except KeyboardInterrupt:
        pass
    except (Exception, SystemExit) as exc:
        print("Horizon lab stopped. Keep all original files. Check the paper terminal.")
        print(_stop_line(stage, exc, state), flush=True)
        return 2
    print("Horizon lab closed. The paper simulator is separate.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
