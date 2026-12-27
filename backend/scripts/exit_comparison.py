"""Rebuild synthetic exit comparisons from scratch, verifying the dashboard evidence."""

import json
import sys
from hashlib import sha256
from pathlib import Path
from typing import Any

from app.exits.experiment import run


def check() -> dict[str, Any]:
    reviewed = Path(__file__).resolve().parents[2] / "frontend" / "src" / "exits.json"
    generated = run().encode("ascii")
    if reviewed.read_bytes().replace(b"\r\n", b"\n") != generated:
        raise ValueError("unverified synthetic study")
    study = json.loads(generated)
    return dict(
        scope="synthetic_exits",
        status="verified",
        initial=study["initial"],
        credit=study["credit"],
        sha256=sha256(generated).hexdigest(),
        profiles=[
            dict(name=p["name"], ml=p["ml"], summary=p["summary"]) for p in study["profiles"]
        ],
    )


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("This synthetic exercise takes no arguments.")
    try:
        print(json.dumps(check(), sort_keys=True))
    except (ValueError, OSError):
        raise SystemExit("Exit comparison unavailable. Check the complete reviewed copy.") from None
