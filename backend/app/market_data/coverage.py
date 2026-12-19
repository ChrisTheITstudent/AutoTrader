"""Inspect stored closed-minute coverage without claiming full archival completeness."""
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.db import MarketCandle
from app.market_data.models import MINUTE_MS, SOURCE


def candle_coverage(engine: Engine, symbol: str, minutes: int, timestamp: int) -> dict[str, Any]:
    """Only the requested bounded window of already-closed intervals is inspected."""
    end = timestamp // MINUTE_MS * MINUTE_MS
    start = end - minutes * MINUTE_MS
    with Session(engine) as session:
        opens = set(session.scalars(select(MarketCandle.open_ms).where(
            MarketCandle.source == SOURCE,
            MarketCandle.symbol == symbol,
            MarketCandle.interval == "1m",
            MarketCandle.open_ms >= start,
            MarketCandle.open_ms < end,
        )))
    missing: list[dict[str, int]] = []
    for minute in range(start, end, MINUTE_MS):
        if minute not in opens:
            if missing and missing[-1]["end_exclusive_ms"] == minute:
                missing[-1]["end_exclusive_ms"] += MINUTE_MS
                missing[-1]["missing_candles"] += 1
            else:
                missing.append({
                    "start_ms": minute, "end_exclusive_ms": minute + MINUTE_MS,
                    "missing_candles": 1,
                })
    count = sum(item["missing_candles"] for item in missing)
    return {
        "source": SOURCE, "symbol": symbol, "interval": "1m",
        "window_start_ms": start, "window_end_exclusive_ms": end,
        "expected_candles": minutes, "stored_candles": minutes - count,
        "missing_candles": count, "complete_in_window": count == 0,
        "missing_ranges": missing,
    }
