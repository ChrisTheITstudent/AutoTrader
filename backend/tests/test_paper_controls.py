import json
from dataclasses import replace
from decimal import Decimal
from threading import Event

import pytest
from paper_sql_probe import B, T, archive_bytes, info
from sqlalchemy import event, select

from app.db import make_engine
from app.paper import ledger
from app.paper.history import History, LimitDecision, simulate
from app.paper.ledger import ReplayStopped, emergency_stop, entries, run
from app.paper.replay import Costs
from app.paper.venue import Limit, Rules
from scripts.paper_endurance import exercise


def order():
    return LimitDecision("a", B, "buy", "0.06", T + 10, Limit("99.50", "REST", T + 650))


@pytest.fixture
def db(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'paper.db'}")
    yield engine
    engine.dispose()


def scenario():
    return dict(
        segments=[archive_bytes()],
        orders=(
            replace(order(), limit=Limit("100", "IOC")),
            LimitDecision("b", B, "sell", "0.06", T + 310, Limit("99", "FOK")),
        ),
        rules={B: Rules.parse(info())},
    )


def test_seal_preserves_inventory_and_verifies_prefix(db):
    args = scenario()
    stop = Event()

    def pause(conn, cursor, sql, params, ctx, many):
        if sql.startswith("INSERT INTO paper_entries"):
            stop.set()

    event.listen(db, "after_cursor_execute", pause)
    result = run(db, mode="new", shutdown=stop, **args)
    assert result["status"] == "paused" and result["decisions"] == 1
    assert emergency_stop(db) == 1
    db.dispose()
    assert emergency_stop(db) == 1
    with pytest.raises(ReplayStopped):
        run(db, mode="resume", **args)
    final = run(db, mode="verify", **args)
    assert final["aborted"] == 1 and final["status"] == "emergency_stopped"
    assert final["balance"] == result["balance"]
    assert Decimal(final["balance"]["positions"][B]["quantity"]) == Decimal("0.06")


def test_stop_between_calculation_and_posting(db, monkeypatch):
    def seal(*args):
        for row in simulate(*args):
            assert emergency_stop(db) == 0
            yield row

    monkeypatch.setattr(ledger, "simulate", seal)
    with pytest.raises(ReplayStopped):
        run(db, mode="new", **scenario())
    with db.connect() as conn:
        assert conn.scalar(select(entries.c.sequence)) is None


def test_paused_resume_and_verify(db):
    stop = Event()
    stop.set()
    result = run(db, mode="new", shutdown=stop, **scenario())
    assert result["decisions"] == 0
    stop.clear()
    assert run(db, mode="resume", shutdown=stop, **scenario()) == run(
        db, mode="verify", **scenario()
    )


def rest(ask, cancel=T + 650):
    history = History([archive_bytes()])
    history.books[B][2]["asks"][0][0] = ask
    item = replace(order(), limit=Limit("99.50", "REST", cancel))
    return json.loads(next(simulate(history, (item,), Costs(), {B: Rules.parse(info())})))


def test_strict_cross_executes_at_limit():
    row = rest("99.40")
    assert row["status"] == "filled"
    assert Decimal(row["vwap_usdt"]) == Decimal("99.50")
    assert row["rest_updates"] == [2, 3]


@pytest.mark.parametrize("ask", ["99.50", "100"])
def test_touch_or_no_trade_expires(ask):
    row = rest(ask)
    assert row["status"] == "cancelled" and row["reason"] == "rest_cancelled"
    assert row["before"] == row["after"]


def test_cancel_precedes_delayed_cross():
    row = rest("99.40", T + 355)
    assert row["status"] == "cancelled" and row["clock_ms"] == T + 605


def test_rest_must_be_passive():
    row = json.loads(
        next(
            simulate(
                History([archive_bytes()]),
                (replace(order(), limit=Limit("100", "REST", T + 650)),),
                Costs(),
                {B: Rules.parse(info())},
            )
        )
    )
    assert row["reason"] == "would_take_liquidity"


@pytest.mark.parametrize("when", [None, T + 15011])
def test_bounded_rest(when):
    with pytest.raises(ValueError):
        replace(order(), limit=Limit("99.50", "REST", when))


def test_cost_and_restart():
    rows = exercise(1)
    assert all(r["filled"] == 16 for r in rows)
    low, medium, high = [Decimal(r["balance"]["cash_aud"]) for r in rows]
    assert high < medium < low < 50


def test_external_stop_command(tmp_path, db):
    from scripts.paper_stop import stop

    paused = Event()
    paused.set()
    run(db, mode="new", shutdown=paused, **scenario())
    assert stop(tmp_path / "paper.db") == stop(tmp_path / "paper.db") == 0
    assert run(db, mode="verify", **scenario())["aborted"] == 2
    with pytest.raises(ReplayStopped):
        run(db, mode="resume", **scenario())
    with pytest.raises(FileNotFoundError):
        stop(tmp_path / "missing.db")
    assert not (tmp_path / "missing.db").exists()
