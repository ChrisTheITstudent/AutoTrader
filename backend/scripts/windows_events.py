"""Read only the presence of selected local System events before a paper fault."""

import ctypes
import sys
from collections.abc import Callable
from datetime import UTC, datetime

# Each selector pairs provider names with their own event IDs. No payload fields.
_SELECTORS = {
    "storage": (
        "Provider[@Name='disk'] and (EventID=7 or EventID=11 or EventID=51 or "
        "EventID=153 or EventID=157)",
        "Provider[@Name='storahci' or @Name='stornvme' or @Name='storport' or "
        "@Name='iaStorA' or @Name='iaStorAC' or @Name='iaStorAVC' or @Name='iaStorVD'] "
        "and EventID=129",
        "Provider[@Name='Ntfs' or @Name='Microsoft-Windows-Ntfs'] and "
        "(EventID=55 or EventID=98 or EventID=140)",
    ),
    "sleep_wake": (
        "Provider[@Name='Microsoft-Windows-Kernel-Power'] and "
        "(EventID=42 or EventID=107 or EventID=506 or EventID=507)",
        "Provider[@Name='Microsoft-Windows-Power-Troubleshooter'] and EventID=1",
    ),
    "clock_change": ("Provider[@Name='Microsoft-Windows-Kernel-General'] and EventID=1",),
    "resource_exhaustion": (
        "Provider[@Name='Microsoft-Windows-Resource-Exhaustion-Detector'] and EventID=2004",
    ),
}


def _utc(ticks: int) -> str:
    seconds, fraction = divmod(ticks, 10_000_000)
    stamp = datetime.fromtimestamp(seconds, UTC).strftime("%Y-%m-%dT%H:%M:%S")
    return f"{stamp}.{fraction:07d}Z"


def _reader() -> Callable[[str], bool | None]:
    if sys.platform != "win32":
        raise OSError("Windows only")
    from ctypes import wintypes as w

    # LOAD_LIBRARY_SEARCH_SYSTEM32. Do not search the checkout or the working directory.
    api = ctypes.WinDLL("wevtapi.dll", use_last_error=True, winmode=0x800)
    api.EvtQuery.argtypes = (w.HANDLE, w.LPCWSTR, w.LPCWSTR, w.DWORD)
    api.EvtQuery.restype = w.HANDLE
    api.EvtNext.argtypes = (w.HANDLE, w.DWORD, ctypes.POINTER(w.HANDLE), w.DWORD, w.DWORD,
                            ctypes.POINTER(w.DWORD))
    api.EvtNext.restype = w.BOOL
    api.EvtClose.argtypes = (w.HANDLE,)
    api.EvtClose.restype = w.BOOL

    def found(query: str) -> bool | None:
        event, count = w.HANDLE(), w.DWORD()
        # Local session, channel path, newest first. Never tolerate query errors.
        result = api.EvtQuery(None, "System", query, 0x201)
        if not result:
            return None
        try:
            try:
                ctypes.set_last_error(0)
                if api.EvtNext(result, 1, ctypes.byref(event), 25, 0, ctypes.byref(count)):
                    return True if count.value == 1 and event.value else None
                if ctypes.get_last_error() == 259 and not event.value and not count.value:
                    return False  # ERROR_NO_MORE_ITEMS is the sole negative result.
                return None
            finally:
                if event.value:
                    api.EvtClose(event)
        finally:
            api.EvtClose(result)

    return found


def recent_events(wall_ns: int) -> dict[str, bool | None]:
    """Use fault time, not shutdown time. Call only on a time-bounded diagnostic worker."""
    evidence: dict[str, bool | None] = dict.fromkeys(_SELECTORS)
    if type(wall_ns) is not int or wall_ns < 60_000_000_000:
        return evidence
    try:
        # Round inwards to the Windows clock's 100 ns units. Both limits are inclusive.
        start = _utc((wall_ns - 60_000_000_000 + 99) // 100)
        end = _utc(wall_ns // 100)
        window = f"TimeCreated[@SystemTime &gt;= '{start}' and @SystemTime &lt;= '{end}']"
        read = _reader()
    except Exception:
        return evidence
    for category, selectors in _SELECTORS.items():
        # Separate selectors keep each XPath expression below the Windows query limit.
        items = "".join(f'<Select Path="System">*[System[{window} and {selector}]]</Select>'
                        for selector in selectors)
        try:
            evidence[category] = read(f'<QueryList><Query Id="0">{items}</Query></QueryList>')
        except Exception:
            # A blocked or unsupported query must not erase evidence from other categories.
            continue
    return evidence
