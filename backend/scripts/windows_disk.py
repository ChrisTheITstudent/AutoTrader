"""Optional local Windows disk counters. The caller owns the thread and sampling interval."""

import ctypes as c
import re
import sys
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager, suppress

_Readings = tuple[int | None, int | None, int | None]
_Reader = Callable[[], _Readings]
_SYSTEM32 = 0x800  # LOAD_LIBRARY_SEARCH_SYSTEM32
_DOUBLE = 0x200 | 0x8000  # PDH_FMT_DOUBLE | PDH_FMT_NOCAP100


class _Value(c.Structure):
    # PDH_FMT_COUNTERVALUE on Win64. The double occupies the full eight-byte union.
    _fields_ = [("status", c.c_uint32), ("number", c.c_double)]


def _missing() -> _Readings:
    return None, None, None


def _open(drive: str, stack: ExitStack) -> _Reader:
    if (sys.platform != "win32" or c.sizeof(c.c_void_p) != 8
            or type(drive) is not str or not re.fullmatch("[A-Za-z]:", drive)):
        return _missing
    drive = drive.upper()
    kind = c.WinDLL("kernel32.dll", winmode=_SYSTEM32).GetDriveTypeW
    kind.argtypes = (c.c_wchar_p,)
    kind.restype = c.c_uint32
    if kind(drive+"\\") != 3:  # DRIVE_FIXED
        return _missing

    pdh = c.WinDLL("pdh.dll", winmode=_SYSTEM32)
    out = c.POINTER(c.c_void_p)
    opening = pdh.PdhOpenQueryW
    opening.argtypes = (c.c_wchar_p, c.c_size_t, out)
    opening.restype = c.c_int32
    add = pdh.PdhAddEnglishCounterW
    add.argtypes = (c.c_void_p, c.c_wchar_p, c.c_size_t, out)
    add.restype = c.c_int32
    collect = pdh.PdhCollectQueryData
    collect.argtypes = (c.c_void_p,)
    collect.restype = c.c_int32
    formatted = pdh.PdhGetFormattedCounterValue
    formatted.argtypes = (c.c_void_p, c.c_uint32, c.POINTER(c.c_uint32), c.POINTER(_Value))
    formatted.restype = c.c_int32
    close = pdh.PdhCloseQuery
    close.argtypes = (c.c_void_p,)
    close.restype = c.c_int32

    query = c.c_void_p()
    if opening(None, 0, c.byref(query)) != 0 or not query.value:
        return _missing

    def release() -> None:
        # Closing a query releases its counters. An optional probe cannot mask a paper stop.
        with suppress(Exception):
            close(query)
        query.value = None

    stack.callback(release)

    def counter(name: str) -> c.c_void_p | None:
        handle = c.c_void_p()
        path = rf"\LogicalDisk({drive})\{name}"
        if add(query, path, 0, c.byref(handle)) != 0 or not handle.value:
            return None
        return handle

    reads = counter("Avg. Disk sec/Read")
    writes = counter("Avg. Disk sec/Write")
    queue = counter("Current Disk Queue Length")
    if all(handle is None for handle in (reads, writes, queue)):
        return _missing

    def value(handle: c.c_void_p | None, *, seconds: bool) -> int | None:
        if handle is None:
            return None
        sample = _Value()
        if (formatted(handle, _DOUBLE, None, c.byref(sample)) != 0
                or sample.status not in (0, 1)):  # VALID_DATA or NEW_DATA
            return None
        number = sample.number
        if seconds:
            return round(number*1000) if 0 <= number <= 120 else None
        return int(number) if 0 <= number <= 65535 and number.is_integer() else None

    ready = False

    def read() -> _Readings:
        nonlocal ready
        previous, ready = ready, False
        try:
            if not query.value or collect(query) != 0:
                return _missing()
            ready = True
            # A failed collection also breaks the interval. Never substitute zero latency.
            return (value(reads, seconds=True) if previous else None,
                    value(writes, seconds=True) if previous else None,
                    value(queue, seconds=False))
        except Exception:
            ready = False
            return _missing()

    return read


@contextmanager
def drive_counters(drive: str) -> Iterator[_Reader]:
    """Yield a local reader for read ms, write ms and current disk queue length."""
    with ExitStack() as stack:
        try:
            read = _open(drive, stack)
        except Exception:
            read = _missing
        yield read
