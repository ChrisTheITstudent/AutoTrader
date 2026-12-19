import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from typing import Annotated, Any, Literal

from fastapi import FastAPI, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.config import Settings
from app.db import make_engine, recent_events, record_startup
from app.market_data.feed import MarketFeed
from app.market_data.micro_feed import MicroFeed
from app.market_data.micro_storage import recent_micro
from app.market_data.source import BinancePublicSource
from app.market_data.storage import recent_candles

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings or Settings()
    engine = make_engine(config.database_url)
    source = BinancePublicSource()
    feed = MarketFeed(
        engine, source, config.market_data_symbols,
        config.market_data_enabled, config.market_data_history_limit,
        config.market_data_stale_seconds,
    )

    micro = MicroFeed(
        engine, source, config.market_data_symbols, config.micro_data_enabled,
        config.market_data_stale_seconds, config.micro_retention_hours, config.micro_row_cap,
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        tasks: list[asyncio.Task[None]] = []
        try:
            # Schema is managed by Alembic. Fail closed if migrations have not run.
            record_startup(engine)
            if config.market_data_enabled:
                tasks.append(asyncio.create_task(feed.run()))
            if config.micro_data_enabled:
                tasks.append(asyncio.create_task(micro.run()))
            yield
        finally:
            for task in tasks:
                task.cancel()
            for task in tasks:
                with suppress(asyncio.CancelledError):
                    await task
            engine.dispose()

    app = FastAPI(title="AutoTrader AI", version="0.2.0", lifespan=lifespan)

    @app.get("/api/health")
    def health() -> dict[str, str]:
        try:
            with engine.connect() as connection:
                connection.execute(text("SELECT 1"))
        except SQLAlchemyError:
            logger.warning("database_health_check_failed")
            raise HTTPException(status_code=503, detail="Database unavailable") from None
        return {"status": "ok", "database": "ok"}

    @app.get("/api/status")
    async def status() -> dict[str, Any]:
        return {
            "milestone": "M2",
            "mode": config.mode,
            "live_execution_enabled": False,
            "paper_execution_enabled": False,
            "starting_capital_aud": str(config.starting_capital_aud),
            "capital_is_configured_not_funded": True,
            "markets": ["crypto", "us_equities", "asx", "etf", "forex", "commodities"],
            "market_data_connected": feed.snapshot()["connected"],
            "learning_enabled": False,
        }

    @app.get("/api/audit")
    def audit(limit: Annotated[int, Query(ge=1, le=100)] = 20) -> list[dict[str, Any]]:
        try:
            return recent_events(engine, limit)
        except SQLAlchemyError:
            logger.warning("audit_read_failed")
            raise HTTPException(status_code=503, detail="Audit unavailable") from None

    @app.get("/api/market-data/status")
    async def market_data_status() -> dict[str, Any]:
        return feed.snapshot()

    @app.get("/api/market-data/candles")
    def market_candles(
        symbol: Annotated[str, Query(pattern=r"^[A-Z0-9]{5,20}$")],
        limit: Annotated[int, Query(ge=1, le=1000)] = 120,
    ) -> list[dict[str, Any]]:
        try:
            return recent_candles(engine, symbol, limit)
        except SQLAlchemyError:
            raise HTTPException(status_code=503, detail="Market data unavailable") from None

    @app.get("/api/market-data/micro/status")
    async def micro_status() -> dict[str, Any]:
        return micro.snapshot()

    @app.get("/api/market-data/micro/{kind}")
    def micro_history(
        kind: Literal["trades", "quotes"],
        symbol: Annotated[str, Query(pattern=r"^[A-Z0-9]{5,20}$")],
        limit: Annotated[int, Query(ge=1, le=1000)] = 100,
    ) -> list[dict[str, Any]]:
        try:
            return recent_micro(engine, symbol, limit, kind)
        except SQLAlchemyError:
            raise HTTPException(status_code=503, detail="Market data unavailable") from None

    return app
