"""Check up to 1,000 closed minutes. --apply opts in to public REST repair."""

import argparse
import asyncio
import json
from typing import Any

import httpx
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from app.config import Settings
from app.db import make_engine, record_event
from app.market_data.coverage import candle_coverage
from app.market_data.models import MINUTE_MS, FeedError, integer
from app.market_data.reference_models import PAIRS
from app.market_data.source import BinancePublicSource, MarketSource, now_ms
from app.market_data.storage import save_closed


async def repair(
    engine: Engine, source: MarketSource, symbol: str, minutes: int, end: int, *, apply: bool
) -> dict[str, Any]:
    if (
        symbol not in PAIRS
        or not 1 <= minutes <= 1000
        or integer(end) > now_ms()
        or end % MINUTE_MS
        or end < minutes * MINUTE_MS
    ):
        raise FeedError("invalid_repair_window")
    before = candle_coverage(engine, symbol, minutes, end)
    report = {"apply": apply, "before": before, "after": before}
    ranges = before["missing_ranges"]
    if not apply or not ranges:
        return report
    first = ranges[0]["start_ms"]
    stop = ranges[-1]["end_exclusive_ms"]
    count = (stop - first) // MINUTE_MS
    details = {
        "symbol": symbol,
        "start_ms": first,
        "end_ms": stop,
        "missing": before["missing_candles"],
    }
    record_event(engine, "market.repair_requested", details)
    try:
        await source.discover((symbol,))
        page = await source.history_range(symbol, first, stop - MINUTE_MS, count)
        if len(page) != count or any(
            c.symbol != symbol or not c.closed or c.open_ms != first + index * MINUTE_MS
            for index, c in enumerate(page)
        ):
            raise FeedError("incomplete_repair_page")
        missing = {
            t for gap in ranges for t in range(gap["start_ms"], gap["end_exclusive_ms"], MINUTE_MS)
        }
        save_closed(engine, [c for c in page if c.open_ms in missing])
        after = candle_coverage(engine, symbol, minutes, end)
        report["after"] = after
        record_event(
            engine, "market.repair_checked", {**details, "remaining": after["missing_candles"]}
        )
        return report
    except Exception as exc:
        record_event(engine, "market.repair_failed", {**details, "error": type(exc).__name__})
        raise


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--symbol", choices=sorted(PAIRS), required=True)
    parser.add_argument("--minutes", type=int, default=60)
    parser.add_argument("--end-ms", type=int, help="Exclusive UTC minute boundary in milliseconds")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    end = args.end_ms if args.end_ms is not None else now_ms() // MINUTE_MS * MINUTE_MS
    engine = make_engine(Settings().database_url)
    try:
        result = asyncio.run(
            repair(engine, BinancePublicSource(), args.symbol, args.minutes, end, apply=args.apply)
        )
        print(json.dumps(result, indent=2))
        return 0 if result["after"]["complete_in_window"] else 1
    except (FeedError, SQLAlchemyError, httpx.HTTPError, ValueError) as exc:
        print(
            json.dumps(
                {
                    "error": exc.reason if isinstance(exc, FeedError) else type(exc).__name__,
                    "retry_after": exc.retry_after if isinstance(exc, FeedError) else None,
                }
            )
        )
        return 1
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
