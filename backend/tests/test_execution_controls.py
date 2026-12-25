import json
from dataclasses import replace
from decimal import Decimal

import pytest
from paper_sql_probe import B, T, archive_bytes, info
from sqlalchemy import select

from app.config import Settings
from app.db import make_engine
from app.paper.history import LimitDecision
from app.paper.ledger import entries, run
from app.paper.venue import Limit, Rules


@pytest.fixture
def db():
    engine = make_engine("sqlite://")
    yield engine
    engine.dispose()


def buy(qty="0.100", price="100", policy="IOC", cancel=None):
    return LimitDecision("a", B, "buy", qty, T + 10, Limit(price, policy, cancel))


def replay(db, *orders, mode="new", filters=None):
    return run(db, [archive_bytes()], orders, mode=mode, rules={B: Rules.parse(filters or info())})


def first(db):
    with db.connect() as conn:
        return json.loads(conn.scalar(select(entries.c.record).order_by(entries.c.sequence)))


def test_ioc_partial_cancels_rounded_remainder(db):
    summary = replay(db, buy())
    row = first(db)
    assert summary["partial"] == 1 and summary["rejected"] == 0
    assert Decimal(row["filled_quantity"]) == Decimal("0.065")
    assert Decimal(row["cancelled_quantity"]) == Decimal("0.035")
    assert Decimal(row["gross_usdt"]) == Decimal("6.5")
    assert Decimal(row["valuation"]["unrealized_aud"]) < 0
    assert Decimal(row["valuation"]["net_aud"]) == 50 + Decimal(row["valuation"]["unrealized_aud"])
    assert replay(db, buy(), mode="verify") == summary == replay(db, buy(), mode="resume")


@pytest.mark.parametrize("price,expected", [("100.20", "partial"), ("100.21", "rejected")])
def test_full_request_including_both_fees_before_partial_fill(db, price, expected):
    # Both requests cost less than AUD 25 before fees. With fees, one price
    # tick moves the full reservation from 24.9997245498 to 25.00221953229.
    order = buy(qty="0.166", price=price)
    result = replay(db, order)
    row = first(db)
    assert row["status"] == expected
    if expected == "partial":
        assert Decimal(row["filled_quantity"]) == Decimal("0.065")
        assert Decimal(row["cancelled_quantity"]) == Decimal("0.101")
        assert Decimal(row["after"]["cash_aud"]) == Decimal("40.23049025")
    else:
        assert row["reason"] == "exposure_limit" and row["before"] == row["after"]
    assert replay(db, order, mode="verify") == result


@pytest.mark.parametrize(
    "order,reason",
    [
        (buy(policy="FOK"), "fok_unfilled"),
        (buy(price="99"), "ioc_unfilled"),
        (buy(cancel=T + 49), "cancelled_in_flight"),
    ],
)
def test_no_charge_on_cancel(db, order, reason):
    summary = replay(db, order)
    row = first(db)
    assert summary["cancelled"] == 1
    assert row["before"] == row["after"] and row["reason"] == reason
    assert Decimal(summary["valuation"]["net_aud"]) == 50


@pytest.mark.parametrize("offset", [50, 51, 1000])
def test_fill_wins_tie_or_late_cancel(db, offset):
    summary = replay(db, buy(qty="0.060", cancel=T + offset))
    assert summary["filled"] == 1
    assert first(db)["cancel_outcome"] == "too_late"


@pytest.mark.parametrize(
    "order,reason",
    [
        (buy(qty="0.0601"), "venue_lot_size"),
        (buy(price="100.005"), "venue_price_filter"),
        (buy(qty="0.04"), "venue_notional"),
        (buy(qty="0.200"), "exposure_limit"),
        (buy(qty="2.001"), "venue_lot_size"),
        (buy(qty="2", price="101"), "venue_notional"),
    ],
)
def test_rules_and_exposure(db, order, reason):
    assert replay(db, order)["rejected"] == 1
    row = first(db)
    assert row["reason"] == reason and row["before"] == row["after"]


def test_closed_position_reconciles(db):
    close = LimitDecision("b", B, "sell", "0.065", T + 310, Limit("99", "FOK"))
    result = replay(db, buy(), close)
    assert result["partial"] == result["filled"] == 1
    assert Decimal(result["valuation"]["unrealized_aud"]) == 0
    assert Decimal(result["valuation"]["net_aud"]) == 50 + Decimal(
        result["balance"]["realized_aud"]
    )


def test_subminimum_residual_cannot_be_reported_as_executable(db):
    close = LimitDecision("b", B, "sell", "0.055", T + 310, Limit("99", "FOK"))
    result = replay(db, buy(), close)
    assert result["valuation"]["net_aud"] is None
    assert result["valuation"]["reason"] == "awaiting_new_bid_depth"


def test_venue_rules_pinned_on_resume(db):
    replay(db, buy())
    changed = info()
    changed["filters"][0]["tickSize"] = "0.02"
    with pytest.raises(ValueError, match="mismatch"):
        replay(db, buy(), mode="resume", filters=changed)


def test_halt_and_premature_cancel():
    with pytest.raises(ValueError):
        Rules.parse(dict(info(), status="HALT"))
    with pytest.raises(ValueError):
        buy(cancel=T - 1)
    with pytest.raises(ValueError):
        buy(policy="GTC")


def test_cancel_after_no_book(db):
    order = replace(buy(cancel=T + 1100), decision_ms=T + 950)
    assert replay(db, order)["cancelled"] == 1
    assert first(db)["clock_ms"] == T + 1350


def test_depth_sampling_is_opt_in_and_bounded(monkeypatch):
    monkeypatch.delenv("AUTOTRADER_DEPTH_SAMPLE_MS", raising=False)
    assert Settings().depth_sample_ms == 5000
    assert Settings(depth_sample_ms=250).depth_sample_ms == 250
    for interval in (249, 5001):
        with pytest.raises(ValueError):
            Settings(depth_sample_ms=interval)


def test_sql_probe_rollback_locally(tmp_path):
    from paper_sql_probe import probe

    probe(make_engine(f"sqlite:///{tmp_path / 'retry.db'}"))


def test_cancelled_fok_followed_by_full_fill(db):
    again = replace(buy(qty="0.060"), order_id="retry", decision_ms=T + 320)
    result = replay(db, buy(policy="FOK"), again)
    assert result["filled"] == result["cancelled"] == 1


def test_unavailable_quote_cannot_imply_zero_net_value(db):
    later = replace(buy(qty="0.06"), order_id="later", decision_ms=T + 20000)
    result = replay(db, buy(), later)
    assert result["valuation"]["net_aud"] is None
    assert result["valuation"]["reason"] == "unusable_fx"
