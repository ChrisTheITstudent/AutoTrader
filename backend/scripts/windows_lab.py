"""Verified Windows launcher for the separate M13.1 reader. No writer startup path."""

import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType

SCRIPT = Path(__file__).absolute()
BOOTSTRAP = "6c605dbdc92b55191ff34f043ad97ae15aaea4461fa4b329122c659c20668718"
GATE = "AUTOTRADER_HORIZON_READER"
SETUP_SPACE = 1536 * 1024 * 1024  # Leave room for the running writer and setup.
FLAGS = ("-I", "-B", "-S")
PAIRS = ("d", "e")
PREPARE = {f"--prepare-{key}": key for key in PAIRS}
FOLLOW = {f"--follow-{key}": key for key in PAIRS}
READERS = {f"--reader-{key}": key for key in PAIRS}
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


def _checkout(
    revision: str, prepared: bool, action: str = "",
) -> tuple[ModuleType, ModuleType, Path]:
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
    # Never run writer preflight, create a lease or handle a STOP on behalf of the writer.
    # The independent checkouts must share the same verified release.
    if action in PREPARE or action in FOLLOW:
        key = PREPARE[action] if action in PREPARE else FOLLOW[action]
        state = root.parent/forward.TRIALS[f"--trial-{key}"]
        if state.name == forward.TRIAL_E:
            check(root.name == "Lab-"+revision[:32])
            if action in PREPARE:
                check(not forward.stopped(state))
        if action in PREPARE:
            check(not os.path.lexists(state))
            return forward, guard, root
        info = forward._safe(state)
        check(not forward.stopped(state))
        # Never enumerate the provider journals while the new writer is active.
        with forward.publication(state, revision, wait=0.25):
            if state.name == forward.TRIAL_E:
                # Only absence is acceptable. Propagate other errors to the supervisor.
                try:
                    (state/"ANCHOR.next").lstat()
                except FileNotFoundError:
                    pass
                else:
                    raise ValueError("incomplete publication")
                forward.require_writer(state, revision)
            else:
                check(not forward.stopped(state))
            for name in ("ledger.db", "ANCHOR", "RUN.lock"):
                check(forward._plain(state/name).st_size > 0)
        check(os.path.samestat(info, forward._safe(state)))
    else:
        check(action == "" and forward._prior(root.parent/forward.STATE, revision))
    return forward, guard, root


def _deny_process(event: str, args: tuple[object, ...]) -> None:
    if event in ("subprocess.Popen", "os.system", "os.startfile"):
        raise PermissionError("no child process")


def preflight() -> tuple[Path, str]:
    check(len(sys.argv) == 2)
    key = READERS.get(sys.argv[1])
    check(key is not None or sys.argv[1] == "--reader")
    pid, revision, tick, wall = os.environ.get(GATE, "").split()
    if key:
        suffix = f".trial-{key}"
        check(wall.endswith(suffix))
        wall = wall.removesuffix(suffix)
    check(wall.isdecimal())
    forward, guard, root = _checkout(revision, True, f"--follow-{key}" if key else "")
    check(pid == str(os.getppid()) and forward._supervised())
    check(Path.cwd() == root/"backend")
    check(dict(os.environ) == {**guard._environment(), GATE: os.environ[GATE]})
    check(guard._elapsed((int(tick), int(wall))) < guard.STARTUP)
    # Git verification above is finished. The running viewer needs no subprocess.
    sys.addaudithook(_deny_process)
    return root.parent/(forward.TRIALS[f"--trial-{key}"] if key else forward.STATE), revision


def _prepare(backend: Path, env: dict[str, str]) -> None:
    root = backend.parent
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


def launch(revision: str, action: str = "") -> int:
    stage = "checkout or paper history"
    child_exit: int | None = None
    try:
        paired = action in FOLLOW
        _, guard, root = _checkout(revision, paired, action)
        stage = "setup disk space"
        check(shutil.disk_usage(root).free >= SETUP_SPACE)
        backend = root/"backend"
        env = guard._environment()
        if not paired:
            stage = "package setup"
            print("Preparing separate Horizon Lab files.", flush=True)
            _prepare(backend, env)
            stage = "reader verification"
            _checkout(revision, True, action)
            if action in PREPARE:
                print("Horizon Lab prepared. No reader started.", flush=True)
                return 0
        tick, wall = guard._stamp()
        stage = "local reader"
        handoff = f"{os.getpid()} {revision} {tick} {wall}"
        reader = "--reader"
        if paired:
            handoff += f".trial-{FOLLOW[action]}"
            reader = f"--reader-{FOLLOW[action]}"
        with subprocess.Popen(
            [sys.executable, *FLAGS, "-c", CHILD, reader],
            cwd=backend, env={**env, GATE: handoff},
            creationflags=0x00004000 if paired else 0,  # Windows BELOW_NORMAL_PRIORITY_CLASS
        ) as child:
            try:
                child_exit = child.wait()
            except KeyboardInterrupt:
                # Windows also delivers the interrupt to the child on this console.
                child_exit = child.wait(timeout=6)
            finally:
                if child.poll() is None:
                    child.kill()
        if child_exit in (0, 2):
            # A handled child failure already printed a redacted report.
            return child_exit
        raise ValueError("unexpected reader exit")
    except (Exception, KeyboardInterrupt):
        print(f"Horizon lab stopped at {stage}. Keep all files. Do not restart the writer.")
        if action in ("--prepare-e", "--follow-e") and child_exit != 2:
            report: dict[str, object] = dict(
                scope="m13_lab_stop", version=1, release="M13-72", restart_authorised=False,
                stage=stage.replace(" ", "_"), reason="supervisor",
            )
            if type(child_exit) is int and child_exit != 0 and -(2**31) <= child_exit < 2**32:
                report["child_exit"] = child_exit
            print(json.dumps(report, separators=(",", ":")), flush=True)
        return 2


def main() -> int:
    if (len(sys.argv) == 4 and sys.argv[1] == "--revision"
            and (sys.argv[3] in PREPARE or sys.argv[3] in FOLLOW)):
        return launch(sys.argv[2], sys.argv[3])
    if len(sys.argv) != 3 or sys.argv[1] != "--revision":
        return 2
    return launch(sys.argv[2])


if __name__ == "__main__":
    raise SystemExit(main())
