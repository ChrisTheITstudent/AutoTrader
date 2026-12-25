"""Offline boundary checks for the approved D2/D3 projection. No order posting."""

from copy import deepcopy
from dataclasses import replace
from decimal import Decimal as D
from decimal import localcontext

import pytest
from paper_sql_probe import B, T, info

from app.market_data.aud_quote import AudQuote
from app.market_data.models import FeedError
from app.paper.history import LimitDecision, Portfolio, Position
from app.paper.replay import Costs
from app.paper.venue import Limit, Rules
from app.risk.pricing import Market, assess_buy, equity

E = "ETHUSDT"
RULES = {
    B: Rules.parse(info()),
    E: Rules.parse(dict(info(), baseAsset="ETH", symbol=E)),
}
FLAT = Portfolio({B: Position(), E: Position()})
ORDER = LimitDecision("purchase", B, "buy", "0.060", T, Limit("100", "FOK"))
COSTS = Costs()


def market(*, capacity="100", bid="99.99", size="1"):
    books = {}
    for symbol in (B, E):
        books[symbol] = dict(
            symbol=symbol,
            update_id=1,
            bids=[[str(D(bid) - i * D(".01")), size] for i in range(20)],
            asks=[[str(100 + i * D(".01")), size] for i in range(20)],
        )
    quote = AudQuote(T, T, "1.499", "1.500", capacity, capacity)
    return Market(books, quote, "kraken_spot", D(".00001"))


def assess(**changes):
    args = dict(
        portfolio=FLAT,
        market=market(),
        rules=RULES,
        costs=COSTS,
        used={},
        sold={},
        order=ORDER,
        initial_equity=D(50),
        opening=D(50),
        peak=D(50),
    )
    return assess_buy(**(args | changes))


def test_two_stressed_exits_with_rounding_and_no_posting():
    snapshot = market()
    used = {("kraken_spot", T, "sell"): D(1)}
    original = deepcopy((snapshot, used, FLAT))
    with localcontext() as ctx:
        ctx.prec = 6
        report = assess(market=snapshot, used=used)
    assert (snapshot, used, FLAT) == original
    assert report["reasons"] == [] and report["outcomes"] == 1
    assert report["exchange_fee_usdt"] == D("0.006")
    assert report["fx_fee_aud"] == D("0.009009")
    assert report["debit"] == report["exposure"] == D("9.018009")
    # 99.99 falls to 98.99 at the venue tick. FX falls from 1.499 to 1.48401.
    assert report["projected_equity"] == D("49.95711438")
    assert report["stressed_before"] == 0
    assert report["stressed_after"] == D("8.79650954")
    exit_leg = report["worst_exits"][B]
    assert exit_leg["gross_usdt"] == D("5.9394")
    assert exit_leg["exchange_fee_usdt"] == D("0.0059394")
    assert exit_leg["fx_aud"] == D("1.48401")
    assert exit_leg["fx_fee_aud"] == D("0.00880532")
    assert exit_leg["candidate_cash_delta_aud"] == report["stressed_after"]
    assert report["stressed_equity"] == D("49.77850054")
    assert report["loss"] == D("0.22149946")
    assert report["cap"] == D("24.97855719")
    assert report["allowance"] == D("0.25")
    assert assess(market=replace(snapshot, fx_tick=D(".001")))["loss"] > report["loss"]


@pytest.mark.parametrize(
    "initial,allowed,refused",
    [
        ("44.299894", "0.22149947", False),
        ("44.299892", "0.22149946", False),
        ("44.29989199", "0.22149945", True),
    ],
)
def test_lower_prior_equity_and_allowance_floor(initial, allowed, refused):
    report = assess(initial_equity=D(initial))
    assert report["allowance"] == D(allowed)
    assert ("loss_limit" in report["reasons"]) is refused
    assert assess(initial_equity=D(55))["allowance"] == D("0.25")


