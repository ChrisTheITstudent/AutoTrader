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
from app.market_data.reference_models import BACKUP_SOURCES, PriceObservation

RETENTION_MS = 7 * 24 * 3_600_000
ROW_CAP = 10_000


def save_reference(engine: Engine, observation: PriceObservation) -> int:
    if observation.source not in BACKUP_SOURCES:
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
                model.source == observation.source,
                model.trade_ms < observation.received_ms - RETENTION_MS,
            )
        ).rowcount
        cutoff = session.scalar(
            select(model.trade_id)
            .where(model.source == observation.source, model.symbol == observation.symbol)
            .order_by(model.trade_id.desc())
            .offset(ROW_CAP - 1)
            .limit(1)
        )
        if cutoff is not None:
            deleted += connection.execute(
                delete(model).where(
                    model.source == observation.source,
                    model.symbol == observation.symbol,
                    model.trade_id < cutoff,
                )
            ).rowcount
        return deleted


def reference_history(
    engine: Engine, symbol: str, limit: int, source: str | None = None,
) -> list[dict[str, Any]]:
    model = MarketVenueReference
    if source is not None and source not in BACKUP_SOURCES:
        raise FeedError("invalid_secondary_provenance")
    sources = (source,) if source else BACKUP_SOURCES
    with Session(engine) as session:
        rows = session.scalars(
            select(model)
            .where(model.source.in_(sources), model.symbol == symbol)
            .order_by(model.trade_ms.desc(), model.source, model.trade_id.desc())
            .limit(limit)
        )
        return [
            {column.name: getattr(row, column.name) for column in model.__table__.columns}
            for row in rows
        ]
