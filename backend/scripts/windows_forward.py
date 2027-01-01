"""Explicit Windows paper session. No task scheduler, order endpoint or credential loading."""

import ctypes
import hashlib
import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from time import monotonic, sleep
from types import ModuleType
from typing import BinaryIO
from urllib.request import getproxies

SCRIPT = Path(__file__).absolute()
GUARD_SHA256 = "e01f6482b021ff5bda3a957a29f98af38fe4a62e9cfacee445200e10ec8731db"
GATE = "AUTOTRADER_M13_FORWARD_PAPER"
STATE = "AutoTrader-M13-Trial-A"
LINKED = "AutoTrader-M13-Continuation-A"
CLAIM = "AutoTrader-M13-Continuation-A.once"
TRIAL_B = "AutoTrader-M13-Trial-B"
TRIAL_C = "AutoTrader-M13-Trial-C"
TRIAL_D = "AutoTrader-M13-Trial-D"
TRIAL_E = "AutoTrader-M13-Trial-E"
PAIRED_TRIALS = (TRIAL_D, TRIAL_E)
D_ARCHIVES = (TRIAL_D, TRIAL_D+"-Checkpoint")
TRIAL_D_PIN = "d97be83c9d700899c86dc066911d4c63e29030dc"
TRIAL_C_PIN = "405bb9104cfe4514b84e6d1cc6846e0bb656bfbd"
TRIAL_B_PIN = "1a089741eecb64fa91c93bd56b78683720056a4d"
TRIALS = {"--trial-b": TRIAL_B, "--trial-c": TRIAL_C, "--trial-d": TRIAL_D,
          "--trial-e": TRIAL_E}
TRIAL_FILES = frozenset({"RUN.lock", "ANCHOR", "ledger.db", "market.db", "depth.db"})
LINKED_PIN = "1b0e3e681cdd3c0291d8d229b24880322336ce3a"
FREE = 512 * 1024 * 1024
FILES = {"RUN.lock", "ANCHOR", "ANCHOR.next", "market.sha256", "market.next",
         "ledger.db", "market.db", "depth.db"}
SIDECARS = {name+suffix for name in ("ledger.db", "market.db", "depth.db")
            for suffix in ("-journal", "-wal", "-shm")}
PROVIDER_JOURNALS = frozenset({"market.db-journal", "depth.db-journal"})
FLAGS = ("-I", "-B", "-S")
BOOT = """
import sys, runpy
from pathlib import Path
base = Path.cwd()
sys.path.extend([str(base), str(base / '.venv/Lib/site-packages')])
"""
CHECK = BOOT + """
def offline(event, args):
    if event.startswith(('socket.', 'subprocess.', 'sqlite3.connect', 'os.startfile')):
        raise PermissionError('offline preflight')
sys.addaudithook(offline)
from urllib.request import getproxies
if getproxies():
    raise SystemExit(2)
import asyncio, ssl, pydantic_core, httpx, websockets, scripts.forward_paper, scripts.trial_b
"""
TRIAL_CHILD = BOOT + """
try:
    from scripts.trial_b import main
    result = main()
except BaseException:
    # Avoid a private traceback even if imports fail before the child can report.
    raise SystemExit(3) from None
raise SystemExit(result)
"""
CHILD = BOOT + "runpy.run_module('scripts.forward_paper', run_name='__main__', alter_sys=True)"


def _require(ok: bool) -> None:
    if not ok:
        raise ValueError("forward paper precondition failed")


class ZeroLinks(ValueError):
    """The OS reported zero links for an otherwise regular file."""


class UnsafeMetadata(ValueError):
    """Reparse point, incorrect entry type or unexpected nonzero link count."""


class UnexpectedEntry(ValueError):
    """An entry outside the accepted file set was observed."""


class LowSpace(ValueError):
    """The minimum space reserve is unavailable."""


class StopPresent(ValueError):
    """The emergency marker is present during a folder check."""


def _plain(path: Path, *, directory: bool = False) -> os.stat_result:
    info = path.lstat()
    if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise UnsafeMetadata
    if directory:
        if not stat.S_ISDIR(info.st_mode):
            raise UnsafeMetadata
    elif not stat.S_ISREG(info.st_mode):
        raise UnsafeMetadata
    elif info.st_nlink == 0:
        raise ZeroLinks
    elif info.st_nlink != 1:
        raise UnsafeMetadata
    return info


