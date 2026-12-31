"""An offline, aggregate-only report from a detached, verified paper history."""

import json
from collections.abc import Callable
from pathlib import Path

from app.forward.accounts import Forward
from app.forward.inputs import Evidence, Row
from app.forward.store import require
from app.horizons.comparison import Comparison
from app.horizons.stationary import replay

TEMPLATE = Path(__file__).with_suffix(".html")
OUTPUT = "Horizon-Comparison.html"


def render(report: Row, template: str) -> bytes:
    require(report.get("scope") == "m13_horizon_comparison" and report["version"] == 1
            and report["credit"] == 0 and report["source"] in ("synthetic", "paused_copy"))
    require(template.count("__REPORT_JSON__") == 1)
    payload = json.dumps(report, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    # A JSON string must never close the inert script element.
    return template.replace("__REPORT_JSON__", payload.replace("<", "\\u003c")).encode("utf-8")


def compare(root: Path, now: int, progress: Callable[[int], None]) -> Row:
    matrix = Comparison()

    def step(run: Forward, ev: Evidence, result: Row) -> None:
        matrix.step(run, ev, result)
        if matrix.count % 250 == 0:
            progress(matrix.count)

    verified = replay(root, now, step)
    require(verified.run is matrix.run and not verified.active and not verified.failed)
    return matrix.report("paused_copy")
