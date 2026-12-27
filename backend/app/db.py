from datetime import datetime
from secrets import token_hex
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    Index,
    Integer,
    String,
    create_engine,
    event,
)
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.pool import StaticPool


class Base(DeclarativeBase):
    pass


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    event_type: Mapped[str] = mapped_column(String(80), nullable=False)
    details: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)


class AuditSeal(Base):
    __tablename__ = "audit_seals"

    event_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    digest: Mapped[str] = mapped_column(String(64))


class AuditHead(Base):
    __tablename__ = "audit_head"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    identity: Mapped[str] = mapped_column(String(32))
    count: Mapped[int] = mapped_column(Integer)
    digest: Mapped[str] = mapped_column(String(64))


@event.listens_for(AuditHead.__table__, "after_create")
def _seed_head(table: Any, connection: Connection, **kwargs: Any) -> None:
    # Only schema creation can initialise a database. Never reset an absent head on read.
    connection.execute(table.insert(), {
        "id": 1, "identity": token_hex(16), "count": 0, "digest": "0" * 64,
    })


class MarketCandle(Base):
    __tablename__ = "market_candles"

    source: Mapped[str] = mapped_column(String(32), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(20), primary_key=True)
    interval: Mapped[str] = mapped_column(String(8), primary_key=True)
    open_ms: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    close_ms: Mapped[int] = mapped_column(BigInteger, nullable=False)
    open: Mapped[str] = mapped_column(String(43), nullable=False)
    high: Mapped[str] = mapped_column(String(43), nullable=False)
    low: Mapped[str] = mapped_column(String(43), nullable=False)
    close: Mapped[str] = mapped_column(String(43), nullable=False)
    volume: Mapped[str] = mapped_column(String(43), nullable=False)
    quote_volume: Mapped[str] = mapped_column(String(43), nullable=False)
    trades: Mapped[int] = mapped_column(BigInteger, nullable=False)
    ingested_ms: Mapped[int] = mapped_column(BigInteger, nullable=False)
    ingest_method: Mapped[str] = mapped_column(String(12), nullable=False)


class MarketAggregateTrade(Base):
    __tablename__ = "market_aggregate_trades"
    __table_args__ = (Index("ix_market_aggregate_source_time", "source", "trade_ms"),)

    source: Mapped[str] = mapped_column(String(32), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(20), primary_key=True)
    trade_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    trade_ms: Mapped[int] = mapped_column(BigInteger)
    price: Mapped[str] = mapped_column(String(43))
    quantity: Mapped[str] = mapped_column(String(43))
    buyer_maker: Mapped[bool] = mapped_column(Boolean)
    first_id: Mapped[int] = mapped_column(BigInteger)
    last_id: Mapped[int] = mapped_column(BigInteger)
    received_ms: Mapped[int] = mapped_column(BigInteger)
    event_ms: Mapped[int | None] = mapped_column(BigInteger)
    origin: Mapped[str] = mapped_column(String(12))


class MarketBookQuote(Base):
    __tablename__ = "market_book_quotes"
    __table_args__ = (Index("ix_market_book_source_time", "source", "received_ms"),)

    source: Mapped[str] = mapped_column(String(32), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(20), primary_key=True)
    update_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    bid: Mapped[str] = mapped_column(String(43))
    bid_quantity: Mapped[str] = mapped_column(String(43))
    ask: Mapped[str] = mapped_column(String(43))
    ask_quantity: Mapped[str] = mapped_column(String(43))
    received_ms: Mapped[int] = mapped_column(BigInteger)


class MarketDepthSample(Base):
    __tablename__ = "market_depth_samples"
    __table_args__ = (Index("ix_market_depth_source_time", "source", "event_ms"),)

    source: Mapped[str] = mapped_column(String(32), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(20), primary_key=True)
    update_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    event_ms: Mapped[int] = mapped_column(BigInteger)
    received_ms: Mapped[int] = mapped_column(BigInteger)
    sampled_ms: Mapped[int] = mapped_column(BigInteger)
    bids: Mapped[list[list[str]]] = mapped_column(JSON)
    asks: Mapped[list[list[str]]] = mapped_column(JSON)
    known_bid_levels: Mapped[int] = mapped_column(Integer)
    known_ask_levels: Mapped[int] = mapped_column(Integer)
    snapshot_limit_per_side: Mapped[int] = mapped_column(Integer)
    display_levels_per_side: Mapped[int] = mapped_column(Integer)


