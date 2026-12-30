"""Verified Windows launcher for the separate M13.1 reader. No writer startup path."""

import hashlib
import importlib.util
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType

SCRIPT = Path(__file__).absolute()
BOOTSTRAP = "f938b999c8931c85bca2486e773f8dd89c95ccc8a835d5854bbbc86327fb80d1"
GATE = "AUTOTRADER_HORIZON_READER"
SETUP_SPACE = 1536 * 1024 * 1024  # Leave room for the running writer and setup.
FLAGS = ("-I", "-B", "-S")
CHILD = """
import sys, runpy
from pathlib import Path
def local_only(event, args):
    if event in ('socket.connect', 'socket.bind', 'socket.sendto'):
        address = args[-1]
        if not isinstance(address, tuple) or address[0] != '127.0.0.1':
            raise PermissionError('local sockets only')
    if event in ('socket.getaddrinfo', 'socket.gethostbyname', 'socket.gethostbyaddr'):
        raise PermissionError('no name lookup')
sys.addaudithook(local_only)
base = Path.cwd()
sys.path.extend([str(base), str(base / '.venv/Lib/site-packages')])
runpy.run_module('scripts.horizon_lab', run_name='__main__', alter_sys=True)
"""


def check(ok: bool) -> None:
    if not ok:
        raise ValueError("invalid horizon launch")


def _checkout(revision: str, prepared: bool) -> tuple[ModuleType, ModuleType, Path]:
    check(sys.platform == "win32" and bool(sys.flags.isolated and sys.flags.no_site
                                          and sys.dont_write_bytecode))
    check(re.fullmatch("[0-9a-f]{40}", revision) is not None)
    path = SCRIPT.with_name("windows_forward.py")
    check(not os.path.lexists(path.parent/"__pycache__") and path.stat().st_size < 32768)
    check(hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest() == BOOTSTRAP)
    spec = importlib.util.spec_from_file_location("_lab_verifier", path)
    if spec is None or spec.loader is None:
        raise ValueError("missing verifier")
    forward = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(forward)
    guard = forward._bootstrap()
    root = SCRIPT.parents[2]
    check(root.parent == guard._profile() and re.fullmatch("Lab-[0-9a-f]{32}", root.name)
          is not None and SCRIPT == root/"backend/scripts/windows_lab.py")
    forward._plain(root/".git", directory=True)
    guard._verify(root, revision, prepared=prepared)
    # Never call the writer's preflight, STOP handling or lease acquisition.
    # The independent checkouts must share the same verified release.
    check(forward._prior(root.parent/forward.STATE, revision))
    return forward, guard, root


def _deny_process(event: str, args: tuple[object, ...]) -> None:
    if event in ("subprocess.Popen", "os.system", "os.startfile"):
        raise PermissionError("no child process")


def preflight() -> tuple[Path, str]:
    check(sys.argv[1:] == ["--reader"])
    pid, revision, tick, wall = os.environ.get(GATE, "").split()
    forward, guard, root = _checkout(revision, True)
    check(pid == str(os.getppid()) and forward._supervised())
    check(Path.cwd() == root/"backend")
    check(dict(os.environ) == {**guard._environment(), GATE: os.environ[GATE]})
    check(guard._elapsed((int(tick), int(wall))) < guard.STARTUP)
    # Git verification above is finished. The running viewer needs no subprocess.
    sys.addaudithook(_deny_process)
    return root.parent/forward.STATE, revision


def launch(revision: str) -> int:
    stage = "checkout or paper history"
    try:
        _, guard, root = _checkout(revision, False)
        stage = "setup disk space"
        check(shutil.disk_usage(root).free >= SETUP_SPACE)
        stage = "package setup"
        backend = root/"backend"
        env = guard._environment()
        print("Preparing a separate Horizon lab. Leave the paper simulator running.", flush=True)
        (root/"logs").mkdir()
        (backend/".venv").mkdir()

        def setup(*args: str, timeout: int) -> None:
            check(shutil.disk_usage(root).free >= SETUP_SPACE)
            subprocess.run(args, cwd=backend, env=env, check=True, timeout=timeout,
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)

        setup(sys.executable, *FLAGS, "-m", "venv", ".venv", timeout=180)
        setup(str(backend/".venv/Scripts/python.exe"), "-I", "-B", "-m", "pip", "--isolated",
              "install", "--no-input", "--disable-pip-version-check", "--no-cache-dir",
              "--retries", "0", "--require-hashes", "--only-binary=:all:", "--no-deps",
              "-r", "requirements.lock", timeout=900)
        stage = "reader verification"
        _checkout(revision, True)
        tick, wall = guard._stamp()
        stage = "local reader"
        with subprocess.Popen(
            [sys.executable, *FLAGS, "-c", CHILD, "--reader"], cwd=backend,
            env={**env, GATE: f"{os.getpid()} {revision} {tick} {wall}"},
        ) as child:
            try:
                return 0 if child.wait() == 0 else 2
            except KeyboardInterrupt:
                # Windows also delivers the interrupt to the child on this console.
                return 0 if child.wait(timeout=6) == 0 else 2
            finally:
                if child.poll() is None:
                    child.kill()
    except (Exception, KeyboardInterrupt):
        print(f"Horizon lab stopped at {stage}. Keep all files. Do not restart the writer.")
        return 2


def main() -> int:
    if len(sys.argv) != 3 or sys.argv[1] != "--revision":
        return 2
    return launch(sys.argv[2])


if __name__ == "__main__":
    raise SystemExit(main())