def _bootstrap() -> ModuleType:
    """Verify the standalone bootstrap before using its Git and environment checks."""
    if sys.platform != "win32" or sys.pycache_prefix is not None:
        raise ValueError("isolated Windows required")
    _require(ctypes.windll.shell32.IsUserAnAdmin() == 0 and not getproxies())
    for directory in reversed(SCRIPT.parents):
        _plain(directory, directory=True)
    _plain(SCRIPT)
    path = SCRIPT.with_name("windows_observer.py")
    _require(_plain(path).st_size < 32768 and not os.path.lexists(path.parent/"__pycache__"))
    _require(hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest() == GUARD_SHA256)
    spec = importlib.util.spec_from_file_location("_verified_guard", path)
    if not spec or not spec.loader:
        raise ValueError("missing guard")
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)
    return guard


def _checkout(revision: str) -> tuple[ModuleType, Path]:
    _require(re.fullmatch("[0-9a-f]{40}", revision) is not None)
    guard = _bootstrap()
    root = SCRIPT.parents[2]
    _require(root.parent == guard._profile()
             and re.fullmatch("Forward-[0-9a-f]{32}", root.name) is not None
             and SCRIPT == root/"backend/scripts/windows_forward.py")
    _plain(root/".git", directory=True)
    return guard, root


def _safe(root: Path) -> os.stat_result:
    info = _plain(root, directory=True)
    if os.path.lexists(root/"STOP"):
        raise StopPresent
    if shutil.disk_usage(root).free < FREE:
        raise LowSpace
    return info


def _files(root: Path, *, live_root: os.stat_result | None = None) -> set[str]:
    _safe(root)
    files: set[str] = set()
    for path in root.iterdir():
        if path.name not in FILES and path.name not in SIDECARS:
            raise UnexpectedEntry
        try:
            _plain(path)
        except ZeroLinks:
            if live_root is None or path.name not in PROVIDER_JOURNALS:
                raise
            # SQLite can unlink a provider journal during lstat. Never accept a
            # zero-link result. Validate the current entry once, or confirm it went away.
            try:
                _plain(path)
            except FileNotFoundError:
                continue
            finally:
                _require(os.path.samestat(live_root, _safe(root)))
        except FileNotFoundError:
            # Concurrent SQLite writers may have finished their transaction.
            if path.name in SIDECARS:
                continue
            raise
        files.add(path.name)
    return files


def _pin(revision: str) -> bytes:
    return f"forward-paper-v1 {revision}\n".encode("ascii")


def _prior(root: Path, revision: str, *, live_root: os.stat_result | None = None) -> bool:
    """Only a previously unclaimed directory may start fresh."""
    files = _files(root, live_root=live_root)
    if not files:
        return False
    _require("RUN.lock" in files)
    # Do not issue a buffered read across the leased byte at offset 256.
    with (root/"RUN.lock").open("rb", buffering=0) as stream:
        raw = stream.read(128)
    if not raw and files == {"RUN.lock"}:
        return False
    _require(raw == _pin(revision) and {"ledger.db", "ANCHOR"} <= files)
    _require(all(_plain(root/name).st_size > 0 for name in ("ledger.db", "ANCHOR")))
    return True


def _lock(stream: BinaryIO) -> None:
    if sys.platform != "win32":
        raise ValueError("Windows required")
    import msvcrt

    # Lock a byte beyond the pin. The operating system releases it at exit.
    stream.seek(256)
    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
    stream.seek(0)


class PublicationBusy(Exception):
    """Only an explicit lock conflict permits a live reader to defer."""


def _region(fd: int, *, acquire: bool, offset: int = 257) -> bool:
    # Publication uses 257. Only the attach probe checks the lease at 256.
    if sys.platform == "win32":
        import msvcrt
        from ctypes import wintypes as w

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        call = kernel.LockFile if acquire else kernel.UnlockFile
        call.argtypes = (w.HANDLE, w.DWORD, w.DWORD, w.DWORD, w.DWORD)
        call.restype = w.BOOL
        if not call(msvcrt.get_osfhandle(fd), offset, 0, 1, 0):
            code = ctypes.get_last_error()
            if acquire and code == 33:  # ERROR_LOCK_VIOLATION
                return False
            raise ctypes.WinError(code)
    else:
        # Synthetic cross-process tests only. Production handoffs require Windows.
        import fcntl

        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB if acquire else fcntl.LOCK_UN)
        except BlockingIOError:
            if not acquire:
                raise
            return False
    return True


