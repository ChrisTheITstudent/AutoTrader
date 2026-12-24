import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Annotated, Any, Literal

from fastapi import FastAPI, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.config import Settings
from app.db import make_engine, recent_events, record_startup
from app.market_data.aud_reference import AudReference, KrakenPublicAudSource, recent_rates
from app.market_data.aud_venues import VENUES, history
from app.market_data.coverage import candle_coverage
from app.market_data.depth_feed import DepthFeed
from app.market_data.depth_storage import recent_depth
from app.market_data.feed import MarketFeed
from app.market_data.kraken_reference import KrakenPublicPriceSource
from app.market_data.micro_feed import MicroFeed
from app.market_data.micro_storage import recent_micro
from app.market_data.okx_reference import OkxPublicPriceSource
from app.market_data.reference_feed import RedundantReferenceFeed
from app.market_data.reference_storage import reference_history
from app.market_data.source import BinancePublicSource, now_ms
from app.market_data.storage import recent_candles

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings or Settings()
    engine = make_engine(config.database_url)
    source = BinancePublicSource()
    feed = MarketFeed(
        engine,
        source,
        config.market_data_symbols,
        config.market_data_enabled,
        config.market_data_history_limit,
        config.market_data_stale_seconds,
    )

    micro = MicroFeed(
        engine,
        source,
        config.market_data_symbols,
        config.micro_data_enabled,
        config.market_data_stale_seconds,
        config.micro_retention_hours,
        config.micro_row_cap,
    )

    depth = DepthFeed(
        engine,
        source,
        config.market_data_symbols,
        config.depth_data_enabled,
        config.market_data_stale_seconds,
        config.depth_retention_hours,
        config.depth_row_cap,
        sample_ms=config.depth_sample_ms,
    )

    aud_source = KrakenPublicAudSource()
    price_source = KrakenPublicPriceSource()
    aud = AudReference(engine, aud_source, config.aud_reference_enabled,
                       config.aud_quote_enabled, config.aud_venues_enabled,
                       config.aud_stream_enabled, config.aud_book_enabled)

    reference = RedundantReferenceFeed(
        engine,
        micro,
        price_source,
        config.market_data_symbols,
        config.redundant_reference_enabled,
        config.market_data_stale_seconds,
        config.reference_max_deviation_bps,
        OkxPublicPriceSource(),
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        resources = AsyncExitStack()
        resources.callback(engine.dispose)
        tasks: list[asyncio.Task[None]] = []
        try:
            # Schema is managed by Alembic. Fail closed if migrations have not run.
            record_startup(engine)
            if config.aud_reference_enabled:
                await resources.enter_async_context(aud_source.lifespan())
            if config.redundant_reference_enabled:
                await resources.enter_async_context(price_source.lifespan())
            if config.market_data_enabled:
                tasks.append(asyncio.create_task(feed.run()))
            if config.micro_data_enabled:
                tasks.append(asyncio.create_task(micro.run()))
            if config.depth_data_enabled:
                tasks.append(asyncio.create_task(depth.run()))
            if config.aud_reference_enabled:
                tasks.append(asyncio.create_task(aud.run()))
            if config.aud_stream_enabled:
                tasks.append(asyncio.create_task(aud.run_stream()))
            for venue in aud.venues:
                tasks.append(asyncio.create_task(venue.run()))
            if config.aud_book_enabled:
                tasks.append(asyncio.create_task(aud.book.run()))
            if config.aud_quote_enabled:
                tasks.append(asyncio.create_task(aud.quotes.run()))
            if config.aud_quote_enabled or aud.venues or config.aud_stream_enabled:
                tasks.append(asyncio.create_task(aud.monitor_basis()))
            if config.redundant_reference_enabled:
                tasks.append(asyncio.create_task(reference.run()))
            yield
        finally:
            for task in tasks:
                task.cancel()
            try:
                # Drain every worker before closing shared clients, including when
                # another worker has already failed. Still propagate genuine failures.
                results = await asyncio.gather(*tasks, return_exceptions=True)
                for result in results:
                    if isinstance(result, BaseException) and not isinstance(
                        result, asyncio.CancelledError
                    ):
                        raise result
            finally:
                await resources.aclose()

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
            "milestone": "M3",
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

    @app.get("/api/market-data/depth/status")
    async def depth_status() -> dict[str, Any]:
        return depth.snapshot()

    @app.get("/api/market-data/depth/history")
    def depth_history(
        symbol: Annotated[str, Query(pattern=r"^[A-Z0-9]{5,20}$")],
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
    ) -> list[dict[str, Any]]:
        try:
            return recent_depth(engine, symbol, limit)
        except SQLAlchemyError:
            raise HTTPException(status_code=503, detail="Market data unavailable") from None

    @app.get("/api/market-data/coverage")
    def coverage(
        symbol: Annotated[str, Query(pattern=r"^[A-Z0-9]{5,20}$")],
        minutes: Annotated[int, Query(ge=1, le=10_080)] = 240,
    ) -> dict[str, Any]:
        try:
            return candle_coverage(engine, symbol, minutes, now_ms())
        except SQLAlchemyError:
            raise HTTPException(status_code=503, detail="Market data unavailable") from None

    @app.get("/api/market-data/aud/status")
    async def aud_status() -> dict[str, Any]:
        return aud.snapshot(feed.snapshot()["symbols"])

    @app.get("/api/market-data/aud/history")
    def aud_history(
        source: str = "kraken_spot",
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
    ) -> list[dict[str, Any]]:
        try:
            if source in VENUES:
                return history(engine, source, limit)
            if source != "kraken_spot":
                raise HTTPException(status_code=422, detail="Unsupported AUD source")
            return recent_rates(engine, limit)
        except SQLAlchemyError:
            raise HTTPException(status_code=503, detail="AUD reference unavailable") from None

    @app.get("/api/market-data/reference/status")
    async def reference_status() -> dict[str, Any]:
        return reference.snapshot()

    @app.get("/api/market-data/reference/history")
    def secondary_history(
        symbol: Annotated[str, Query(pattern=r"^[A-Z0-9]{5,20}$")],
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
        source: Literal["kraken_spot", "okx_spot"] | None = None,
    ) -> list[dict[str, Any]]:
        try:
            return reference_history(engine, symbol, limit, source)
        except SQLAlchemyError:
            raise HTTPException(status_code=503, detail="Reference history unavailable") from None

    return app
