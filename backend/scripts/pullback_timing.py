"""Move the same synthetic dip relative to the decision clock. No runtime settings."""

import sys

from app.midnight.tape import wire
from scripts.pullback_duration import STARTS, check

if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("synthetic pullback timing comparison takes no arguments")
    results = [dict(dip_ms=start, **check(start=start)) for start in STARTS]
    sys.stdout.buffer.write(wire(results) + b"\n")
