"""Bounded sampled depth archive; historical observations are not live books."""
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.db import MarketDepthSample
from app.market_data.models import SOURCE


def save_depth(engine: Engine, observation: dict[str, Any], sampled_ms: int) -> None:
    factory = pg_insert if engine.dialect.name == "postgresql" else sqlite_insert
    with Session(engine) as session, session.begin():
        session.execute(factory(MarketDepthSample).on_conflict_do_nothing(
            index_elements=["source", "symbol", "update_id"]
        ), [{"source": SOURCE, "sampled_ms": sampled_ms, **observation}])


def recent_depth(engine: Engine, symbol: str, limit: int) -> list[dict[str, Any]]:
    with Session(engine) as session:
        rows = session.scalars(select(MarketDepthSample).where(
            MarketDepthSample.source == SOURCE, MarketDepthSample.symbol == symbol
        ).order_by(MarketDepthSample.update_id.desc()).limit(limit))
        return [
            {
                column.name: getattr(row, column.name)
                for column in MarketDepthSample.__table__.columns
            }
            for row in rows
        ]


def prune_depth(engine: Engine, cutoff_ms: int, row_cap: int) -> int:
    model = MarketDepthSample
    with Session(engine) as session, session.begin():
        connection = session.connection()
        count = connection.execute(delete(model).where(
            model.source == SOURCE, model.event_ms < cutoff_ms
        )).rowcount
        symbols = list(session.scalars(select(model.symbol).where(
            model.source == SOURCE
        ).distinct()))
        for symbol in symbols:
            cutoff = session.scalar(select(model.update_id).where(
                model.source == SOURCE, model.symbol == symbol
            ).order_by(model.update_id.desc()).offset(row_cap - 1).limit(1))
            if cutoff is not None:
                count += connection.execute(delete(model).where(
                    model.source == SOURCE, model.symbol == symbol, model.update_id < cutoff
                )).rowcount
        return count
