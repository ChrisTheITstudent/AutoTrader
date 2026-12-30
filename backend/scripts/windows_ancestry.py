"""Hold interrupted histories read-only while a separate paper segment is open."""

import ctypes
import os
import stat
import sys
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path

from scripts.windows_forward import StopPresent, _pin, _plain, _require, ancestors
from scripts.windows_observer import _profile

SOURCE = "AutoTrader-M13-Trial-A"
CHECKPOINT = "AutoTrader-M13-Trial-A-Checkpoint"
REVISION = "26c969357f8e4648e994515f7a4d17db63175a21"
_EARLIER = "df318627e1a421d64ba4dbb1771986f0cb44507c"
_FILES = ("RUN.lock", "ANCHOR", "ledger.db", "market.db", "depth.db")


def stopped(base: Path) -> bool:
    """Check even a dangling STOP. Only a missing marker counts as absent."""
    for name in ancestors(base):
        root = base/name
        _plain(root, directory=True)
        try:
            (root/"STOP").lstat()
        except FileNotFoundError:
            continue
        return True
    return False


def _open(path: Path) -> int:
    """Transfer ownership of a non-inherited, read-share-only handle to the CRT."""
    if sys.platform != "win32":
        raise ValueError("Windows required")
    import msvcrt
    from ctypes import wintypes as w

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = (w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE)
    create.restype = w.HANDLE
    # GENERIC_READ, FILE_SHARE_READ, OPEN_EXISTING, FILE_FLAG_OPEN_REPARSE_POINT.
    handle = create(str(path), 0x80000000, 1, None, 3, 0x00200000, None)
    if handle in (None, w.HANDLE(-1).value):
        raise OSError("paper ancestor inaccessible")
    try:
        return msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY | os.O_NOINHERIT)
    except BaseException:
        kernel.CloseHandle(w.HANDLE(handle))
        raise


def _stamp(info: os.stat_result) -> tuple[int, int, int, int]:
    _require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size > 0)
    _require(not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


@contextmanager
def hold_file(path: Path) -> Iterator[None]:
    """Prevent changes to the completed external claim during verification and use."""
    _require(sys.platform == "win32" and ".." not in path.parts and path.is_relative_to(_profile()))
    parents = {p: _plain(p, directory=True) for p in reversed(path.parents)}
    before = _stamp(_plain(path))
    fd = _open(path)
    try:
        def verify() -> None:
            for parent, original in parents.items():
                _require(os.path.samestat(original, _plain(parent, directory=True)))
            _require(_stamp(_plain(path)) == before == _stamp(os.fstat(fd)))

        verify()
        yield
        verify()
    finally:
        os.close(fd)


@contextmanager
def protect(base: Path) -> Iterator[Callable[[], None]]:
    """Keep both parent copies stationary and exclude both earlier writers.

    The caller verifies contents and performs replay inside this scope. A failed
    guard permanently retires this scope. Never seal or repair an ancestor.
    """
    _require(sys.platform == "win32" and base == _profile())
    roots = ancestors(base)
    archives = roots[2:]
    parents = (*reversed(base.parents), base, *(base/name for name in roots))
    directories = {p: _plain(p, directory=True) for p in parents}
    _require(len({(s.st_dev, s.st_ino) for s in directories.values()}) == len(parents))

    def check_folders() -> None:
        for path, before in directories.items():
            current = _plain(path, directory=True)
            _require(os.path.samestat(before, current))
        if stopped(base):
            raise StopPresent
        for name in ancestors(base):
            root = base/name
            _require(directories[root].st_mtime_ns == _plain(root, directory=True).st_mtime_ns)
        for name in (SOURCE, CHECKPOINT):
            _require({p.name for p in (base/name).iterdir()} == set(_FILES))

    check_folders()
    files = {base/name/file: _stamp(_plain(base/name/file))
             for name in roots for file in (_FILES if name not in archives else ("RUN.lock",))}
    _require(len({stamp[:2] for stamp in files.values()}) == len(files))
    with ExitStack() as stack:
        held: dict[Path, int] = {}
        for path, before in files.items():
            fd = _open(path)
            stack.callback(os.close, fd)
            _require(_stamp(os.fstat(fd)) == before)
            held[path] = fd
        active = True

        def guard() -> None:
            nonlocal active
            _require(active)
            active = False
            check_folders()
            for path, descriptor in held.items():
                _require(_stamp(_plain(path)) == files[path] == _stamp(os.fstat(descriptor)))
                if path.name == "RUN.lock":
                    revision = _EARLIER if path.parent.name in archives else REVISION
                    os.lseek(descriptor, 0, os.SEEK_SET)
                    _require(os.read(descriptor, 128) == _pin(revision))
            if stopped(base):
                raise StopPresent
            active = True

        try:
            guard()
            yield guard
            guard()
        finally:
            active = False
