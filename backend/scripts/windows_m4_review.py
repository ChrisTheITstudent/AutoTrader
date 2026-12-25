"""Review the saved Windows observation offline from a separate pinned checkout.

Invoke with py -3.12 -I -S -B <absolute path to this script> and no arguments.
"""

import ctypes
import io
import json
import os
import re
import stat
import sys
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any

SCRIPT = Path(__file__).absolute()
CAPTURE = b"f4400d4346bed578086df780fc144ac4592f3b6a"
MARKER = "AutoTrader-M4-Windows-Observation.once"


def _require(ok: bool) -> None:
    if not ok:
        raise ValueError("invalid Windows review conditions")


def _offline(event: str, args: tuple[Any, ...]) -> None:
    """Catch accidental I/O in this process. This is not a sandbox for untrusted code."""
    if event.startswith(("socket.", "subprocess.", "sqlite3.", "os.startfile")) or event in {
        "os.system", "os.exec", "os.posix_spawn", "os.link", "os.symlink", "os.mkdir", "os.rmdir",
        "os.remove", "os.rename", "os.truncate", "os.utime", "os.chmod", "os.chown",
    }:
        raise PermissionError("offline review")
    if event == "open" and args[2] & (
        os.O_CREAT | os.O_TRUNC | os.O_WRONLY | os.O_RDWR | os.O_APPEND
    ):
        raise PermissionError("read only")


def _info(path: Path) -> os.stat_result:
    info = path.lstat()
    _require(not stat.S_ISLNK(info.st_mode))
    _require(not (getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT))
    return info


def _folder(parent: Path, *parts: str) -> Path:
    for name in parts:
        parent /= name
        _require(stat.S_ISDIR(_info(parent).st_mode))
    return parent


def _profile() -> Path:
    if sys.platform != "win32":
        raise ValueError("Windows required")
    _require(
        sys.implementation.name == "cpython" and sys.version_info[:2] == (3, 12)
        and sys.maxsize > 2**32
        and bool(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode)
    )
    folder = ctypes.create_unicode_buffer(260)
    _require(ctypes.windll.shell32.SHGetFolderPathW(None, 0x001C, None, 0, folder) == 0)
    local = Path(folder.value)
    _require(local.is_absolute() and local == Path(os.environ.get("LOCALAPPDATA", "")))
    _require(len(local.drive) == 2 and ctypes.windll.kernel32.GetDriveTypeW(local.anchor) == 3)
    return _folder(Path(local.anchor), *local.parts[1:])


def _checkout(local: Path) -> Path:
    root = SCRIPT.parents[2]
    _require(root.parent == local)
    _require(re.fullmatch(r"M4-Review-[0-9a-f]{32}", root.name) is not None)
    backend = _folder(local, root.name, "backend")
    _require(SCRIPT == _folder(backend, "scripts") / "windows_m4_review.py")
    _require(stat.S_ISREG(_info(SCRIPT).st_mode))
    return backend


def _claims(local: Path) -> None:
    once = local / MARKER
    started = once.with_suffix(".started")
    for path in (once, started):
        info = _info(path)
        _require(stat.S_ISREG(info.st_mode) and info.st_nlink == 2 and info.st_size == len(CAPTURE))
    _require(once.samefile(started) and once.read_bytes() == CAPTURE)


def _original(local: Path) -> Path:
    found = []
    for path in local.iterdir():
        if not re.fullmatch(r"M4-[0-9a-f]{32}", path.name):
            continue
        try:
            backend = _folder(local, path.name, "backend")
            _folder(backend, "data", "m4-pilot")
        except FileNotFoundError:
            continue
        found.append(backend)
    _require(len(found) == 1)
    return found[0]


def _packages(backend: Path) -> Path:
    venv = _folder(backend, ".venv")
    config = venv / "pyvenv.cfg"
    info = _info(config)
    _require(stat.S_ISREG(info.st_mode) and 0 < info.st_size <= 65536)
    lines = config.read_text(encoding="utf-8").splitlines()
    _require("include-system-site-packages = false" in lines)
    _require(any(re.fullmatch(r"version = 3\.12\.[0-9]+", line) for line in lines))
    return _folder(venv, "Lib", "site-packages")


def _counts(value: Any) -> bool:
    # The reviewer emits only counters and flags beneath its fixed result labels.
    if isinstance(value, dict):
        return all(
            isinstance(key, str) and re.fullmatch(r"[a-z_]+", key) and _counts(item)
            for key, item in value.items()
        )
    return type(value) in (bool, int) and 0 <= value <= 2**31 - 1


def main() -> int:
    stage = "arguments"
    try:
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            _require(len(sys.argv) == 1)
            stage = "host"
            sys.addaudithook(_offline)
            local = _profile()
            stage = "checkout"
            backend = _checkout(local)
            stage = "claims"
            _claims(local)
            stage = "discovery"
            original = _original(local)
            stage = "runtime"
            # Leave site disabled. No .pth processing, old application code or setup.
            sys.path.extend([str(backend), str(_packages(original))])
            from scripts.m4_pilot_review import review

            stage = "review"
            report = review(original)
            _require(report["scope"] == "m4_pilot_diagnosis" and report["status"] == "reviewed")
            _require(report["archive_comparison"] in ("consistent", "differences"))
            _require(_counts({k: v for k, v in report.items() if k not in {
                "scope", "status", "archive_comparison",
            }}))
            output = json.dumps(report, allow_nan=False)
    except (Exception, KeyboardInterrupt, SystemExit):
        print(json.dumps({"scope": "m4_windows_review", "status": "incomplete", "stage": stage}))
        return 2
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
