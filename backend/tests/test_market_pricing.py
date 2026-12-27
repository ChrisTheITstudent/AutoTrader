"""Exact costs for a single synthetic lot. No orders or account state."""

from dataclasses import replace
from decimal import Decimal as D
from decimal import localcontext

import pytest

from app.markets.models import CATALOGUE, Book
from app.markets.pricing import price

AUD = next(row for row in CATALOGUE if row.id == "au-share")
COIN = replace(next(row for row in CATALOGUE if row.id == "coin-a"), lot=D(".06"))
LOCAL = Book(AUD.id, AUD.venue, 1, 100, 101, D("10.00"), D("10.01"), D(1), D(1))
FOREIGN = Book(COIN.id, COIN.venue, 1, 100, 101, D("99.99"), D("100"), D(".06"), D(".06"))
FX = Book("USDT/AUD", "SIM-USDT", 1, 99, 101, D("1.499"), D("1.500"), D("5.99340060"), D("6.006"))


def test_direct_aud_has_no_conversion_or_conversion_fee():
    quote, reasons = price(AUD, LOCAL, None)
    assert not reasons
    assert quote == {
        "bid": "10.00", "ask": "10.01", "fxBid": "1", "fxAsk": "1",
        "entry": "10.02001000", "exit": "9.99000000", "cost": "0.03001000",
        "fees": "0.02001000", "stress": "0.12991000", "cap": "24.98499500",
        "observedAt": 100, "fxAt": None,
    }
    assert price(AUD, LOCAL, FX) == price(COIN, FOREIGN, None) == (
        None, ["Incorrect conversion route"]
    )


def test_fee_adjusted_conversion_capacity_and_both_tick_floors():
    # Entry converts 6.006, resale converts 5.99340060. The stressed bids
    # drop to 98.99 and 1.4840, then the exit fee calculation runs once.
    with localcontext() as ctx:
        ctx.prec = 4
        quote, reasons = price(COIN, FOREIGN, FX)
    assert not reasons
    assert quote == {
        "bid": "99.99", "ask": "100", "fxBid": "1.499", "fxAsk": "1.500",
        "entry": "9.01800900", "exit": "8.97512338", "cost": "0.04288562",
        "fees": "0.03598622", "stress": "0.22155873", "cap": "24.97855719",
        "observedAt": 100, "fxAt": 99,
    }


@pytest.mark.parametrize("field", ["bid_qty", "ask_qty"])
def test_one_unit_short_never_prices_a_partial_lot(field):
    short = replace(FOREIGN, **{field: D("0.05999999")})
    assert price(COIN, short, FX) == (None, ["Insufficient market depth"])
    thin_fx = replace(FX, **{field: getattr(FX, field) - D(".00000001")})
    assert price(COIN, FOREIGN, thin_fx) == (None, ["Insufficient conversion depth"])


@pytest.mark.parametrize(
    "minimum,leg",
    [("10.02", "Entry"), ("10.01", "Exit"), ("10.00", "Stressed exit")],
)
def test_both_exits_and_entry_require_venue_minimum(minimum, leg):
    assert price(replace(AUD, minimum=D(minimum)), LOCAL, None) == (
        None, [f"{leg} below venue minimum"]
    )
    assert price(replace(AUD, minimum=D("9.90")), LOCAL, None)[1] == []


def test_no_rounding_an_invalid_lot_or_inventing_a_price_for_a_zero_stressed_bid():
    for size in ("0", "-1", ".99"):
        assert price(replace(AUD, lot=D(size)), LOCAL, None) == (None, ["Invalid lot size"])
    assert price(COIN, FOREIGN, replace(FX, bid=D(".0001"))) == (
        None, ["Nonpositive value after costs"]
    )


@pytest.mark.parametrize(
    "ask,loss,count",
    [
        ("10.12997002", "0.25000000", 0), ("10.12997003", "0.25000001", 1),
        ("10.87922076", "0.99999999", 1), ("10.87922077", "1.00000000", 2),
        ("14.87522476", "4.99999999", 2), ("14.87522477", "5.00000000", 3),
    ],
)
def test_fixed_starting_balance_projection_boundaries(ask, loss, count):
    quote, reasons = price(replace(AUD, tick=D(".00000001")), replace(LOCAL, ask=D(ask)), None)
    assert quote and quote["stress"] == loss
    assert reasons == [
        "Stressed loss exceeds AUD 0.25", "Reaches 2% daily loss limit", "Reaches 10% drawdown stop"
    ][:count]


@pytest.mark.parametrize("ask,exceeds", [("24.63403263", False), ("24.63403264", True)])
def test_exposure_cap_uses_projected_equity_and_floors_the_last_unit(ask, exceeds):
    book = replace(LOCAL, bid=D("24.00000002"), ask=D(ask))
    quote, reasons = price(replace(AUD, tick=D(".00000001")), book, None)
    assert quote and quote["cap"] == ("24.65866666" if exceeds else "24.65866667")
    assert ("Exceeds exposure cap" in reasons) is exceeds


def test_unaffordable_entry_keeps_the_estimate_and_explains_both_limits():
    quote, reasons = price(AUD, replace(LOCAL, bid=D("50.00"), ask=D("50.01")), None)
    assert quote and quote["cap"] == "0.00000000"
    assert reasons[:2] == ["Exceeds AUD 50 cash", "Exceeds exposure cap"]
