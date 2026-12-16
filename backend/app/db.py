from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, DateTime, Integer, String, create_engine, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column
from sqlalchemy.pool import StaticPool


class Base(DeclarativeBase):
    pass


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    event_type: Mapped[str] = mapped_column(String(80), nullable=False)
    details: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)


def make_engine(url: str) -> Engine:
    if url in ("sqlite://", "sqlite:///:memory:"):
        return create_engine(url, connect_args={"check_same_thread": False},
                             poolclass=StaticPool)
    return create_engine(url, pool_pre_ping=True, hide_parameters=True)


def record_startup(engine: Engine) -> None:
    # Deliberately use an allowlisted payload, never environment variables or credentials.
    with Session(engine) as session, session.begin():
        session.add(AuditEvent(occurred_at=datetime.now(UTC), event_type="system.started",
                               details={"mode": "paper", "live_execution": False}))


def recent_events(engine: Engine, limit: int) -> list[dict[str, Any]]:
    with Session(engine) as session:
        rows = session.scalars(select(AuditEvent).order_by(AuditEvent.id.desc()).limit(limit))
        result = []
        for event in rows:
            timestamp = event.occurred_at
            if timestamp.tzinfo is None:  # SQLite stores naive UTC timestamps.
                timestamp = timestamp.replace(tzinfo=UTC)
            result.append({"id": event.id, "occurred_at": timestamp.isoformat(),
                           "event_type": event.event_type, "details": event.details})
        return result
