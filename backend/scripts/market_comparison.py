"""Rebuild the bundled synthetic comparison in memory and check the reviewed version."""

import json
import sys
from collections import Counter
from hashlib import sha256
from pathlib import Path

from app.markets.comparison import bundle
from app.markets.example import example


def check() -> dict[str, object]:
    text = bundle(example())
    saved = Path(__file__).resolve().parents[2] / "frontend" / "src" / "markets.json"
    if saved.read_bytes().replace(b"\r\n", b"\n") != text.encode("ascii"):
        raise ValueError("synthetic comparison mismatch")
    data = json.loads(text)
    frames = data["frames"]
    counts = Counter(row["status"] for frame in frames for row in frame["rows"])
    return dict(
        scope="m12_synthetic_comparison",
        status="verified",
        frames=len(frames),
        rows=sum(counts.values()),
        counts=dict(counts),
        initial_aud=data["initial"],
        orders=data["orders"],
        credit=data["credit"],
        sha256=sha256(text.encode()).hexdigest(),
    )


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("This offline check takes no arguments.")
    try:
        print(json.dumps(check(), sort_keys=True))
    except (OSError, ValueError):
        raise SystemExit("Comparison unavailable. Check the complete M12 checkout.") from None
