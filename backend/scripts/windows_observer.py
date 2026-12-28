"""Guard the one owner-started M13 price observation. Run with py -3.12 -I -B -S."""

import ctypes
import hashlib
import os
import re
import stat
import subprocess
import sys
import time
from pathlib import Path

SCRIPT = Path(__file__).absolute()
MARKER = "AutoTrader-M13-Windows-Observation.once"
ORIGIN = "https://github.com/christheitstudent/autotrader"
GATE = "AUTOTRADER_M13_OBSERVER"
STARTUP, SECONDS, CLOSE = 60, 1800, 10
FLAGS = ("-I", "-B", "-S")
# Use the base interpreter directly. Killing a Windows venv redirector can
# otherwise leave the real child running. No site, .pth processing or user paths.
LOADER = """
import sys, runpy
from pathlib import Path
base = Path.cwd()
sys.path.extend([str(base), str(base / '.venv/Lib/site-packages')])
"""
CHECK = LOADER + """
def offline(event, args):
    if event.startswith(('socket.', 'subprocess.', 'sqlite3.connect', 'os.startfile')):
        raise PermissionError('offline preflight')
sys.addaudithook(offline)
import asyncio, ssl, pydantic_core, httpx, websockets, scripts.live_observer
from urllib.request import getproxies
raise SystemExit(bool(getproxies()))
"""
CHILD = LOADER + "runpy.run_module('scripts.live_observer', run_name='__main__', alter_sys=True)"
Stamp = tuple[int, int]


def _require(ok: bool) -> None:
    if not ok:
        raise ValueError("Windows observation precondition failed")


def _plain(path: Path, *, directory: bool = False) -> None:
    info = path.lstat()
    _require(not (getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT))
    _require(stat.S_ISDIR(info.st_mode) if directory else (
        stat.S_ISREG(info.st_mode) and info.st_nlink == 1
    ))


def _profile() -> Path:
    # This script must work in isolation before any checkout imports are trusted.
    if sys.platform != "win32":
        raise ValueError("Windows required")
    _require(
        sys.implementation.name == "cpython"
        and sys.version_info[:2] == (3, 12) and sys.maxsize > 2**32
        and Path(sys.executable) == Path(sys.base_exec_prefix) / "python.exe"
        and bool(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode)
        and all(stream and stream.isatty() for stream in (sys.stdin, sys.stdout, sys.stderr))
    )
    folder = ctypes.create_unicode_buffer(260)
    _require(ctypes.windll.shell32.SHGetFolderPathW(None, 0x001C, None, 0, folder) == 0)
    local = Path(folder.value)
    _require(local.is_absolute() and local == Path(os.environ.get("LOCALAPPDATA", "")))
    _require(len(local.drive) == 2 and ctypes.windll.kernel32.GetDriveTypeW(local.anchor) == 3)
    for directory in (local, *local.parents):
        _plain(directory, directory=True)
    return local


def _environment() -> dict[str, str]:
    keep = {
        "SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "PATH", "PATHEXT", "TEMP", "TMP", "LOCALAPPDATA",
        "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432", "PROCESSOR_ARCHITECTURE",
        "NUMBER_OF_PROCESSORS",
    }
    env = {k: v for k, v in os.environ.items() if k.upper() in keep}
    env.update(
        GIT_TERMINAL_PROMPT="0", GIT_NO_REPLACE_OBJECTS="1", GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull, GIT_ALLOW_PROTOCOL="", PIP_CONFIG_FILE=os.devnull,
        NETRC=os.devnull,
    )
    return env


def _git_path(root: Path, env: dict[str, str]) -> Path:
    for folder in env["PATH"].split(os.pathsep):
        path = Path(folder) / "git.exe"
        if path.is_absolute() and path.is_file():
            path = path.resolve(strict=True)
            _require(not path.is_relative_to(root))
            return path
    raise ValueError("Git required")


def _checkout(revision: str) -> Path:
    _require(re.fullmatch("[0-9a-f]{40}", revision) is not None)
    local = _profile()
    _require(not os.path.lexists(local / MARKER))
    root = SCRIPT.parents[2]
    _require(root.parent == local and re.fullmatch("M13-[0-9a-f]{32}", root.name) is not None)
    _require(SCRIPT == root / "backend/scripts/windows_observer.py")
    _plain(root, directory=True)
    _plain(root / ".git", directory=True)
    return root


def _blob(raw: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(raw) + raw, usedforsecurity=False).hexdigest()


def _verify(root: Path, revision: str, *, prepared: bool) -> None:
    env = _environment()
    exe = _git_path(root, env)

    def git(*args: str) -> str:
        return subprocess.check_output(
            [str(exe), "-C", str(root), "-c", "core.fsmonitor=false", *args],
            stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10, env=env,
        ).decode("utf-8").rstrip("\n")

    url = git("config", "--get-all", "remote.origin.url")
    _require(url.lower().removesuffix(".git") == ORIGIN)
    _require(git("branch", "--show-current") == "main")
    _require(git("rev-parse", "HEAD", "refs/remotes/origin/main") == f"{revision}\n{revision}")
    # Compare the actual bytes too. Ignore rules, cached timestamps and hidden
    # index flags must not conceal an extra script or changed dependency lock.
    expected = set()
    files = {}
    for item in git("ls-tree", "-rz", revision).split("\0")[:-1]:
        header, name = item.split("\t", 1)
        mode, kind, digest = header.split()
        _require(mode in ("100644", "100755") and kind == "blob")
        expected.add(f"H {mode} {digest} 0\t{name}")
        files[name] = digest
    _require(expected == set(git("ls-files", "-v", "--stage", "-z").split("\0")[:-1]))
    _require({"backend/scripts/windows_observer.py", "backend/scripts/live_observer.py",
              "backend/requirements.lock"} <= files.keys())
    dirs = {parent for name in files for parent in Path(name).parents}
    if prepared:
        for name in ("logs", "backend/.venv", "backend/.venv/Scripts", "backend/.venv/Lib",
                     "backend/.venv/Lib/site-packages"):
            _plain(root / name, directory=True)
        _plain(root / "backend/.venv/Scripts/python.exe")
        _require(not any((root / "logs").iterdir()))

    def inspect(folder: Path) -> None:
        for path in folder.iterdir():
            relative = path.relative_to(root)
            name = relative.as_posix()
            if name == ".git" or (prepared and name in {"backend/.venv", "logs"}):
                continue
            if relative in dirs:
                _plain(path, directory=True)
                inspect(path)
            else:
                _plain(path)
                _require(name in files)
                digest = files.pop(name)
                raw = path.read_bytes()
                _require(_blob(raw) == digest or (
                    b"\0" not in raw and _blob(raw.replace(b"\r\n", b"\n")) == digest
                ))

    inspect(root)
    _require(not files)


