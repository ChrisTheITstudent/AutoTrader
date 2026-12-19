import time
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.db import MarketCandle
from app.market_data.models import INTERVAL, SOURCE, Candle, FeedError


def latest_open(engine: Engine, symbol: str) -> int | None:
    with Session(engine) as session:
        result = session.scalar(select(func.max(MarketCandle.open_ms)).where(
            MarketCandle.source == SOURCE, MarketCandle.symbol == symbol,
            MarketCandle.interval == INTERVAL,
        ))
        return int(result) if result is not None else None


def save_closed(
    engine: Engine, candles: list[Candle], method: Literal["rest", "websocket"] = "rest",
) -> None:
    if any(not c.closed for c in candles):
        raise FeedError("unfinished_candle")
    if not candles:
        return
    ingested_ms = time.time_ns() // 1_000_000
    rows = [{
        "source": SOURCE, "symbol": c.symbol, "interval": INTERVAL,
        "open_ms": c.open_ms, "close_ms": c.close_ms, "open": c.open,
        "high": c.high, "low": c.low, "close": c.close, "volume": c.volume,
        "quote_volume": c.quote_volume, "trades": c.trades,
        "ingested_ms": ingested_ms, "ingest_method": method,
    } for c in candles]
    with Session(engine) as session, session.begin():
        factory = pg_insert if engine.dialect.name == "postgresql" else sqlite_insert
        statement = factory(MarketCandle).on_conflict_do_nothing(
            index_elements=["source", "symbol", "interval", "open_ms"]
        )
        session.execute(statement, rows)


def recent_candles(engine: Engine, symbol: str, limit: int) -> list[dict[str, Any]]:
    with Session(engine) as session:
        rows = list(session.scalars(
            select(MarketCandle).where(
                MarketCandle.source == SOURCE, MarketCandle.symbol == symbol,
                MarketCandle.interval == INTERVAL,
            ).order_by(MarketCandle.open_ms.desc()).limit(limit)
        ))
        return [{
            "source": c.source, "symbol": c.symbol, "interval": c.interval,
            "open_ms": c.open_ms, "close_ms": c.close_ms, "open": c.open,
            "high": c.high, "low": c.low, "close": c.close, "volume": c.volume,
            "quote_volume": c.quote_volume, "trades": c.trades,
            "ingested_ms": c.ingested_ms, "ingest_method": c.ingest_method,
        } for c in reversed(rows)]
