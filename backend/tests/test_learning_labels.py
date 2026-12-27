"""Cross-check the invented opportunity labels without using the forecast model."""

from fractions import Fraction
from math import ceil, floor

import pytest

from app.backtest.design import BASE, STRESS
from app.learning.data import tape
from app.strategies.fixtures import MarketDay
from app.strategies.simulation import alternative, sample


def _posted(price, bps, buy):
    # Count units of 0.00000001. Both fees round up. Only sale proceeds round down.
    gross = price * Fraction("0.060") * 10**8
    fee = ceil(gross * bps / 10000)
    converted = ((gross + fee) * Fraction("1.500") if buy
                 else (gross - fee) * Fraction("1.499"))
    conversion_fee = ceil(converted * bps / 10000)
    units = ceil(converted) + conversion_fee if buy else floor(converted) - conversion_fee
    return Fraction(units, 10**8)


def test_all_features_and_labels_from_ticks_with_exact_rational_arithmetic(learning_blocks):
    _check_all(learning_blocks, tape, {Fraction("0.25"), 1, 4})


def test_optimisation_features_and_labels(optimisation_blocks):
    from app.optimisation.schedule import tape as schedule

    _check_all(optimisation_blocks, schedule, {Fraction("0.25"), Fraction("0.5"), 2, 4})


def _check_all(learning_blocks, schedule, expected_sizes):
    assert len(learning_blocks) == 8
    sizes = set()
    checked = 0
    for i, block in enumerate(learning_blocks):
        ticks = schedule(i)
        assert len(ticks) == 120
        assert len(block.features) == len(block.baseline) == len(block.stress) == 24
        for j, feature in enumerate(block.features):
            slot, asset = divmod(j, 2)
            window = ticks[10 * slot:10 * slot + 10]
            prices = [Fraction(t.btc if asset == 0 else t.eth) for t in window]
            symbol = ("BTCUSDT", "ETHUSDT")[asset]
            at = window[3].at_ms
            assert (feature.at_ms, feature.symbol) == (at, symbol)
            assert feature.available_ms == (at - 1000, at - 500, at - 500)
            move = round((prices[2] / prices[1] - 1) * 10000, 12)
            ask_size = Fraction(window[2].ask_qty)
            sizes.add(ask_size)
            pressure = (1 - ask_size) / (1 + ask_size)
            assert feature.x == (format(move / 100, ".12f"), format(pressure, ".12f"))

            for case, rows, bps, offset in (
                ("baseline", block.baseline, 10, 1), ("stress", block.stress, 15, 2),
            ):
                row = rows[j]
                assert (row.at_ms, row.symbol, row.cost_case) == (at, symbol, case)
                assert (row.buy_ms, row.sell_ms) == (at + offset * 500, at + 2000 + offset * 500)
                assert row.mature_ms == at + 3000
                ask, bid = prices[3 + offset], prices[7 + offset] - Fraction("0.01")
                assert (Fraction(row.ask), Fraction(row.bid)) == (ask, bid)
                debit, proceeds = _posted(ask, bps, True), _posted(bid, bps, False)
                assert (Fraction(row.debit_aud), Fraction(row.proceeds_aud)) == (debit, proceeds)
                assert Fraction(row.net_aud) == proceeds - debit
                assert row.won is (proceeds > debit)
                checked += 1
    assert sizes == expected_sizes
    assert checked == 384


@pytest.mark.parametrize("index", [4, 5])
def test_selected_labels_against_isolated_m7_round_trips(learning_blocks, index):
    # The first slot on either side of the reversal goes through M4 admission and settlement.
    observed = sample(MarketDay("label_check", tape(index)[:20]))
    block = learning_blocks[index]
    for costs, rows in ((BASE, block.baseline), (STRESS, block.stress)):
        for label in rows[:2]:
            trip = alternative(observed, costs, label.at_ms, label.symbol)
            assert trip["status"] == "closed"
            assert trip["counts"]["settlement_filled"] == 2
            assert trip["horizon_ms"] == label.mature_ms
            assert trip["net_aud"] == label.net_aud
