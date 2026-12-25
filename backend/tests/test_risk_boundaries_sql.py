"""Run the disposable PostgreSQL boundary and stop probes against persistent SQLite files."""

from pathlib import Path

from paper_sql_probe import ambiguous_stop_probe, competing_stops_probe, risk_boundary_probe

from app.db import make_engine


def test_suspension_midnight_and_drawdown_survive_restarts(tmp_path: Path) -> None:
    db = make_engine(f"sqlite:///{tmp_path / 'boundaries.db'}")
    try:
        risk_boundary_probe(db)
    finally:
        db.dispose()


def test_competing_stops_abort_the_uncommitted_fill(tmp_path: Path) -> None:
    db = make_engine(f"sqlite:///{tmp_path / 'competing.db'}")
    try:
        competing_stops_probe(db)
    finally:
        db.dispose()


def test_lost_replies_preserve_the_committed_fill_and_stop(tmp_path: Path) -> None:
    db = make_engine(f"sqlite:///{tmp_path / 'ambiguous.db'}")
    try:
        ambiguous_stop_probe(db)
    finally:
        db.dispose()
