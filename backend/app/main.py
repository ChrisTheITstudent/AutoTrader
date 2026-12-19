import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Any

from fastapi import FastAPI, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.config import Settings
from app.db import make_engine, recent_events, record_startup

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings or Settings()
    engine = make_engine(config.database_url)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        try:
            # Schema is managed by Alembic. Fail closed if migrations have not run.
            record_startup(engine)
            yield
        finally:
            engine.dispose()

    app = FastAPI(title="AutoTrader AI", version="0.1.0", lifespan=lifespan)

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
    def status() -> dict[str, Any]:
        return {
            "milestone": "M1",
            "mode": config.mode,
            "live_execution_enabled": False,
            "paper_execution_enabled": False,
            "starting_capital_aud": str(config.starting_capital_aud),
            "capital_is_configured_not_funded": True,
            "markets": ["crypto", "us_equities", "asx", "etf", "forex", "commodities"],
            "market_data_connected": False,
            "learning_enabled": False,
        }

    @app.get("/api/audit")
    def audit(limit: Annotated[int, Query(ge=1, le=100)] = 20) -> list[dict[str, Any]]:
        try:
            return recent_events(engine, limit)
        except SQLAlchemyError:
            logger.warning("audit_read_failed")
            raise HTTPException(status_code=503, detail="Audit unavailable") from None

    return app
