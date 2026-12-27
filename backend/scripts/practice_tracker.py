"""Publish a finite, fixed synthetic replay. No broker, data client or training loop."""

import sqlite3
import sys
import time

from app.config import Settings
from app.main import require_practice
from app.tracker import STEP_MS, TOTAL, advance, initialise, read, schedule


def publish(new: bool = False) -> None:
    require_practice(Settings())
    cuts = schedule()
    initialise()
    tip = read(cuts, recover=True)
    if new and not tip.complete:
        raise ValueError("new run requires a completed predecessor")
    while new or not tip.complete:
        now = time.time_ns() // 1_000_000
        if tip.times:
            remaining = tip.times[-1] + STEP_MS - now
            if remaining > STEP_MS:
                raise ValueError("clock moved backwards")
            if remaining > 0:
                time.sleep(remaining / 1000)
                continue
        tip = advance(cuts, tip, now, new=new)
        new = False
        print(f"Synthetic run {tip.run} | {len(tip.times)}/{TOTAL} | zero credit", flush=True)
    print("Synthetic replay complete. Use --new for another independent replay.")


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--new"]):
        raise SystemExit("Use no arguments to start or resume. Use --new after completion.")
    try:
        publish(bool(sys.argv[1:]))
    except KeyboardInterrupt:
        raise SystemExit("Paused. Run again without arguments to verify and resume.") from None
    except (ValueError, OSError, sqlite3.Error):
        raise SystemExit("Tracker unavailable. Preserve the practice file and check the guide.") \
            from None
