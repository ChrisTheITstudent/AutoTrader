"""Adversarial event ordering across an isolated, fully synthetic replay."""

import json
from decimal import Decimal
from typing import Any, Literal

import pytest
from sqlalchemy import select

from app.db import Base, make_engine
from app.market_data.archive import capture
from app.market_data.aud_quote import AudQuote, save_quote
from app.market_data.depth_storage import save_depth
from app.market_data.models import SOURCE
from app.paper.history import LimitDecision
from app.paper.venue import Limit
from app.risk.engine import run
from app.risk.evidence import Observation, Reference
from app.risk.journal import entries
from app.risk.limits import next_boundary_ms
from scripts.risk_demo import BTC, ETH, START, rules

BASE = next_boundary_ms(START) - 1200
BUY = LimitDecision("open", BTC, "buy", "0.06", BASE, Limit("99", "FOK"))


def _replay(
    prices: dict[int, int | None],
    orders: tuple[LimitDecision, ...] = (BUY,),
    *,
    outage: int | None = None,
    delay: int = 0,
    validity: int | None = 300,
) -> list[dict[str, Any]]:
    """Keys are receipt offsets. A None price is a status check without a new book."""
    raw, ledger = make_engine("sqlite://"), make_engine("sqlite://")
    observations = []
    instruments = {s: rules(s) for s in (BTC, ETH)}
    try:
        Base.metadata.create_all(raw)
        save_quote(raw, AudQuote(BASE, BASE, "1.499", "1.500", "100", "100"))
        update = 0
        for offset, price in prices.items():
            stamp = BASE + offset
            if price is not None:
                update += 1
                for symbol in instruments:
                    ask = Decimal(price if symbol == BTC else 99)
                    save_depth(raw, dict(
                        symbol=symbol, update_id=update, received_ms=stamp,
                        event_ms=stamp - (delay if offset else 0),
                        bids=[[str(ask - Decimal("0.01") - j), "1"] for j in range(20)],
                        asks=[[str(ask + j), "1"] for j in range(20)],
                        known_bid_levels=20, known_ask_levels=20,
                        snapshot_limit_per_side=1000, display_levels_per_side=20,
                    ), stamp)
            refs = {s: Reference(update, SOURCE, True, False, ("okx_spot",))
                    for s in instruments if s != ETH or offset != outage}
            observations.append(Observation(
                stamp, refs, "kraken_spot", BASE, True, True, False, True,
                qualified_until_ms=stamp + validity if validity is not None else None,
            ))
        segments = [capture(raw, s, BASE, BASE + max(prices) + 1) for s in instruments]
        args = ledger, segments, tuple(observations), orders
        tick = Decimal("0.00001")
        result = run(*args, mode="new", rules=instruments, fx_tick=tick)
        assert run(*args, mode="verify", rules=instruments, fx_tick=tick) == result
        with ledger.connect() as conn:
            query = select(entries.c.record).order_by(entries.c.sequence)
            records: list[str] = list(conn.scalars(query))
            return [json.loads(row) for row in records]
    finally:
        raw.dispose()
        ledger.dispose()


@pytest.mark.parametrize("policy", ["IOC", "FOK"])
@pytest.mark.parametrize("delay", [10, 20])
def test_delayed_execution_precedes_or_ties_cancellation(
    policy: Literal["IOC", "FOK"], delay: int
) -> None:
    # Arrival +250, cancellation effective +300. A status check at +301 must
    # not release cash before the +290/+300 execution becomes visible at +310.
    orders = (
        LimitDecision("first", BTC, "buy", "0.06", BASE, Limit("98", policy, BASE + 50)),
        LimitDecision("second", ETH, "buy", "0.06", BASE + 301, Limit("99", "FOK")),
    )
    _, check, last = _replay({0: 98, 301: None, 310: 98}, orders, delay=delay)
    assert check["decision"]["reasons"] == ["order_outstanding"]
    assert last["outcome"]["order_id"] == "first"
    assert last["outcome"]["status"] == "filled"
    assert last["outcome"]["cancel_outcome"] == "too_late"


@pytest.mark.parametrize("outage", [600, 900])
def test_unheld_symbol_outage_cannot_hide_peak_or_drawdown(outage: int) -> None:
    rows = _replay({0: 99, 300: 99, 600: 180, 900: 99, 1200: 180}, outage=outage)
    assert rows[1]["outcome"]["status"] == "filled"
    assert Decimal(rows[2]["limits"]["peak"]) > 57
    assert rows[-1]["terminal_reason"] == "drawdown"
    assert rows[-1]["at_ms"] == BASE + 900


def test_daily_suspension_persists_through_recovery_until_verified_midnight() -> None:
    rows = _replay({0: 99, 300: 99, 600: 85, 900: 99, 1200: 105})
    loss, recovered, midnight = rows[2:]
    assert Decimal(loss["limits"]["equity"]) < 49 and loss["limits"]["suspended"]
    assert Decimal(recovered["limits"]["equity"]) > 49 and recovered["limits"]["suspended"]
    assert not midnight["limits"]["suspended"]
    assert midnight["limits"]["opening"] == recovered["limits"]["equity"]
    assert midnight["limits"]["opening"] != midnight["limits"]["equity"]
    assert midnight["before"]["positions"] == recovered["before"]["positions"]


def test_daily_suspension_allows_qualified_reduction_but_no_new_risk() -> None:
    buy = LimitDecision("add", ETH, "buy", "0.06", BASE + 600, Limit("99", "FOK"))
    sell = LimitDecision("reduce", BTC, "sell", "0.06", BASE + 700, Limit("84.99", "FOK"))
    rows = _replay({0: 99, 300: 99, 600: 85, 700: 85, 1000: 85}, (BUY, buy, sell))
    assert "daily_suspension" in rows[2]["decision"]["reasons"]
    assert rows[3]["decision"]["status"] == "reserved"
    assert rows[4]["limits"]["suspended"] and rows[4]["outcome"]["status"] == "filled"


def test_recheck_worsening_exit_before_settlement() -> None:
    rows = _replay({0: 99, 300: 98, 600: 99})
    assert rows[0]["decision"]["status"] == "reserved"
    assert "loss_limit" in rows[1]["outcome"]["reasons"]
    assert rows[-1]["before"] == rows[0]["before"]


def test_passive_order_needs_cross_and_fill_reassessment() -> None:
    order = LimitDecision("passive", BTC, "buy", "0.06", BASE, Limit("98.90", "REST", BASE + 850))
    rows = _replay({0: 99, 300: 99, 600: 99, 900: 98}, (order,))
    assert rows[1]["outcome"]["status"] == rows[2]["outcome"]["status"] == "pending"
    assert "loss_limit" in rows[-1]["outcome"]["reasons"]


@pytest.mark.parametrize("validity", [299, None])
def test_fresh_prices_do_not_prove_midnight_qualification(validity: int | None) -> None:
    add = LimitDecision("add", ETH, "buy", "0.06", BASE + 1200, Limit("99", "FOK"))
    rows = _replay({0: 99, 300: 99, 900: 99, 1200: 99}, (BUY, add), validity=validity)
    assert rows[-1]["boundary_equity"] is None
    assert rows[-1]["limits"]["boundary_missing"]
    assert "unknown_risk_state" in rows[-1]["decision"]["reasons"]
