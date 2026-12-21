"""Accelerated offline cost and recovery exercise over synthetic M2 archives."""

import argparse
import json
import tempfile
from collections import Counter
from decimal import Decimal
from pathlib import Path
from threading import Event
from typing import Any

from sqlalchemy import event, select

from app.db import Base, make_engine
from app.market_data.archive import capture
from app.market_data.aud_quote import AudQuote, save_quote
from app.market_data.depth_storage import save_depth
from app.paper.history import Decision
from app.paper.ledger import entries, run
from app.paper.replay import Costs


def scenario(hours: int, *, paced: bool = False) -> tuple[list[bytes], tuple[Decision, ...]]:
    if not 1 <= hours <= 48:
        raise ValueError("expected 1 to 48 hours")
    start = 1_800_000_000_000
    db = make_engine("sqlite://")
    segments = []
    orders: list[Decision] = []
    try:
        Base.metadata.create_all(db)
        for hour in range(hours):
            left = start + hour * 3600000
            for n in range(180 if paced else 16):
                t = left + (10000 if paced else 225000) * n
                seq = len(orders)
                orders.append(
                    Decision(str(seq), "BTCUSDT", "sell" if n % 2 else "buy", "0.06", t + 10)
                )
                save_quote(db, AudQuote(t, t, "1.499", "1.500", "100", "100"))
                for i, stamp in enumerate((t, t + 300)):
                    save_depth(
                        db,
                        dict(
                            symbol="BTCUSDT",
                            update_id=2 * seq + i + 1,
                            event_ms=stamp,
                            received_ms=stamp + 1,
                            known_bid_levels=20,
                            known_ask_levels=20,
                            snapshot_limit_per_side=1000,
                            display_levels_per_side=20,
                            bids=[[str(Decimal("99.99") - j), "1"] for j in range(20)],
                            asks=[[str(100 + j), "1"] for j in range(20)],
                        ),
                        stamp + 3,
                    )
            segments.append(capture(db, "BTCUSDT", left, left + 3600000))
    finally:
        db.dispose()
    return segments, tuple(orders)


def exercise(hours: int) -> list[dict[str, Any]]:
    segments, plan = scenario(hours)
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        for bps in (10, 20, 50):
            costs = Costs(taker_bps=bps, fx_bps=bps)
            engine = make_engine(f"sqlite:///{Path(tmp) / f'cost-{bps}.db'}")
            pause = Event()
            middle = len(plan) // 2 + 1

            def interrupt(
                conn: Any,
                cursor: Any,
                sql: str,
                params: Any,
                ctx: Any,
                many: bool,
                middle: int = middle,
                pause: Event = pause,
            ) -> None:
                if sql.startswith("INSERT INTO paper_entries") and params[0] == middle:
                    pause.set()

            try:
                event.listen(engine, "after_cursor_execute", interrupt)
                stopped = run(engine, segments, plan, mode="new", costs=costs, shutdown=pause)
                if stopped.get("status") != "paused" or stopped["decisions"] != middle:
                    raise RuntimeError("pause not observed")
                event.remove(engine, "after_cursor_execute", interrupt)
                engine.dispose()
                result = run(engine, segments, plan, mode="resume", costs=costs)
                engine.dispose()
                if result != run(engine, segments, plan, mode="verify", costs=costs):
                    raise RuntimeError("verification mismatch")
                balance = result["balance"]
                if Decimal(balance["positions"]["BTCUSDT"]["quantity"]) != 0 or Decimal(
                    balance["cash_aud"]
                ) != 50 + Decimal(balance["realized_aud"]):
                    raise RuntimeError("unreconciled balance")
                with engine.connect() as conn:
                    reasons = Counter(
                        row["reason"]
                        for row in (
                            json.loads(item.record) for item in conn.execute(select(entries))
                        )
                        if row["status"] == "rejected"
                    )
                if sum(reasons.values()) != result["rejected"]:
                    raise RuntimeError("rejection mismatch")
                rows.append(dict(bps_per_leg=bps, reasons=dict(reasons), **result))
            finally:
                engine.dispose()
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hours", type=int, default=24)
    args = parser.parse_args()
    print(json.dumps({"synthetic_hours": args.hours, "scenarios": exercise(args.hours)}, indent=2))
