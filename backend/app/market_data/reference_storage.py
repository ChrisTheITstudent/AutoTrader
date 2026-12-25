"""Cache actual secondary observations separately from primary market history."""

from dataclasses import asdict
from typing import Any

from sqlalchemy import delete, or_, select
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
    return record_reference(engine, observation)[0]


def record_reference(
    engine: Engine, observation: PriceObservation, *, check_latest: bool = False,
) -> tuple[int, PriceObservation | None]:
    """Return pruned count and any original receipt for this exact native trade."""
    if observation.source not in BACKUP_SOURCES:
        raise FeedError("invalid_secondary_provenance")
    model = MarketVenueReference
    factory = pg_insert if engine.dialect.name == "postgresql" else sqlite_insert
    with Session(engine) as session, session.begin():
        connection = session.connection()
        inserted = connection.scalar(
            factory(model).values(**asdict(observation))
            .on_conflict_do_nothing(index_elements=["source", "symbol", "trade_id"])
            .returning(model.trade_id)
        )
        original = None
        if inserted is None:
            row = session.get(model, (observation.source, observation.symbol, observation.trade_id))
            if row is None:
                raise FeedError("missing_reference_trade")
            original = PriceObservation(**{
                column.name: getattr(row, column.name) for column in model.__table__.columns
            })
            if not observation.same_trade(original):
                raise FeedError("conflicting_reference_trade")
        if check_latest:
            # A cold worker has no in-memory watermark. Roll back a lower ID or time
            # before retention can remove evidence of the latest sampled event.
            newer = session.scalar(
                select(model.trade_id)
                .where(
                    model.source == observation.source, model.symbol == observation.symbol,
                    or_(
                        model.trade_id > observation.trade_id,
                        model.trade_ms > observation.trade_ms,
                    ),
                )
                .limit(1)
            )
            if newer is not None:
                raise FeedError("reference_trade_regressed")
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
        return deleted, original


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
