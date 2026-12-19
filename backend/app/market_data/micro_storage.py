"""Bounded, idempotent archive. Never removes candles or audit events."""
from dataclasses import asdict
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.db import MarketAggregateTrade, MarketBookQuote
from app.market_data.micro_models import AggregateTrade, BookQuote
from app.market_data.models import SOURCE


def last_trade_id(engine: Engine, symbol: str) -> int | None:
    with Session(engine) as session:
        return session.scalar(select(func.max(MarketAggregateTrade.trade_id)).where(
            MarketAggregateTrade.source == SOURCE, MarketAggregateTrade.symbol == symbol
        ))


def save_micro(engine: Engine, trades: list[AggregateTrade], quotes: list[BookQuote]) -> None:
    factory = pg_insert if engine.dialect.name == "postgresql" else sqlite_insert
    with Session(engine) as session, session.begin():
        if trades:
            session.execute(factory(MarketAggregateTrade).on_conflict_do_nothing(
                index_elements=["source", "symbol", "trade_id"]
            ), [{"source": SOURCE, **asdict(trade)} for trade in trades])
        if quotes:
            session.execute(factory(MarketBookQuote).on_conflict_do_nothing(
                index_elements=["source", "symbol", "update_id"]
            ), [{"source": SOURCE, **asdict(quote)} for quote in quotes])


def recent_micro(
    engine: Engine, symbol: str, limit: int, kind: str,
) -> list[dict[str, Any]]:
    model = MarketAggregateTrade if kind == "trades" else MarketBookQuote
    order = MarketAggregateTrade.trade_id if kind == "trades" else MarketBookQuote.update_id
    with Session(engine) as session:
        rows = session.scalars(select(model).where(
            model.source == SOURCE, model.symbol == symbol
        ).order_by(order.desc()).limit(limit))
        return [
            {column.name: getattr(row, column.name) for column in model.__table__.columns}
            for row in rows
        ]


def prune_micro(engine: Engine, cutoff_ms: int, row_cap: int) -> dict[str, int]:
    """Time and per-symbol row caps, across previously collected symbols too."""
    removed: dict[str, int] = {}
    with Session(engine) as session, session.begin():
        for model, identity, timestamp in (
            (MarketAggregateTrade, MarketAggregateTrade.trade_id, MarketAggregateTrade.trade_ms),
            (MarketBookQuote, MarketBookQuote.update_id, MarketBookQuote.received_ms),
        ):
            connection = session.connection()
            count = connection.execute(delete(model).where(
                model.source == SOURCE, timestamp < cutoff_ms
            )).rowcount
            symbols = list(session.scalars(select(model.symbol).where(
                model.source == SOURCE
            ).distinct()))
            for symbol in symbols:
                cutoff = session.scalar(select(identity).where(
                    model.source == SOURCE, model.symbol == symbol
                ).order_by(identity.desc()).offset(row_cap - 1).limit(1))
                if cutoff is not None:
                    count += connection.execute(delete(model).where(
                        model.source == SOURCE, model.symbol == symbol, identity < cutoff
                    )).rowcount
            removed[model.__tablename__] = count
    return removed
