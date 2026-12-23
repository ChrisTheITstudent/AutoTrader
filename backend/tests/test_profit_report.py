from decimal import Decimal

import pytest

from app.db import make_engine
from app.paper.ledger import run
from scripts.paper_endurance import scenario
from scripts.profit_report import MINUTE, WEEK, profit_report, summarize


def event(at, pnl, qty="0"):
    return {
        "clock_ms": at,
        "after": {"realized_aud": pnl, "positions": {"BTCUSDT": {"quantity": qty}}},
    }


def test_closed_window_realized_costs_and_unavailable_history():
    segments, orders = scenario(1, paced=True)
    engine = make_engine("sqlite://")
    try:
        run(engine, segments, orders, mode="new")
        verified = run(engine, segments, orders, mode="verify")
        report = profit_report(verified, segments, orders, None)
        assert report["realized_aud"] == {"minute": "-0.12865686", "hour": None, "week": None}
        assert report["pace_aud"] is None and report["open_inventory"] is False
        with pytest.raises(ValueError):
            profit_report(verified | {"status": "emergency_stopped"}, segments, orders, None)
        with pytest.raises(ValueError):
            profit_report(verified | {"balance": {}}, segments, orders, None)
    finally:
        engine.dispose()


def test_boundaries_and_open_exposure():
    end = 8 * WEEK
    rows = [
        event(end - WEEK, "1"),
        event(end - 60 * MINUTE, "2"),
        event(end - MINUTE, "3"),
        event(end - MINUTE, "4"),
        event(end, "8"),
    ]
    report = summarize(rows, 0)
    assert report["realized_aud"] == {"week": "7", "hour": "6", "minute": "4"}
    assert Decimal(report["pace_aud"]["week"]) == 1
    assert summarize(rows, 1)["pace_aud"] is None
    assert summarize([event(WEEK, "0", "1"), *rows], 0)["pace_aud"] is None
    assert summarize([*rows, event(end, "8", "1")], 0)["open_inventory"]
    with pytest.raises(ValueError):
        summarize(rows[::-1], 0)


def test_read_only_cost_drill(tmp_path):
    from scripts.profit_report import cost_drill

    path = tmp_path / "owner paper.db"
    with pytest.raises(FileNotFoundError):
        cost_drill(path)
    segments, orders = scenario(1, paced=True)
    engine = make_engine(f"sqlite:///{path.as_posix()}")
    try:
        run(engine, segments, orders, mode="new")
    finally:
        engine.dispose()
    original = path.read_bytes()
    report = cost_drill(path)
    assert report["synthetic_cost_drill"] and report["pace_aud"] is None
    assert path.read_bytes() == original
