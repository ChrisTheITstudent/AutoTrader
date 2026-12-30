"""Compare the two paper engines before any continuation claim or feed connection.

The supervised caller verifies its own checkout, holds both parent copies and
supplies a complete review of the checkpoint. The probe loads the pinned original
reader in a separate interpreter. No state, paths or digests go to the console.
"""

import hashlib
import os
import re
import subprocess
import sys
from collections import deque
from dataclasses import fields, is_dataclass
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from app.horizons.reader import Follower


def _exact(value: Any) -> tuple[str, str, Any]:
    """Tag types and make unordered collections independent of the hash seed."""
    kind = type(value)
    payload: Any
    if value is None or kind in (str, bytes, int, bool):
        payload = value
    elif kind is float:
        payload = value.hex()
    elif kind is Decimal:
        payload = tuple(value.as_tuple())
    elif kind is deque:
        payload = value.maxlen, tuple(map(_exact, value))
    elif kind in (tuple, list):
        payload = tuple(map(_exact, value))
    elif kind in (set, frozenset):
        payload = sorted(map(_exact, value), key=repr)
    elif kind is dict:
        payload = sorted(((_exact(k), _exact(v)) for k, v in value.items()), key=repr)
    elif is_dataclass(value):
        payload = [(f.name, _exact(getattr(value, f.name))) for f in fields(value)]
    elif kind.__module__.startswith("app."):
        payload = _exact(vars(value))
    else:
        raise ValueError("unrecognised paper state")
    return kind.__module__, kind.__qualname__, payload


def _state(reader: "Follower") -> bytes:
    boundary = (reader.revision, reader.identity, reader.head, reader.prior, reader.at,
                reader.seq, reader.tail, reader.active, reader.restart, reader.failed, reader.run)
    return hashlib.sha256(repr(_exact(boundary)).encode("utf-8")).digest()


def _offline(allowed: str) -> None:
    writes = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC

    def audit(event: str, args: tuple[Any, ...]) -> None:
        if (event.startswith(("socket.", "subprocess.", "os.startfile", "os.spawn", "os.exec",
                              "os.posix_spawn", "sqlite3.load_", "sqlite3.enable_"))
                or event in {"os.system", "os.remove", "os.rename", "os.mkdir", "os.link",
                             "os.symlink", "os.rmdir", "os.truncate", "os.utime", "os.chmod",
                             "os.chown", "os.setxattr", "os.removexattr"}
                or (event == "open" and args[2] & writes)
                or (event == "sqlite3.connect" and args[0] != allowed)):
            raise PermissionError("offline comparison")

    sys.addaudithook(audit)


def _probe() -> None:
    # Only standard library modules have loaded. Never put the newer source or
    # the earlier environment on this interpreter's search path.
    packages, source, revision, clock = sys.argv[1:]
    original = Path.cwd()
    root = original.parents[1]/source
    if (source != "AutoTrader-M13-Trial-A" or sys.stdin.isatty()
            or not (sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode)):
        raise ValueError
    expected = sys.stdin.buffer.read(33)
    if len(expected) != 32:
        raise ValueError
    _offline((root/"ledger.db").as_uri()+"?mode=ro")
    sys.path.extend([str(original), packages])
    from app.horizons.reader import Follower
    from scripts.windows_forward import _supervised

    reader = Follower(root, lambda *_: None, revision)
    while not reader.poll(int(clock)):
        if reader.seq >= reader.tail or sys.platform == "win32" and not _supervised():
            raise ValueError
    if _state(reader) != expected:
        raise ValueError
    sys.stdout.buffer.write(b"match")


def _original(checkout: Path, revision: str) -> tuple[Path, int, int]:
    from scripts.windows_forward import _plain, _require
    from scripts.windows_observer import _verify

    found = []
    for root in checkout.parent.iterdir():
        if root == checkout or not re.fullmatch("Forward-[0-9a-f]{32}", root.name):
            continue
        try:
            info = _plain(root, directory=True)
            _plain(root/".git", directory=True)
            _verify(root, revision, prepared=True)
        except (ValueError, OSError, subprocess.SubprocessError):
            continue
        found.append((root, info.st_dev, info.st_ino))
    _require(len(found) == 1)
    lock = checkout/"backend/requirements.lock"
    _require(_plain(lock).st_size > 0 and lock.read_bytes() ==
             (found[0][0]/"backend/requirements.lock").read_bytes())
    return found[0]


def compare(checkout: Path, parent: "Follower", now: int) -> None:
    """Fail closed unless a fresh replay of the original matches the full checkpoint."""
    from scripts import windows_observer as guard
    from scripts.windows_ancestry import CHECKPOINT, REVISION, SOURCE
    from scripts.windows_forward import _require

    parent.guard()
    _require(checkout.is_absolute() and parent.root == checkout.parent/CHECKPOINT
             and parent.revision == REVISION and type(now) is int and 0 < parent.at <= now
             and parent.active and not parent.restart and not parent.run.failed
             and parent.seq == parent.tail == parent.run.count+2 and parent.run.count > 0)
    original = _original(checkout, REVISION)
    backend = checkout/"backend"
    result = subprocess.run(
        [sys.executable, *guard.FLAGS, str(backend/"scripts/compare_ancestry.py"),
         str(backend/".venv/Lib/site-packages"), SOURCE, REVISION, str(now)],
        cwd=original[0]/"backend", env=guard._environment(), input=_state(parent),
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=900,
    )
    _require(result.returncode == 0 and result.stdout == b"match")
    _require(_original(checkout, REVISION) == original)
    parent.guard()


if __name__ == "__main__":
    try:
        _probe()
    except BaseException:
        raise SystemExit(2) from None
