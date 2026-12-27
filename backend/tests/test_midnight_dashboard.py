"""Rebuild the offline viewer from the M4/M6 evidence, with no browser or service."""

import hashlib
import json
from pathlib import Path

from scripts.midnight_dashboard import snapshot

SOURCE = Path(__file__).resolve().parents[2] / "frontend" / "src"


def test_midnight_view_is_exactly_the_verified_comparison() -> None:
    generated = snapshot()
    bundled = (SOURCE / "midnight.json").read_bytes().replace(b"\r\n", b"\n")
    assert generated == bundled
    pin = hashlib.sha256(generated).hexdigest()
    assert f"const pin = '{pin}'" in (SOURCE / "midnight.ts").read_text(encoding="utf-8")
    data = json.loads(generated)
    assert data["initial"] == "50.00" and data["credit"] == 0
    assert len(data["cases"]) == 14
    assert sum(len(item["points"]) for item in data["cases"]) == 257
    assert len({item["receipt"] for item in data["cases"]}) == 14
    for item in data["cases"]:
        points = item["points"]
        assert [p["seq"] for p in points] == list(range(1, len(points) + 1))
        assert points[0]["cash"] == "50.00"
        if item["complete"]:
            assert points[13]["at"] == points[14]["at"]
            assert points[13]["kind"] == points[20]["kind"] == "close"
            assert points[14]["kind"] == "mark"
            assert points[13]["equity"] == points[14]["opening"]
            assert points[14]["equity"] != points[13]["equity"]
            assert item["days"][1]["closing"] == points[20]["equity"]
        else:
            assert item["days"] == [] and item["reasons"]
            assert item["net"] is item["returnPct"] is item["drawdown"] is None
            last = points[-1]
            assert last["stop"] or last["suspended"] or (
                last["kind"] == "refusal" and last["equity"] is None
            )