def require_writer(state: Path, revision: str) -> None:
    """Under publication lock, reject an unattended directory or stopped writer."""
    _require(sys.platform == "win32" and state.name == TRIAL_E and not stopped(state))
    path = state/"RUN.lock"
    before = _plain(path)
    with path.open("rb", buffering=0) as stream:
        fd = stream.fileno()
        _require(os.path.samestat(before, os.fstat(fd)))
        _require(stream.read(128) == _pin(revision))
        if _region(fd, acquire=True, offset=256):
            # No active lease. Release immediately, without creating or changing any file.
            _require(_region(fd, acquire=False, offset=256))
            raise ValueError("no active writer")
        _require(os.path.samestat(before, _plain(path)) and not stopped(state))


def _admit(fd: int, end: float | None) -> None:
    while not _region(fd, acquire=True):
        if end is None:
            raise PublicationBusy
        left = end-monotonic()
        if left <= 0:
            raise TimeoutError("publication lock")
        sleep(min(left, 0.002))
        if monotonic() >= end:
            raise TimeoutError("publication lock")


@contextmanager
def publication(root: Path, revision: str, *, wait: float = 0) -> Iterator[None]:
    """Serialize only cooperating anchor operations. Never reopen or replay a save."""
    path = root/"RUN.lock"
    phase = "lock"
    try:
        parent, pin = _plain(root, directory=True), _plain(path)
        with path.open("rb", buffering=0) as stream:
            fd = stream.fileno()
            _require(os.path.samestat(pin, os.fstat(fd)))
            deadline = monotonic()+wait if wait else None
            _admit(fd, deadline)
            try:
                _require(os.path.samestat(parent, _plain(root, directory=True)))
                _require(os.path.samestat(pin, _plain(path)))
                _require(stream.read(128) == _pin(revision))
                if deadline is not None and monotonic() >= deadline:
                    raise TimeoutError("publication lock")
                phase = ""
                yield
            finally:
                try:
                    _require(_region(fd, acquire=False))
                except OSError:
                    phase = "unlock"
                    raise
    except OSError as exc:
        if phase:
            op = "timeout" if isinstance(exc, TimeoutError) and phase == "lock" else phase
            exc.__dict__["anchor_operation"] = op
        raise


def _supervised() -> bool:
    if sys.platform != "win32":
        return False
    import _winapi

    handle = _winapi.OpenProcess(_winapi.SYNCHRONIZE, False, os.getppid())
    try:
        return _winapi.WaitForSingleObject(handle, 0) == _winapi.WAIT_TIMEOUT
    finally:
        _winapi.CloseHandle(handle)


# Hold the file descriptor for the child lifetime, including final database writes.
_lease: tuple[Path, os.stat_result, BinaryIO, str] | None = None


_guard_parent: Callable[[], None] | None = None
_waiting_parent: Callable[[], None] | None = None


def _handoff(revision: str, option: str) -> tuple[Path, str]:
    _require(_lease is None)
    guard, checkout = _checkout(revision)
    _require(Path.cwd() == checkout/"backend")
    _require(sys.argv[1:] == ["--revision", revision, option])
    pid, pin, tick, wall, mode = os.environ.get(GATE, "").split()
    _require(pid == str(os.getppid()) and pin == revision and _supervised())
    _require(dict(os.environ) == {**guard._environment(), GATE: os.environ[GATE]})
    guard._verify(checkout, revision, prepared=True)
    _require(guard._elapsed((int(tick), int(wall))) < guard.STARTUP)
    return checkout, mode


def preflight(revision: str) -> Path:
    """The normal writer can only use the original state and handoff."""
    checkout, mode = _handoff(revision, "--paper")
    return _acquire(checkout.parent/STATE, revision, mode)


