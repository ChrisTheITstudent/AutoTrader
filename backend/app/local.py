"""Launch private practice diagnostics. Do not use a historical database."""

import os
import socket
import sys
import tempfile
from pathlib import Path

import uvicorn
from alembic import command
from alembic.config import Config
from fastapi import FastAPI

from app.access import ReadAccess
from app.config import Settings
from app.main import create_app, require_practice

_PRACTICE = "sqlite:///./practice-m11.db"
_RUNTIME = Path("/run/autotrader")


def _practice(*, container: bool) -> Settings:
    try:
        config = Settings()
        require_practice(config)
        if container:
            if not config.database_url.startswith("postgresql+psycopg://"):
                raise ValueError
        else:
            if config.database_url not in ("sqlite:///./autotrader.db", _PRACTICE):
                raise ValueError
            config = config.model_copy(update={"database_url": _PRACTICE})
    except Exception:
        # Do not echo settings, connection strings or rejected environment values.
        raise RuntimeError("Check the offline practice settings in a clean shell.") from None
    os.environ["AUTOTRADER_DATABASE_URL"] = config.database_url
    command.upgrade(Config(str(Path(__file__).resolve().parents[1] / "alembic.ini")), "head")
    return config


def _publish(directory: Path, code: str) -> None:
    # Private container tmpfs only. Replace the old generation in a single operation.
    if not directory.is_dir() or directory.is_symlink() or directory.stat().st_mode & 0o077:
        raise RuntimeError("Private runtime directory unavailable")
    with tempfile.NamedTemporaryFile(dir=directory, delete=False) as handle:
        path = Path(handle.name)
        handle.write(code.encode("ascii"))
    try:
        path.replace(directory / "access")
    finally:
        path.unlink(missing_ok=True)


def container() -> FastAPI:
    """Single-worker Compose factory. The temporary code never goes to container logs."""
    if not _RUNTIME.is_mount():
        raise RuntimeError("Private runtime mount required")
    config = _practice(container=True)
    access = ReadAccess()
    app = create_app(config, access=access)
    _publish(_RUNTIME, access.issue())
    return app


def run() -> None:
    if not sys.stdout.isatty() or not sys.stdin.isatty():
        raise RuntimeError("Start in a private interactive terminal without redirection.")
    # On POSIX allow a restart after closed connections, never two listeners.
    with socket.create_server(("127.0.0.1", 8000)) as listener:
        config = _practice(container=False)
        access = ReadAccess()
        app = create_app(config, access=access)
        server = uvicorn.Server(uvicorn.Config(
            app, host="127.0.0.1", port=8000, access_log=False, proxy_headers=False,
        ))
        print("Local system access code (one hour). Keep private. Stop with Ctrl+C.")
        print(access.issue(), flush=True)
        try:
            server.run(sockets=[listener])
        finally:
            access.revoke()


if __name__ == "__main__":
    try:
        run()
    except Exception:
        sys.exit("Local diagnostics could not start. Check the M11 troubleshooting guide.")
