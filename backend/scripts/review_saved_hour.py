"""Recheck a completed portable hour offline. Never resume or rewrite a run."""

import argparse
import json
import re
from pathlib import Path

from scripts.extended_review import review
from scripts.review_evidence import Row, parse, require

ORIGINAL_HOUR = "46eaf2b6a11ba428054d6e87563e663fa1186881"


def recheck(folder: Path, expected: str) -> Row:
    require(re.fullmatch("[0-9a-f]{40}", expected) is not None)
    start = folder / "started.json"
    summary = folder / "hour-summary.json"
    exit_file = folder / "market.exit"
    require(start.stat().st_size <= 512 and summary.stat().st_size <= 65536)
    require(exit_file.stat().st_size == 1)
    initial, original, status = start.read_bytes(), summary.read_bytes(), exit_file.read_bytes()
    marker = parse(initial)
    require(marker == {"commit": expected, "stage": "preflight", "passed": False})
    require(marker["passed"] is False and status in (b"0", b"1"))
    saved = parse(original)
    checked = review(folder, int(status))
    # Only the original portable release predates the exposure block.
    prior = dict(checked)
    if expected == ORIGINAL_HOUR:
        del prior["exposure"]
    rebuilt = {
        "commit": expected,
        "stage": "complete",
        "passed": checked["passed"],
        "exit_code": int(status),
        "evidence": prior,
    }
    require(json.dumps(saved, sort_keys=True) == json.dumps(rebuilt, sort_keys=True))
    require((initial, original, status) == (
        start.read_bytes(), summary.read_bytes(), exit_file.read_bytes()
    ))
    return {**rebuilt, "evidence": checked}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("commit")
    args = parser.parse_args()
    try:
        result = recheck(args.folder, args.commit)
    except (ValueError, OSError, RecursionError, OverflowError):
        print("Review incomplete. Keep the original files private.")
        return 2
    print(json.dumps(result, indent=2, allow_nan=False))
    return int(not result["passed"])


if __name__ == "__main__":
    raise SystemExit(main())