def _acquire(root: Path, revision: str, mode: str) -> Path:
    global _lease
    _require(_lease is None)
    if root.name in TRIALS.values():
        _require(mode == "start" and not stopped(root))
    files = _files(root)
    _require(mode in ("start", "resume"))
    # A fresh trial cannot adopt another process's lock, even an empty one.
    if mode == "start":
        _require(not files)
    else:
        _require("RUN.lock" in files and not files.intersection(SIDECARS | {"ANCHOR.next"}))
    file = root/"RUN.lock"
    stream: BinaryIO = file.open("x+b" if mode == "start" else "r+b")
    try:
        _lock(stream)
        _require(os.path.samestat(_plain(file), os.fstat(stream.fileno())))
        resume = _prior(root, revision)
        _require(resume == (mode == "resume"))
        if not resume:
            pin_bytes = _pin(revision)
            _require(stream.write(pin_bytes) == len(pin_bytes))
            stream.flush()
            os.fsync(stream.fileno())
        _safe(root)
        _lease = root, _plain(root, directory=True), stream, revision
        return root
    except BaseException:
        _lease = None
        stream.close()
        raise


def guard_state(root: Path) -> None:
    """Fail the tick before processing a quote if the local session has become unsafe."""
    if _lease is None:
        raise ValueError("no forward paper session")
    expected, original, stream, revision = _lease
    _require(root == expected and os.path.samestat(_plain(root, directory=True), original))
    _require(_supervised() and not getproxies())
    _require(all(s and s.isatty() for s in (sys.stdin, sys.stdout, sys.stderr)))
    if root.name in (LINKED, *TRIALS.values()):
        if _guard_parent is None:
            raise ValueError("unprotected history")
        _guard_parent()
    _require(_prior(root, revision, live_root=original))
    _require(os.path.samestat(_plain(root/"RUN.lock"), os.fstat(stream.fileno())))


def check_waiting(root: Path) -> None:
    """Check a missed trial observation while provider writes can still be in flight.

    Never inspect a transient provider journal or certify a tick here. The caller must
    still perform the full idle checks before capture, publication or a clean pause.
    """
    if (_lease is None or root.name not in (TRIAL_C, *PAIRED_TRIALS) or _guard_parent is None
            or _waiting_parent is None):
        raise ValueError("no supervised trial")
    expected, original, stream, revision = _lease
    _require(root == expected and os.path.samestat(_safe(root), original))
    _require(_supervised() and not getproxies() and not stopped(root))
    _require(all(s and s.isatty() for s in (sys.stdin, sys.stdout, sys.stderr)))
    _waiting_parent()
    # Names only. SQLite can remove a rollback journal during this enumeration.
    names = {p.name for p in root.iterdir()}
    if names - PROVIDER_JOURNALS != TRIAL_FILES:
        raise UnexpectedEntry
    files = {name: _plain(root/name) for name in TRIAL_FILES}
    _require(all(info.st_size > 0 for info in files.values()))
    pin = files["RUN.lock"]
    _require(pin.st_size == len(_pin(revision)))
    _require(os.path.samestat(pin, os.fstat(stream.fileno())))
    with (root/"RUN.lock").open("rb", buffering=0) as lock:
        _require(os.path.samestat(pin, os.fstat(lock.fileno())))
        _require(lock.read(128) == _pin(revision))
    _require(os.path.samestat(_safe(root), original) and not stopped(root))


def _seal_stop(state: Path, revision: str) -> None:
    """When no writer holds the lease, independently block reuse of a stopped ledger."""
    _plain(state, directory=True)
    path = state/"RUN.lock"
    existing = os.path.lexists(path)
    if existing:
        _plain(path)
    with path.open("r+b" if existing else "x+b", buffering=0) as stream:
        _lock(stream)
        _require(os.path.samestat(_plain(path), os.fstat(stream.fileno())))
        _require(stream.read(128) in (b"", _pin(revision)))
        marker = b"EMERGENCY\n"
        _require(stream.write(marker) == len(marker))
        os.fsync(stream.fileno())


def _startup_state(state: Path, revision: str) -> bool:
    if os.path.lexists(state/"STOP"):
        _seal_stop(state, revision)
        raise ValueError("emergency stop")
    return _prior(state, revision)


@lru_cache(maxsize=1)
def ancestors(base: Path) -> tuple[str, ...]:
    # Pin one unambiguous, existing archive for this process. Never choose by age.
    archives = [p.name for p in base.iterdir()
                if re.fullmatch("AutoTrader-M13-Checkpoint-[0-9]+", p.name)]
    _require(len(archives) == 1)
    return STATE, STATE+"-Checkpoint", "AutoTrader-M13-Forward-v1", archives[0]


