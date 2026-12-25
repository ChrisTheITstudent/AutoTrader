"""One Windows public observation. Only the pinned launcher may initiate collection."""

import asyncio
import json
import os
import re
import sys
from asyncio import sleep
from collections.abc import Iterator
from contextlib import ExitStack
from pathlib import Path
from time import monotonic
from typing import Any

from sqlalchemy import URL, Engine, create_engine

from app.db import Base
from app.market_data.archive import capture
from app.market_data.depth_storage import save_depth
from app.market_data.source import now_ms
from app.risk.reconcile import MAX_ARCHIVE_BYTES
from app.risk.recording import Recorder
from scripts import risk_evidence
from scripts.m4_coverage import timing
from scripts.m4_public_feeds import SYMBOLS, observe_feeds
from scripts.windows_m4 import MARKER

SECONDS = 300
INTERVAL = 2
SCOPE = "m4_public_observation"
Report = dict[str, Any]


def _claim(revision: str) -> None:
    if (
        sys.platform != "win32" or os.environ.get("AUTOTRADER_M4_PILOT") != "1"
        or not re.fullmatch("[0-9a-f]{40}", revision)
        or Path.cwd().resolve() != risk_evidence.DATA_DIR.parent
    ):
        raise ValueError("unauthorised launch")
    marker = Path(os.environ["LOCALAPPDATA"]) / MARKER
    if marker.is_symlink() or marker.read_bytes() != revision.encode("ascii"):
        raise ValueError("invalid claim")
    # Exclusive across checkout copies, including a direct repeat of the child.
    os.link(marker, marker.with_suffix(".started"))


def _database(stack: ExitStack, path: Path) -> Engine:
    path.touch(mode=0o600, exist_ok=False)
    db = create_engine(URL.create("sqlite", database=str(path)), hide_parameters=True)
    stack.callback(db.dispose)
    Base.metadata.create_all(db)
    return db


def _checkpoint(
    db: Engine, logs: Path, t: int, books: list[Report | None], raw: bytes,
) -> None:
    # Keep the last complete sample even if archival or a later sample fails.
    pending = logs / "recording.next"
    risk_evidence._write(pending, raw)
    pending.replace(logs / "recording.partial")
    for book in books:
        if book is not None:
            save_depth(db, book, t)


async def _observe(db: Engine, periodic: Engine, logs: Path) -> tuple[int, int, bytes]:
    start = now_ms()
    origin = monotonic()
    deadline = asyncio.timeout(SECONDS)
    waiting = False
    slot = 0
    last = start - 1
    raw = b""
    try:
        async with deadline, observe_feeds(db, periodic) as feeds:
            recorder = Recorder(feeds)
            while (elapsed := monotonic() - origin) < SECONDS:
                delay = min(SECONDS, slot * INTERVAL) - elapsed
                if delay > 0:
                    waiting = True
                    await sleep(delay)
                    waiting = False
                    continue
                # Missed opportunities stay missing. Never move a receipt to a slot boundary.
                slot = int(elapsed // INTERVAL) + 1
                t = now_ms()
                if not last < t < start + SECONDS * 1000:
                    raise ValueError("invalid clock")
                # This isolated, orderless scenario has no pending orders or execution writer.
                # No yield between the decision and the exact same depth snapshot.
                recorder.sample(t, orders_known=True)
                books = [worker.snapshot(t)["book"] for worker in feeds.depth.workers]
                raw = recorder.export()
                await asyncio.to_thread(_checkpoint, db, logs, t, books, raw)
                last = t
            # A normal final wakeup must not race timeout cancellation during teardown.
            deadline.reschedule(None)
    except TimeoutError:
        if not deadline.expired() or not waiting:
            raise
    end = min(now_ms(), start + SECONDS * 1000)
    if not raw or end <= last or (logs / "recording.partial").read_bytes() != raw:
        raise ValueError("incomplete recording")
    return start, end, raw


def _chunks(db: Engine, symbol: str, start: int, end: int) -> Iterator[bytes]:
    try:
        yield capture(db, symbol, start, end)
    except ValueError as exc:
        if end - start <= 1 or str(exc) not in {
            "Archive limit exceeded. Split the time window.", "Archive byte limit exceeded",
        }:
            raise
        mid = (start + end) // 2
        yield from _chunks(db, symbol, start, mid)
        yield from _chunks(db, symbol, mid, end)


def _archives(db: Engine, start: int, end: int) -> list[bytes]:
    segments = []
    size = 0
    for symbol in SYMBOLS:
        for segment in _chunks(db, symbol, start, end):
            size += len(segment)
            if size > MAX_ARCHIVE_BYTES:
                raise ValueError("combined archive too large")
            segments.append(segment)
    return segments


def _review(
    raw: bytes, segments: list[bytes], revision: str, logs: Path,
) -> tuple[int, Report]:
    saved = risk_evidence.save("pilot", raw, segments, source="historical", revision=revision)
    pin = logs / "manifest.sha256"
    risk_evidence._write(pin, saved["manifest_sha256"].encode("ascii"))
    reopened = risk_evidence.load_pair("pilot", pin.read_text(encoding="ascii"))
    if reopened != (raw, segments, saved):
        raise ValueError("reopen mismatch")
    comparison = saved["comparison"]
    counts = timing(raw, segments)
    if any(counts[k] != comparison[k] for k in ("frames", "missing_frames")):
        raise ValueError("timeline disagreement")
    missed = SECONDS // INTERVAL - counts["frames"]
    if counts["complete_inputs"] == 0:
        code, status = 2, "incomplete"
    elif comparison["status"] != "consistent" or missed:
        code, status = 1, "differences"
    else:
        code, status = 0, "consistent"
    report = {
        "scope": SCOPE, "status": status, "local_reopen_verified": True,
        "budget_seconds": SECONDS, "missed_slots": missed, "timing": counts,
        "archive_comparison": comparison["status"],
        **{k: comparison[k] for k in (
            "unmatched_frames", "symbols_without_archived_depth", "mismatches",
            "recorded_conditions",
        )},
    }
    return code, report


def run(revision: str) -> tuple[int, Report]:
    stage = "launch"
    try:
        _claim(revision)
        stage = "storage"
        data = risk_evidence.DATA_DIR
        logs = data.parent / "logs"
        data.mkdir(mode=0o700)
        logs.mkdir(mode=0o700)
        with ExitStack() as stack:
            db = _database(stack, data / "observation.db")
            periodic = _database(stack, data / "periodic.db")
            stage = "observation"
            start, end, raw = asyncio.run(_observe(db, periodic, logs))
            # Workers and their offloaded writes must have stopped before the first export.
            stage = "archives"
            window = {"revision": revision, "start_ms": start, "end_ms": end}
            risk_evidence._write(logs / "window.json", json.dumps(window).encode("ascii"))
            segments = _archives(db, start, end)
        stage = "offline_comparison"
        code, report = _review(raw, segments, revision, logs)
        stage = "summary"
        risk_evidence._write(logs / "summary.json", json.dumps(report).encode("ascii"))
        return code, report
    except (Exception, KeyboardInterrupt):
        return 2, {"scope": SCOPE, "status": "incomplete", "stage": stage}


def main() -> int:
    if len(sys.argv) != 4 or sys.argv[1] != "--revision" or sys.argv[3] != "--once":
        code, report = 2, {"scope": SCOPE, "status": "incomplete", "stage": "arguments"}
    else:
        code, report = run(sys.argv[2])
    print(json.dumps(report, allow_nan=False))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
