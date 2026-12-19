"""Cache actual secondary observations separately from primary market history."""

from dataclasses import asdict
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.db import MarketVenueReference
from app.market_data.models import FeedError
from app.market_data.reference_models import SECONDARY, PriceObservation

RETENTION_MS = 7 * 24 * 3_600_000
ROW_CAP = 10_000


def save_reference(engine: Engine, observation: PriceObservation) -> int:
    if observation.source != SECONDARY:
        raise FeedError("invalid_secondary_provenance")
    model = MarketVenueReference
    factory = pg_insert if engine.dialect.name == "postgresql" else sqlite_insert
    with Session(engine) as session, session.begin():
        session.execute(
            factory(model).on_conflict_do_nothing(index_elements=["source", "symbol", "trade_id"]),
            [asdict(observation)],
        )
        connection = session.connection()
        deleted = connection.execute(
            delete(model).where(
                model.source == SECONDARY,
                model.trade_ms < observation.received_ms - RETENTION_MS,
            )
        ).rowcount
        cutoff = session.scalar(
            select(model.trade_id)
            .where(model.source == SECONDARY, model.symbol == observation.symbol)
            .order_by(model.trade_id.desc())
            .offset(ROW_CAP - 1)
            .limit(1)
        )
        if cutoff is not None:
            deleted += connection.execute(
                delete(model).where(
                    model.source == SECONDARY,
                    model.symbol == observation.symbol,
                    model.trade_id < cutoff,
                )
            ).rowcount
        return deleted


def reference_history(engine: Engine, symbol: str, limit: int) -> list[dict[str, Any]]:
    model = MarketVenueReference
    with Session(engine) as session:
        rows = session.scalars(
            select(model)
            .where(model.source == SECONDARY, model.symbol == symbol)
            .order_by(model.trade_ms.desc(), model.trade_id.desc())
            .limit(limit)
        )
        return [
            {column.name: getattr(row, column.name) for column in model.__table__.columns}
            for row in rows
        ]
