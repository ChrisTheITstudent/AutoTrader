"""Benchmark arithmetic using fixed test requests, independent of either strategy rule."""

from copy import deepcopy
from dataclasses import asdict
from decimal import ROUND_FLOOR, Context, Decimal, Inexact, localcontext

import pytest

from app.backtest.design import BASE, BTC, DAY, ETH, STRESS, Probe, Window
from app.backtest.replay import prepare, replay_trial
from app.strategies.comparison import compare, summarize
from app.strategies.fixtures import FIRST, schedule


@pytest.fixture(scope="module")
def matched():
    # Populate the strategy slots with known posted trades and a no-trade control.
    rows = []
    for day in schedule()[1:]:
        a, b = day.entries
        probes = (Probe(a), Probe(a + 2000, BTC, "sell"),
                  Probe(b, ETH), Probe(b + 2000, ETH, "sell"))
        account = prepare(Window(day.name, day.ticks, probes))
        eth = prepare(Window(day.name, day.ticks, (Probe(a, ETH),)))
        cash = replay_trial(account, "cash", BASE)
        rows.append(dict(
            cash=cash, passive_btc=replay_trial(account, "passive", BASE),
            passive_eth=replay_trial(eth, "passive", BASE),
            momentum=replay_trial(account, "probe", BASE), reversion=deepcopy(cash),
        ))
    return rows


def test_net_paired_differences_include_marked_inventory_and_cash(matched):
    result = compare(matched[0])
    assert result["comparable"]
    # Each round trip spends 9.01891081 AUD and receives respectively
    # 9.08193804 and 9.07296201 AUD. Charges are already in these amounts.
    assert result["arms"]["momentum"]["closed_trades_aud"] == ["0.06302723", "0.05405120"]
    assert result["arms"]["passive_btc"]["open_at_end"]
    assert result["arms"]["passive_eth"]["net_aud"] == "-0.13354764"
    assert result["excess_aud"]["momentum"] == {
        "cash": "0.11707843", "passive_btc": "-0.01865456", "passive_eth": "0.25062607",
    }
    assert result["excess_aud"]["reversion"]["cash"] == "0.00"


def test_three_day_ranges_profit_factor_and_open_positions(matched):
    with localcontext(Context(prec=3, rounding=ROUND_FLOOR, traps=[Inexact])):
        series = tuple(compare(t) for t in matched)
        result = summarize(series)
    assert result["comparable"] and result["days"] == 3
    trades = result["arms"]["momentum"]
    assert trades["loss_days"] == 1 and trades["round_trips"] == 6
    assert trades["fees_aud"] == "0.21681629720"
    assert trades["gross_profit_aud"] == "0.27006094"
    assert trades["gross_loss_aud"] == "0.08937006"
    assert trades["profit_factor"] == "3.021827891802" and not trades["profit_factor_reason"]
    assert trades["net_aud"] == result["excess_aud"]["momentum"]["cash"] == {
        "minimum": "-0.08937006", "maximum": "0.15298251",
    }
    assert trades["return_pct"] == {"minimum": "-0.178740120000", "maximum": "0.305965020000"}
    assert trades["max_drawdown_pct"] == max(
        (t["momentum"]["performance"]["max_drawdown_pct"] for t in matched), key=Decimal,
    )
    held = result["arms"]["passive_btc"]
    assert held["days_with_open_inventory"] == 3
    assert held["round_trips"] == 0 and held["profit_factor"] is None
    assert held["profit_factor_reason"] == "no_closed_trades"


def test_zero_losses_do_not_create_an_infinite_factor(matched):
    a, b, c = matched
    series = (compare(a), compare(b), compare(dict(c, momentum=c["cash"])))
    trades = summarize(series)["arms"]["momentum"]
    assert trades["profit_factor"] is None and trades["profit_factor_reason"] == "no_gross_loss"


@pytest.mark.parametrize("field,value", [
    ("archives", ["unrelated"]), ("evidence_sha256", "0" * 64), ("start_aud", "100.00"),
    ("source", "historical"), ("costs", asdict(STRESS)), ("rules", {}), ("fx_tick", "1"),
])
def test_mismatched_conditions_prevent_comparison(matched, field, value):
    trials = deepcopy(matched[0])
    trials["momentum"]["manifest"][field] = value
    result = compare(trials)
    assert "momentum:unmatched_inputs" in result["reasons"]
    assert not result["comparable"] and result["excess_aud"] is result["arms"] is None


@pytest.mark.parametrize("failure", ["tick", "mark", "summary", "pending", "stopped"])
def test_incomplete_day_never_counts_as_a_cash_day(matched, failure):
    trials = deepcopy(matched[0])
    trial = trials["reversion"]
    if failure == "tick":
        trial["events"].pop(5)
    elif failure == "mark":
        trial["events"][5]["record"]["limits"]["equity"] = None
    elif failure == "summary":
        trial["performance"]["net_aud"] = "1"
    elif failure == "pending":
        trial["pending"] = {"reserved": "8"}
    else:
        trial["status"] = "stopped"
    result = compare(trials)
    assert "reversion:incomplete_day" in result["reasons"]
    assert not result["comparable"] and result["excess_aud"] is None


@pytest.mark.parametrize("fault", ["cash", "substitute", "unfilled", "late"])
def test_passive_requires_the_designated_purchase_and_fill(matched, fault):
    trials = deepcopy(matched[0])
    passive = trials["passive_eth"]
    if fault == "cash":
        trials["passive_eth"] = trials["cash"]
    elif fault == "substitute":
        trials["passive_eth"] = trials["passive_btc"]
    elif fault == "unfilled":
        passive["events"][4]["record"]["outcome"]["status"] = "cancelled"
    else:
        passive["manifest"]["orders"][0]["decision_ms"] += 1
    result = compare(trials)
    assert "passive_eth:no_passive_entry" in result["reasons"]
    assert not result["comparable"]


def test_missing_decision_data_prevents_paired_score_even_after_recovery(matched):
    a, _, c = (compare(t) for t in matched)
    b = compare(matched[1], missing=("momentum",))
    assert b["reasons"] == ["momentum:missing_inputs"]
    result = summarize((a, b, c))
    assert result["days"] == 2 and result["reasons"] == ["incomplete_pairs"]
    assert result["excess_aud"] is result["arms"] is None


def test_no_mixed_costs_duplicate_days_or_practice_substitution(matched):
    a, b, c = (compare(t) for t in matched)
    practice = dict(a, start_ms=FIRST)
    assert c["start_ms"] == FIRST + 3 * DAY
    for days in ((), (a, b), (a, a, c), (a, c, b), (practice, a, b),
                 (a, b, dict(c, costs=asdict(STRESS)))):
        result = summarize(days)
        assert not result["comparable"] and result["excess_aud"] is result["arms"] is None
    with pytest.raises(ValueError):
        compare(dict(matched[0], alternative=matched[0]["cash"]))
