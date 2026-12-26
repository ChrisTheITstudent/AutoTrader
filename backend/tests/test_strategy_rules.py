"""Exercise the two frozen hypotheses on fresh M5 rows from invented ticks."""

import json
from dataclasses import replace
from decimal import ROUND_UP, Context, Inexact, localcontext

import pytest

from app import influences
from app.backtest.design import BASE, BTC, ETH, START, STRESS
from app.backtest.tape import Tick, build
from app.strategies.rules import KEYS, RULES, evaluate

AT = START + 1500


def sample(prices=("98", "99", "100"), *, at=AT, gap=False, tied="100", symbol=BTC):
    ticks = tuple(
        Tick(START + i * 500, price, price, depth=not (gap and i == 2))
        for i, price in enumerate((*prices, tied))
    )
    segments, _ = build(ticks)
    report = json.loads(influences.evaluate(segments, (at,), source="synthetic"))
    rows = {r["key"]: r for r in report["rows"] if r["symbol"] == symbol}
    return tuple(rows[k] for k in KEYS)


def test_momentum_exact_fee_rounding_and_adverse_ticks():
    rows = sample()
    with localcontext(Context(prec=3, rounding=ROUND_UP, traps=[Inexact])):
        result = evaluate("momentum", BTC, AT, rows, BASE)
    assert result["action"] == "enter" and result["available"]
    # Repeat the change from 99 to 100, then round the projected ask down to the tick.
    assert result["forecast_ask_usdt"] == "101.01"
    assert result["entry_usdt"] == "100.02"
    assert result["exit_usdt"] == "100.98"
    assert result["quantity"] == "0.060"
    # Buy 6.0012 USDT plus the exchange fee at 1.500 AUD, then add rounded FX fees.
    assert result["entry_exchange_fee_usdt"] == "0.00600120"
    assert result["entry_fx_fee_aud"] == "0.00901081"
    assert result["debit_aud"] == "9.01981261"
    # Sell 6.0588 USDT less the exchange fee at 1.499 AUD, then deduct rounded FX fees.
    assert result["exit_exchange_fee_usdt"] == "0.00605880"
    assert result["exit_fx_fee_aud"] == "0.00907306"
    assert result["proceeds_aud"] == "9.06398599"
    assert result["edge_aud"] == "0.04417338"
    assert result == evaluate("momentum", BTC, AT, sample(tied="314.15"), BASE)


def test_reversion_uses_prior_three_trades_and_requires_a_decline():
    rows = sample(("102", "101", "100"), symbol=ETH)
    result = evaluate("reversion", ETH, AT, rows, BASE)
    assert result["action"] == "enter" and result["forecast_ask_usdt"] == "101.00"
    assert result["edge_aud"] == "0.04327577"
    assert evaluate("momentum", ETH, AT, rows, BASE)["reason"] == "no_setup"
    assert evaluate("reversion", BTC, AT, sample(), BASE)["reason"] == "no_setup"


@pytest.mark.parametrize("previous,costs,action,edge", [
    ("99.49", BASE, "abstain", "-0.00070673"),
    ("99.48", BASE, "enter", "0.00019087"),
    ("99.40", BASE, "enter", "0.00737169"),
    ("99.40", STRESS, "abstain", "-0.01067531"),
])
def test_net_edge_near_break_even_and_under_elevated_fees(previous, costs, action, edge):
    result = evaluate("momentum", BTC, AT, sample(("98", previous, "100")), costs)
    assert result["available"] and result["action"] == action and result["edge_aud"] == edge
    assert result["reason"] == ("positive_edge" if action == "enter" else "costs_exceed_move")


@pytest.mark.parametrize("prices", [
    ("100", "100", "100"),  # no change
    ("104", "99", "100"),  # rising but under the average
    ("95", "101", "100"),  # falling but above the average
])
def test_disagreement_and_flat_paths_abstain(prices):
    rows = sample(prices)
    for rule in RULES:
        result = evaluate(rule, BTC, AT, rows, BASE)
        assert result["available"] and result["reason"] == "no_setup"
        assert result["action"] == "abstain" and result["edge_aud"] is None


@pytest.mark.parametrize("at,gap,reason", [
    (START, False, "missing"),
    (START + 1000, False, "insufficient_history"),
    (AT, True, "inconsistent_market"),
])
def test_tied_trade_or_old_book_cannot_support_an_entry(at, gap, reason):
    rows = sample(at=at, gap=gap)
    for rule in RULES:
        result = evaluate(rule, BTC, at, rows, BASE)
        assert not result["available"] and result["reason"] == reason
        assert result["action"] == "abstain" and result["edge_aud"] is None


def test_expired_oldest_trade_blocks_an_otherwise_usable_window():
    ticks = tuple(Tick(START + t, price) for t, price in (
        (0, "98"), (500, "99"), (1000, "100"), (15002, "101"),
    ))
    segments, _ = build(ticks)
    times = (START + 15000, START + 15001)
    report = json.loads(influences.evaluate(segments, times, source="synthetic"))
    results = []
    for at in times:
        rows = {r["key"]: r for r in report["rows"] if r["symbol"] == BTC and r["at_ms"] == at}
        results.append(evaluate("momentum", BTC, at, tuple(rows[k] for k in KEYS), BASE))
    assert results[0]["action"] == "enter"
    assert not results[1]["available"] and results[1]["reason"] == "stale"


@pytest.mark.parametrize("field,bad", [
    ("symbol", ETH), ("key", "other"), ("unit", "bps"), ("at_ms", AT + 1),
    ("version", True), ("version", 2), ("stage", "retired"), ("reason", "stale"),
    ("value", "NaN"), ("value", "1e100"), ("value", 100), ("value", None),
    ("refs", []), ("coverage", {"future": True}),
])
def test_bad_or_unexpected_m5_fields_refused(field, bad):
    rows = sample()
    rows[0][field] = bad
    with pytest.raises(ValueError):
        evaluate("momentum", BTC, AT, rows, BASE)


@pytest.mark.parametrize("field,bad", [
    ("event_ms", START - 16000), ("available_ms", AT), ("available_ms", AT + 1),
    ("available_ms", START), ("sha256", "0" * 64), ("id", True), ("source", "other"),
    ("kind", "depth"),
])
def test_stale_tied_future_or_mismatched_trade_ref_refused(field, bad):
    rows = sample()
    rows[0]["refs"][0][field] = bad
    with pytest.raises(ValueError):
        evaluate("momentum", BTC, AT, rows, BASE)


def test_nonconsecutive_and_reordered_windows_or_looser_costs_refused():
    rows = sample()
    with pytest.raises(ValueError):
        evaluate("momentum", BTC, AT, rows[::-1], BASE)
    with pytest.raises(ValueError):
        evaluate("unreviewed", BTC, AT, rows, BASE)
    with pytest.raises(ValueError):
        evaluate("momentum", BTC, AT, rows, replace(BASE, taker_bps=1))
    rows[-1]["refs"][0]["id"] = 0
    with pytest.raises(ValueError):
        evaluate("momentum", BTC, AT, rows, BASE)