def _trial_sources(name: str) -> dict[str, str]:
    """One predecessor list for setup, supervision and every child guard."""
    _require(name in TRIALS.values())
    prior = {LINKED: LINKED_PIN}
    if name in (TRIAL_C, *PAIRED_TRIALS):
        prior[TRIAL_B] = TRIAL_B_PIN
    if name in PAIRED_TRIALS:
        prior[TRIAL_C] = TRIAL_C_PIN
    if name == TRIAL_E:
        prior.update(dict.fromkeys(D_ARCHIVES, TRIAL_D_PIN))
    return prior


def archive_files(name: str) -> frozenset[str]:
    # Only these two closed archives have a pending marker. Never allow one in a live root.
    return TRIAL_FILES | {"ANCHOR.next"} if name in D_ARCHIVES else TRIAL_FILES


def check_closed_pair(base: Path) -> None:
    """Both records must match before a claim and again under the child's read-only holds."""
    identities = set()
    for name in archive_files(TRIAL_D):
        hashes = set()
        for folder in D_ARCHIVES:
            path = base/folder/name
            info = _plain(path)
            key = info.st_dev, info.st_ino
            _require(key not in identities and info.st_size > 0)
            identities.add(key)
            with path.open("rb") as stream:
                _require(os.path.samestat(info, os.fstat(stream.fileno())))
                hashes.add(hashlib.file_digest(stream, "sha256").digest())
        _require(len(hashes) == 1)
    for folder in D_ARCHIVES:
        a, b = (base/folder/m for m in ("ANCHOR", "ANCHOR.next"))
        _require(_plain(a).st_size == _plain(b).st_size == 64)
        left, right = a.read_bytes(), b.read_bytes()
        _require(left != right and re.fullmatch(rb"[0-9a-f]{128}", left+right) is not None)


def stopped(state: Path) -> bool:
    if state.name in TRIALS.values():
        # A missing STOP is the only acceptable negative result.
        for name in (state.name, *_trial_sources(state.name), *ancestors(state.parent)):
            folder = state.parent/name
            if name != state.name:
                _plain(folder, directory=True)
            try:
                (folder/"STOP").lstat()
            except FileNotFoundError:
                continue
            return True
        return False
    if os.path.lexists(state/"STOP"):
        return True
    return state.name == LINKED and any(
        os.path.lexists(state.parent/name/"STOP") for name in ancestors(state.parent)
    )


def _watch(
    child: subprocess.Popen[bytes], state: Path, guard: ModuleType, revision: str,
    *, claimed: os.stat_result | None = None,
) -> int:
    stopping = emergency = None
    pending = state.name == LINKED and not os.path.lexists(state)
    try:
        while True:
            try:
                pending = pending and not os.path.lexists(state)
                volume = state.parent if pending else state
                current = _plain(volume, directory=True)
                if claimed is not None:
                    _require(os.path.samestat(current, claimed))
                if emergency is None and stopped(state):
                    emergency = guard._stamp()
                if emergency is not None:
                    # Permit the child to record the stop even on the last tick.
                    _require(guard._elapsed(emergency) < 4)
                else:
                    _require(shutil.disk_usage(volume).free >= FREE)
                if stopping is not None:
                    _require(guard._elapsed(stopping) < 20)
                result = child.wait(timeout=0.25)
                if emergency is not None or stopped(state):
                    return 2
                return 0 if result == 0 else 2
            except subprocess.TimeoutExpired:
                continue
            except KeyboardInterrupt:
                # Windows delivers Ctrl+C to both processes in this console.
                if stopping is not None:
                    raise
                stopping = guard._stamp()
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=5)
        if emergency is not None or stopped(state):
            if claimed is not None:
                _require(os.path.samestat(_plain(state, directory=True), claimed))
            if (state.name not in (LINKED, *TRIALS.values())
                    or os.path.lexists(state/"RUN.lock")):
                _seal_stop(state, revision)


def _prepare(checkout: Path, revision: str, guard: ModuleType) -> None:
    backend = checkout/"backend"
    env = guard._environment()

    def setup(*args: str, timeout: int) -> None:
        subprocess.run(args, cwd=backend, env=env, stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       check=True, timeout=timeout)

    print("Preparing a fresh environment for paper simulation.", flush=True)
    (checkout/"logs").mkdir()
    (backend/".venv").mkdir()
    setup(sys.executable, *FLAGS, "-m", "venv", ".venv", timeout=180)
    setup(str(backend/".venv/Scripts/python.exe"), "-I", "-B", "-m", "pip", "--isolated",
          "install", "--no-input", "--disable-pip-version-check", "--no-cache-dir",
          "--retries", "0", "--require-hashes", "--only-binary=:all:", "--no-deps",
          "-r", "requirements.lock", timeout=900)
    guard._verify(checkout, revision, prepared=True)
    setup(sys.executable, *FLAGS, "-c", CHECK, timeout=60)
    guard._verify(checkout, revision, prepared=True)


