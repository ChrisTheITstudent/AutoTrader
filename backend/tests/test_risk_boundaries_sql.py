"""Exercise the disposable PostgreSQL boundary probe against a persistent SQLite file."""

from pathlib import Path

from paper_sql_probe import risk_boundary_probe

from app.db import make_engine


def test_suspension_midnight_and_drawdown_survive_restarts(tmp_path: Path) -> None:
    db = make_engine(f"sqlite:///{tmp_path / 'boundaries.db'}")
    try:
        risk_boundary_probe(db)
    finally:
        db.dispose()
