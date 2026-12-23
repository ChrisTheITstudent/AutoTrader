"""Local AUD realised P&L export for completed, verified replays only."""

import argparse
import json
from bisect import bisect_right
from decimal import Decimal, localcontext
from pathlib import Path
from typing import Any

from app.paper.history import Decision, History, simulate
from app.paper.ledger import DEFAULT_COSTS, run
from app.paper.venue import Rules

MINUTE = 60_000
WEEK = MINUTE * 10080
PERIODS = {"minute": MINUTE, "hour": MINUTE * 60, "week": WEEK}
Row = dict[str, Any]


def summarize(events: list[Row], start: int) -> Row:
    clocks = [e["clock_ms"] for e in events]
    if not clocks or clocks != sorted(clocks) or clocks[0] < start:
        raise ValueError("Invalid replay timeline")
    end = clocks[-1]
    values = [Decimal(0)] + [Decimal(e["after"]["realized_aud"]) for e in events]
    flat = [True] + [
        all(Decimal(p["quantity"]) == 0 for p in e["after"]["positions"].values())
        for e in events
    ]
    with localcontext() as ctx:
        ctx.prec = 60
        # Windows are (end - duration, end]. Equal timestamps settle together.
        actual = {
            key: str(values[-1] - values[bisect_right(clocks, end - duration)])
            if end - start >= duration
            else None
            for key, duration in PERIODS.items()
        }
        pace = None
        if end - start >= WEEK * 8:
            boundaries = [bisect_right(clocks, end - i * WEEK) for i in range(9)]
            if all(flat[i] for i in boundaries):
                pace = {
                    key: str((values[-1] - values[boundaries[-1]]) * duration / (8 * WEEK))
                    for key, duration in PERIODS.items()
                }
    return {
        "format": "autotrader.paper.realized.v1",
        "start_ms": start,
        "end_ms": end,
        "realized_aud": actual,
        "pace_aud": pace,
        "open_inventory": not flat[-1],
    }


def profit_report(
    result: Row, segments: list[bytes], orders: tuple[Decision, ...], rules: dict[str, Rules] | None
) -> Row:
    if result.get("status") or result.get("decisions") != len(orders) or not orders:
        raise ValueError("A complete verified replay is required")
    # Use the same immutable inputs as verify. No second read of a mutable ledger.
    rows = [json.loads(r) for r in simulate(History(segments), orders, DEFAULT_COSTS, rules)]
    if rows[-1]["after"] != result["balance"]:
        raise ValueError("Recomputed balance mismatch")
    return summarize(rows, orders[0].decision_ms)


def cost_drill(path: Path) -> Row:
    """Verify an existing owner exercise in SQLite read-only mode."""
    from sqlalchemy import create_engine

    from scripts.paper_endurance import scenario

    path = path.resolve(strict=True)
    if not path.is_file() or path.suffix != ".db":
        raise ValueError("Expected a completed owner paper.db")
    segments, orders = scenario(1, paced=True)
    engine = create_engine("sqlite:///" + path.as_uri() + "?mode=ro&uri=true")
    try:
        result = run(engine, segments, orders, mode="verify")
        return profit_report(result, segments, orders, None) | {"synthetic_cost_drill": True}
    finally:
        engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Export an existing synthetic owner cost drill")
    parser.add_argument("ledger", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    report = cost_drill(args.ledger)
    with args.destination.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2)