def launch(revision: str, *, new: bool) -> int:
    stage = "checkout"
    try:
        guard, checkout = _checkout(revision)
        guard._verify(checkout, revision, prepared=False)
        state = checkout.parent/STATE
        stage = "storage or stop check"
        _require(shutil.disk_usage(checkout.parent).free >= FREE)
        if new:
            # Atomic first claim. Never adopt, repair or reopen an existing directory.
            state.mkdir()
        original = _plain(state, directory=True)
        resume = _startup_state(state, revision)
        _require(resume == (not new))
        if new:
            _require(not _files(state))
        else:
            # Avoid a second package setup during a run. The child locks again
            # for its entire lifetime, including recovery and final writes.
            _plain(state/"RUN.lock")
            with (state/"RUN.lock").open("r+b") as probe:
                _lock(probe)
        mode = "resume" if resume else "start"
        stage = "locked package setup or offline preflight"
        _prepare(checkout, revision, guard)
        _require(os.path.samestat(_plain(state, directory=True), original))
        _require(_startup_state(state, revision) == resume)
        if new:
            _require(not _files(state))
        stage = "paper session"
        backend = checkout/"backend"
        env = guard._environment()
        tick, wall = guard._stamp()
        child = subprocess.Popen(
            [sys.executable, *FLAGS, "-c", CHILD, "--revision", revision, "--paper"],
            cwd=backend, env={**env, GATE: f"{os.getpid()} {revision} {tick} {wall} {mode}"},
        )
        _require(_watch(child, state, guard, revision) == 0)
        _require(_startup_state(state, revision))
        return 0
    except (Exception, KeyboardInterrupt):
        print(f"Paper simulation stopped at {stage}. Preserve all files. Never clear a stop.")
        return 2


def _linked_launch(revision: str, action: str, expected: str) -> int:
    """Never start or resume the original directory through this command."""
    stage = "release verification"
    try:
        _require(action in ("--continue-a", "--resume-a"))
        _require(re.fullmatch(r"[0-9]{1,12}(,[0-9]{1,12}){4}", expected) is not None)
        guard, checkout = _checkout(revision)
        guard._verify(checkout, revision, prepared=False)
        base = checkout.parent
        root, record = base/LINKED, base/CLAIM
        new = action == "--continue-a"

        def check() -> None:
            if stopped(root):
                # Never seal an ancestor. Only a previously claimed child may be sealed.
                if os.path.lexists(record) and os.path.lexists(root/"RUN.lock"):
                    _plain(record)
                    _seal_stop(root, revision)
                raise StopPresent
            _require(shutil.disk_usage(base).free >= 2*1024**3)
            for name in ancestors(base):
                _plain(base/name, directory=True)
            if new:
                _require(not os.path.lexists(record) and not os.path.lexists(root))
            else:
                _plain(record)
                _require(_prior(root, revision))
                with (root/"RUN.lock").open("r+b") as probe:
                    _lock(probe)

        stage = "continuation preconditions"
        check()
        stage = "locked setup or offline preflight"
        _prepare(checkout, revision, guard)
        check()
        stage = "supervised continuation"
        mode = ("first" if new else "paused")+"."+expected
        tick, wall = guard._stamp()
        env = {**guard._environment(), GATE: f"{os.getpid()} {revision} {tick} {wall} {mode}"}
        code = BOOT + "runpy.run_module('scripts.continued_paper', run_name='__main__')"
        child = subprocess.Popen(
            [sys.executable, *FLAGS, "-c", code, "--revision", revision, "--linked"],
            cwd=checkout/"backend", env=env,
        )
        _require(_watch(child, root, guard, revision) == 0)
        _require(not stopped(root) and _startup_state(root, revision))
        _plain(record)
        return 0
    except (Exception, KeyboardInterrupt):
        print(f"Stopped at {stage}. Preserve all files. Do not retry.")
        return 2


