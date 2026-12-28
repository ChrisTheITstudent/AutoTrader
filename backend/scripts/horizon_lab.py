"""Owner-started companion. The paper writer and its public workers run separately."""

import asyncio
import logging
import os
import socket
import sys
from pathlib import Path
from time import monotonic

import uvicorn

from app.horizons.lab import Lab
from app.horizons.reader import Publishing
from app.horizons.web import ADDRESS, ORIGIN, Viewer
from app.market_data.source import now_ms
from scripts.windows_forward import STATE, _supervised


def _monitor() -> None:
    if not _supervised() or not all(s and s.isatty() for s in (
            sys.stdin, sys.stdout, sys.stderr)):
        raise ValueError("local console required")


async def follow(view: Viewer, server: uvicorn.Server) -> None:
    last = now_ms()
    busy = None
    progress = -1
    try:
        while not server.should_exit:
            _monitor()
            now = now_ms()
            if now < last:
                raise ValueError("clock regression")
            last = now
            if not server.started:
                await asyncio.sleep(0.02)
                continue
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
                    raise ValueError("unavailable publication") from None
                await asyncio.sleep(0.15)
                continue
            reader = view.lab.reader
            if not ready and reader.seq < reader.tail:
                if reader.seq//1000 != progress:
                    progress = reader.seq//1000
                    print(f"Verifying history. {reader.seq} of {reader.tail} events.", flush=True)
                await asyncio.sleep(0.01)
            else:
                await asyncio.sleep(0.5)
    finally:
        view.access.revoke()
        server.should_exit = True


async def serve(root: Path, listener: socket.socket) -> None:
    view = Viewer(Lab(root, now_ms()))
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
        group.create_task(follow(view, server))


def main() -> int:
    logging.disable(logging.CRITICAL)
    from scripts.windows_lab import preflight

    try:
        if sys.platform != "win32":
            raise ValueError("Windows required")
        preflight()
        _monitor()
        root = Path(os.environ["LOCALAPPDATA"])/STATE
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            listener.bind(ADDRESS)
            asyncio.run(serve(root, listener))
    except KeyboardInterrupt:
        pass
    except (Exception, SystemExit):
        print("Horizon lab stopped. Keep all original files. Check the paper terminal.")
        return 2
    print("Horizon lab closed. The paper simulator is separate.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
