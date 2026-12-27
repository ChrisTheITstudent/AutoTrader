"""Verify the synthetic ML lab against a fresh rebuild of every ledger and fit."""

import json
import sys
from hashlib import sha256
from pathlib import Path
from typing import Any

from app.ml_lab.experiment import run

PIN = "58d777fc9e80f19f186f0dbaa53da623c25b5b834ff53de90ad98c9cccf05632"


def check() -> dict[str, Any]:
    generated = run().encode("ascii")
    reviewed = Path(__file__).resolve().parents[2] / "frontend" / "src" / "ml.json"
    if (sha256(generated).hexdigest() != PIN
            or reviewed.read_bytes().replace(b"\r\n", b"\n") != generated):
        raise ValueError("unverified ML comparison")
    data = json.loads(generated)
    for profile in data["profiles"]:
        for account in profile["accounts"]:
            account.pop("cases")
    return dict(scope="synthetic_ml", status="verified", sha256=PIN, **data)


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("This synthetic study takes no arguments.")
    try:
        print(json.dumps(check(), sort_keys=True))
    except (OSError, ValueError):
        raise SystemExit("Study unavailable. Check the complete reviewed copy.") from None