class MarketAudReference(Base):
    __tablename__ = "market_aud_references"
    __table_args__ = (Index("ix_market_aud_reference_time", "source", "pair", "trade_ms"),)

    source: Mapped[str] = mapped_column(String(32), primary_key=True)
    pair: Mapped[str] = mapped_column(String(20), primary_key=True)
    trade_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    trade_ms: Mapped[int] = mapped_column(BigInteger)
    received_ms: Mapped[int] = mapped_column(BigInteger)
    aud_per_usdt: Mapped[str] = mapped_column(String(43))


class MarketVenueReference(Base):
    __tablename__ = "market_venue_references"
    __table_args__ = (Index("ix_market_venue_reference_time", "source", "symbol", "trade_ms"),)

    source: Mapped[str] = mapped_column(String(32), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(20), primary_key=True)
    trade_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    venue_symbol: Mapped[str] = mapped_column(String(20))
    base_asset: Mapped[str] = mapped_column(String(12))
    quote_asset: Mapped[str] = mapped_column(String(12))
    kind: Mapped[str] = mapped_column(String(20))
    trade_ms: Mapped[int] = mapped_column(BigInteger)
    received_ms: Mapped[int] = mapped_column(BigInteger)
    price: Mapped[str] = mapped_column(String(43))


def make_engine(url: str, *, diagnostics: bool = False) -> Engine:
    if url in ("sqlite://", "sqlite:///:memory:"):
        return create_engine(
            url, connect_args={"check_same_thread": False}, poolclass=StaticPool,
            hide_parameters=True,
        )
    if diagnostics and url.startswith("postgresql+psycopg://"):
        return create_engine(
            url, pool_pre_ping=True, hide_parameters=True, pool_timeout=2,
            connect_args={
                "connect_timeout": 3,
                "options": "-c statement_timeout=2500 -c lock_timeout=1500 "
                           "-c idle_in_transaction_session_timeout=4500",
            },
        )
    if diagnostics and url.startswith("sqlite:///"):
        return create_engine(
            url, pool_pre_ping=True, hide_parameters=True, pool_timeout=2,
            connect_args={"timeout": 1.5},
        )
    return create_engine(url, pool_pre_ping=True, hide_parameters=True)


def record_event(engine: Engine, event_type: str, details: dict[str, Any]) -> None:
    from app.audit import append

    append(engine, event_type, details)


def record_startup(engine: Engine) -> None:
    record_event(engine, "system.started", {"mode": "paper", "live_execution": False})


def recent_events(engine: Engine, limit: int) -> list[dict[str, Any]]:
    from app.audit import recent

    return recent(engine, limit)


class MarketAudQuote(Base):
    __tablename__ = "market_aud_quotes"

    source: Mapped[str] = mapped_column(String(32), primary_key=True)
    pair: Mapped[str] = mapped_column(String(20), primary_key=True)
    event_ms: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    received_ms: Mapped[int] = mapped_column(BigInteger)
    bid: Mapped[str] = mapped_column(String(43))
    ask: Mapped[str] = mapped_column(String(43))
    bid_qty: Mapped[str] = mapped_column(String(43))
    ask_qty: Mapped[str] = mapped_column(String(43))


class AudVenueTrade(Base):
    __tablename__ = "aud_venue_trades"
    __table_args__ = (Index("ix_aud_venue_time", "source", "pair", "trade_ms"),)

    source: Mapped[str] = mapped_column(String(32), primary_key=True)
    pair: Mapped[str] = mapped_column(String(20), primary_key=True)
    native_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    trade_ms: Mapped[int] = mapped_column(BigInteger)
    received_ms: Mapped[int] = mapped_column(BigInteger)
    aud_per_usdt: Mapped[str] = mapped_column(String(43))
    quantity: Mapped[str] = mapped_column(String(43))