def _trial_mode(option: str, info: os.stat_result) -> str:
    _require(option in TRIALS)
    return f"{option[2:]}.{info.st_dev}.{info.st_ino}"


def _trial_launch(revision: str, option: str) -> int:
    """Claim one new folder. The child must prove it received this exact directory."""
    stage = "release"
    label = TRIALS[option].removeprefix("AutoTrader-M13-").replace("-", " ")
    stages = {"release": "release verification", "preflight": f"{label} safety checks",
              "setup": "package setup or offline checks", "supervision": f"supervised {label}"}
    child: subprocess.Popen[bytes] | None = None
    child_exit: int | None = None
    try:
        guard, checkout = _checkout(revision)
        guard._verify(checkout, revision, prepared=False)
        base = checkout.parent
        root = base/TRIALS[option]
        prior = _trial_sources(root.name)

        def check() -> None:
            _require(not os.path.lexists(root))
            _require(not stopped(root) and shutil.disk_usage(base).free >= 2*1024**3)
            _require(0 < _plain(base/CLAIM).st_size <= 2048)
            for name in prior:
                folder = base/name
                _plain(folder, directory=True)
                expected = archive_files(name)
                _require({p.name for p in folder.iterdir()} == expected)
                _require(all(_plain(folder/file).st_size > 0 for file in expected))
            for name in (*prior, *ancestors(base)):
                path = base/name/"RUN.lock"
                _plain(path)
                with path.open("rb", buffering=0) as stream:
                    raw = stream.read(128)
                # Reject a latch before setup. The child pins every earlier release.
                _require(re.fullmatch(rb"forward-paper-v1 [0-9a-f]{40}\n", raw) is not None)
                if name in prior:
                    _require(raw == _pin(prior[name]))

        stage = "preflight"
        check()
        stage = "setup"
        _prepare(checkout, revision, guard)
        stage = "preflight"
        check()
        if root.name == TRIAL_E:
            check_closed_pair(base)
            check()
        root.mkdir()
        original = _plain(root, directory=True)
        _require(not _files(root) and not stopped(root))
        _require(os.path.samestat(_plain(root, directory=True), original))
        stage = "supervision"
        tick, wall = guard._stamp()
        handoff = f"{os.getpid()} {revision} {tick} {wall} {_trial_mode(option, original)}"
        child = subprocess.Popen(
            [sys.executable, *FLAGS, "-c", TRIAL_CHILD, "--revision", revision, option],
            cwd=checkout/"backend", env={**guard._environment(), GATE: handoff},
        )
        if _watch(child, root, guard, revision, claimed=original) != 0:
            if child.returncode == 2:
                # The child owns the report for a handled stop.
                return 2
            status = child.returncode
            if type(status) is int and status != 0 and -(2**31) <= status < 2**32:
                child_exit = status
            raise ValueError("supervised child stopped")
        _require(os.path.samestat(_plain(root, directory=True), original))
        _require(not stopped(root) and _startup_state(root, revision))
        return 0
    except (Exception, KeyboardInterrupt):
        try:
            print(f"Stopped at {stages[stage]}. Preserve all files. Do not retry.")
            if child is not None and child.returncode == 2:
                return 2
            report = dict(scope="m13_paper_stop", version=1, stage=stage, reason="supervisor",
                          saved_state="unverified", restart_authorised=False)
            if option == "--trial-e":
                report.update(release="M13-72", mode="trial_e")
            if child_exit is not None:
                report["child_exit"] = child_exit
            print("Copy only the following JSON line for troubleshooting.")
            print(json.dumps(report, separators=(",", ":")), flush=True)
        except (Exception, KeyboardInterrupt):
            pass
        return 2


def main() -> int:
    if len(sys.argv) == 4 and sys.argv[1] == "--revision" and sys.argv[3] in TRIALS:
        return _trial_launch(sys.argv[2], sys.argv[3])
    if len(sys.argv) == 5 and sys.argv[1] == "--revision":
        return _linked_launch(sys.argv[2], sys.argv[3], sys.argv[4])
    if (len(sys.argv) != 4 or sys.argv[1] != "--revision"
            or sys.argv[3] not in ("--new", "--resume")):
        return 2
    return launch(sys.argv[2], new=sys.argv[3] == "--new")


if __name__ == "__main__":
    raise SystemExit(main())