def _stamp() -> Stamp:
    return time.monotonic_ns(), time.time_ns()


def _elapsed(start: Stamp) -> float:
    # A Windows wait can exclude time asleep. Recheck both clocks after short waits.
    tick, wall = _stamp()
    _require(tick >= start[0] and wall >= start[1])
    return max(tick - start[0], wall - start[1]) / 1e9


def preflight(revision: str) -> None:
    """Validate the child context without reserving or connecting to any feed."""
    root = _checkout(revision)
    _require(Path.cwd() == root / "backend")
    _require(sys.argv[1:] == ["--revision", revision, "--once"])
    pid, pin, tick, wall = os.environ.get(GATE, "").split()
    _require(pin == revision and pid == str(os.getppid()))
    _require(dict(os.environ) == {**_environment(), GATE: os.environ[GATE]})
    _verify(root, revision, prepared=True)
    _require(_elapsed((int(tick), int(wall))) < STARTUP)


def claim(revision: str) -> float:
    """Call only after a successful bind. Never delete or replace this marker."""
    preflight(revision)
    marker = SCRIPT.parents[3] / MARKER
    tick, wall = _stamp()
    with marker.open("xb") as output:
        output.write(f"{revision} {tick} {wall}\n".encode("ascii"))
        output.flush()
        os.fsync(output.fileno())
    _require(_elapsed((tick, wall)) < SECONDS)
    return tick / 1e9 + SECONDS


def _watch(
    child: subprocess.Popen[bytes], marker: Path, revision: str, started: Stamp,
) -> int:
    claimed = stopping = None
    try:
        while True:
            if claimed is None and os.path.lexists(marker):
                _plain(marker)
                _require(marker.stat().st_size <= 96)
                raw = marker.read_bytes()
                if raw.endswith(b"\n"):
                    pin, tick, wall = raw.decode("ascii").split()
                    _require(pin == revision)
                    claimed = int(tick), int(wall)
                    _require(all(0 <= x - y < STARTUP * 10**9
                                 for x, y in zip(claimed, started, strict=True)))
            left = (STARTUP - _elapsed(started) if claimed is None
                    else SECONDS + CLOSE - _elapsed(claimed))
            if stopping is not None:
                left = min(left, CLOSE - _elapsed(stopping))
            _require(left > 0)
            try:
                code = child.wait(timeout=min(left, 0.25))
                return 0 if code == 0 and claimed and stopping is None else 2
            except subprocess.TimeoutExpired:
                continue
            except KeyboardInterrupt:
                # Ctrl+C is delivered to both processes in the same Windows console.
                if claimed is None or stopping is not None:
                    raise
                stopping = _stamp()
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=5)


def launch(revision: str) -> int:
    stage = "checkout"
    try:
        root = _checkout(revision)
        _verify(root, revision, prepared=False)
        backend = root / "backend"
        env = _environment()

        def setup(*args: str, timeout: int) -> None:
            subprocess.run(
                args, cwd=backend, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, check=True, timeout=timeout,
            )

        stage = "environment"
        print("Verified project files. Preparing a private Python environment.", flush=True)
        (root / "logs").mkdir()
        (backend / ".venv").mkdir()
        setup(sys.executable, *FLAGS, "-m", "venv", ".venv", timeout=180)
        stage = "dependencies"
        print("Installing verified packages. Keep this terminal open.", flush=True)
        setup(
            str(backend / ".venv/Scripts/python.exe"), "-I", "-B", "-m", "pip", "--isolated",
            "install", "--no-input", "--disable-pip-version-check", "--no-cache-dir",
            "--retries", "0", "--require-hashes", "--only-binary=:all:", "--no-deps",
            "-r", "requirements.lock", timeout=900,
        )
        stage = "preflight"
        print("Checking local access and dependencies before observation.", flush=True)
        _verify(root, revision, prepared=True)
        setup(sys.executable, *FLAGS, "-c", CHECK, timeout=60)
        _verify(root, revision, prepared=True)
        marker = root.parent / MARKER
        _require(not os.path.lexists(marker))
        stage = "observation"
        started = _stamp()
        env = {**env, GATE: f"{os.getpid()} {revision} {started[0]} {started[1]}"}
        child = subprocess.Popen(
            [sys.executable, *FLAGS, "-c", CHILD, "--revision", revision, "--once"],
            cwd=backend, env=env,
        )
        return _watch(child, marker, revision, started)
    except (Exception, KeyboardInterrupt):
        print(f"M13 observation stopped at {stage}. Preserve all local files.")
        return 2


def main() -> int:
    if len(sys.argv) != 3 or sys.argv[1] != "--revision":
        return 2
    return launch(sys.argv[2])


if __name__ == "__main__":
    raise SystemExit(main())