@pytest.mark.parametrize("delta", ["-0.00000001", "0", "0.00000001"])
def test_shared_exposure_cap_at_a_single_unit(delta):
    basis = D("15.44810988") + D(delta)
    account = Portfolio({B: Position(), E: Position(D(".06"), basis)}, D(40), D(0), basis - 10)
    result = assess(portfolio=account, opening=D(48))
    assert result["cap"] == D("24.46611888")
    assert result["exposure"] == result["cap"] + D(delta)
    assert ("exposure_limit" in result["reasons"]) is (D(delta) > 0)
    assert result["loss"] == D("0.22149946")  # Existing inventory cancels from incremental loss.


def test_higher_ask_wins_over_basis_even_for_another_symbol():
    portfolio = Portfolio({B: Position(), E: Position(D(".11"), D("15"))}, D(35))
    report = assess(portfolio=portfolio)
    assert report["exposure"] == D("25.518009")
    assert "exposure_limit" in report["reasons"]


def test_projected_loss_reports_all_breaches_without_changing_account():
    report = assess(order=replace(ORDER, quantity="0.16"), opening=D(51), peak=D(55))
    assert set(report["reasons"]) == {"projected_daily_loss", "projected_drawdown", "loss_limit"}
    assert FLAT.cash_aud == 50


def test_partial_below_exit_minimum_blocks_entire_request():
    # The 0.05 partial can be bought for five USDT but cannot be liquidated for five.
    with pytest.raises(FeedError, match="venue_notional"):
        assess(order=replace(ORDER, limit=Limit("100", "IOC")))
    assert assess()["reasons"] == []


def test_ioc_enumerates_every_eligible_fill_and_refuses_unbounded_work():
    order = replace(ORDER, limit=Limit("100", "IOC"))
    rules = RULES | {B: replace(RULES[B], min_qty=D("0.055"))}
    result = assess(order=order, rules=rules)
    assert result["outcomes"] == 6 and result["worst_quantity"] == D(".06")
    assert result["debit"] == result["worst_debit"]
    assert result["reasons"] == []
    fine = RULES | {B: replace(RULES[B], step=D("0.00001"))}
    with pytest.raises(FeedError, match="unbounded_partial_risk"):
        assess(order=replace(order, quantity="0.1"), rules=fine)


def test_both_assets_compete_for_the_same_fx_capacity():
    portfolio = Portfolio(dict.fromkeys((B, E), Position(D(".06"), D(9))), D(32))
    used = {("kraken_spot", T, "sell"): D(1)}
    snapshot = market(capacity="12")
    assert equity(portfolio, snapshot, RULES, COSTS, {}, {}) == D("49.95024676")
    with pytest.raises(FeedError, match="insufficient_fx_depth"):
        equity(portfolio, snapshot, RULES, COSTS, used, {})
    assert used == {("kraken_spot", T, "sell"): D(1)}
    with pytest.raises(FeedError, match="awaiting_new_bid_depth"):
        equity(portfolio, snapshot, RULES, COSTS, {}, {B: 1})


def test_missing_or_unexecutable_depth_and_stressed_slippage():
    with pytest.raises(FeedError, match="insufficient_depth"):
        assess(market=market(size="0.001"))
    with pytest.raises(FeedError, match="insufficient_fx_depth"):
        assess(market=market(capacity="6"))
    snapshot = market(size="0.03")
    for index, level in enumerate(snapshot.books[B]["bids"][1:]):
        level[0] = str(D(96) - index * D("0.01"))
    with pytest.raises(FeedError, match="excessive_slippage"):
        assess(market=snapshot)
    snapshot = market(size="0.03")
    report = assess(market=snapshot)
    assert report["stressed_after"] < assess()["stressed_after"]


@pytest.mark.parametrize("tick", [D(0), D("NaN"), D("-1"), D(".01"), 0.01])
def test_invalid_fx_ticks_are_unusable(tick):
    with pytest.raises(FeedError, match="invalid_fx_tick"):
        replace(market(), fx_tick=tick)
