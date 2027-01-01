"""Only synthetic quotes. Exercise costs, delayed labels and causal selection."""

from dataclasses import replace

import pytest

from app.backtest.design import BASE, STRESS
from app.horizons import learning
from app.horizons.entry import Candidate, Entries
from app.horizons.learning import HORIZONS, Study, pattern_seconds
from app.market_data.aud_quote import AudQuote
from app.market_data.micro_models import BookQuote
from app.paper.replay import Costs
from app.watch_replay.comparison import _costed
from app.watch_replay.ledger import quotes
from app.watch_replay.research import SYMBOLS, Quotes
from app.watch_replay.types import Frame

BTC, ETH = SYMBOLS


def pair(btc: float, eth: float = 100, cost: float = 0.5) -> Quotes:
    return {BTC: (btc, btc-cost), ETH: (eth, eth-cost)}


def replay(prices: list[Quotes]) -> list[dict[str, Candidate]]:
    study, entries = Study(), Entries()
    results = []
    for i, row in enumerate(prices):
        study.step(i*2000, row)
        results.append(entries.step(row, study))
    return results


def costed(ask: int, costs: Costs) -> Quotes:
    def side(symbol: str) -> BookQuote:
        return BookQuote(symbol, 1, str(ask-0.01), "1", str(ask), "1", 0)

    fx = AudQuote(0, 0, "1.499", "1.500", "100", "100")
    frame = Frame(0, 0, side(BTC), side(ETH), fx, "kraken_spot")
    return _costed(frame, quotes(frame), costs)


@pytest.mark.parametrize("path,signals", [
    ([297, 297, 293, 294, 295], {"bottom"}),
    ([295, 295, 295, 296, 297], {"peak", "trailing"}),
])
def test_exchange_and_conversion_fees_change_the_choice(path: list[int], signals: set[str]) -> None:
    base = replay([costed(ask, BASE) for ask in path])
    assert not any(base[:-1]) and set(base[-1]) == signals
    for candidate in base[-1].values():
        assert candidate.symbol == BTC and candidate.edge_bps > 10
    assert not any(replay([costed(ask, STRESS) for ask in path]))


@pytest.mark.parametrize("path", [
    [100, 100, 100, 100, 100],  # flat
    [105, 104, 103, 102, 101],  # falling
    [105, 104, 103, 101, 102],  # only one uptick
    [105, 104, 103, 104, 103],  # rebound failed
    [105, 104, 103, 103.1, 103.5],  # lower pre-dip bid below all-in purchase price
])
def test_wait_when_evidence_or_net_recovery_is_missing(path: list[float]) -> None:
    assert not any(replay([pair(value) for value in path]))


def test_exact_buffer_is_not_a_gain_and_fees_are_not_charged_twice() -> None:
    path = [102, 100.6, 98, 99]
    assert not any(replay([pair(v) for v in [*path, 100]]))
    entry = replay([pair(v) for v in [*path, 99.99]])[-1]["bottom"]
    assert entry.edge_bps == pytest.approx(10_000*(100.1/99.99-1))
    assert entry.horizon_s == 10


def test_choose_best_symbol_and_share_momentum_entry_with_trailing() -> None:
    result = replay([pair(100+i, 100+2*i) for i in range(5)])[-1]
    peak = result["peak"]
    assert peak == result["trailing"]
    assert peak.symbol == ETH and peak.horizon_s == 60
    assert peak.edge_bps == pytest.approx(10_000*((107.5/99.5)*(107.5/108)-1))


def test_adaptive_needs_two_scored_horizons_and_never_reads_future_prices() -> None:
    prices = [pair(100+i) for i in range(31)]
    prefix = replay(prices)
    assert all("adaptive_exit" not in choice for choice in prefix[:29])
    choice = prefix[29]["adaptive_exit"]
    assert choice.horizon_s == 10 and choice.symbol == BTC and choice.edge_bps > 10
    assert replay([*prices, pair(50), pair(2)])[:31] == prefix
    assert replay([*prices, pair(200), pair(300)])[:31] == prefix
    assert replay([*prices, pair(131, cost=7)])[-1] == {}


def test_use_frozen_net_estimates_and_recent_error_by_horizon() -> None:
    study = Study()
    for i in range(31):
        study.step(i*2000, pair(100+i))
    short, long = study._models[BTC][:2]
    for horizon, forecast, error in ((short, .005, 20), (long, .01, 90)):
        latest, flat = horizon.queue.pop()
        frozen = replace(latest, forecasts=(0, 0, 0, forecast))
        horizon.queue.append((frozen, flat))
        horizon.results[-1].errors.clear()
        horizon.results[-1].errors.extend([(error, 0)]*8)
    before = study.view()
    choice = Entries().step(pair(130), study)["adaptive_exit"]
    assert choice.horizon_s == 5 and choice.edge_bps == 30
    assert before == study.view()
    short.results[-1].errors.extend([(40, 0)]*32)
    assert "adaptive_exit" not in Entries().step(pair(130), study)


@pytest.mark.parametrize("explicit", [True, False])
def test_wait_for_five_new_prices_after_explicit_or_implicit_gap(explicit: bool) -> None:
    study, entries = Study(), Entries()
    for i in range(40):
        study.step(i*2000, pair(i+100))
    assert "adaptive_exit" in entries.step(pair(139), study)
    if explicit:
        study.step(80000, {})
        assert not entries.step({}, study)
    for i in range(41, 46):
        row = pair(i+100)
        study.step(i*2000, row)
        assert bool(entries.step(row, study)) == (i == 45)


def test_study_and_input_cannot_silently_use_different_buy_quotes() -> None:
    study = Study()
    for i in range(5):
        study.step(i*2000, pair(100+i))
    with pytest.raises(ValueError):
        Entries().step({**pair(104), BTC: (104.5, 103.5)}, study)


@pytest.mark.parametrize("seconds,times,selected", [
    (5, (0, 1998, 4001, 6000, 8000), (0, 1, 2, 3, 4)),
    (10, (0, 2000, 4000, 6000, 8000, 10000), (0, 1, 2, 4, 5)),
    (10, (0, 2001, 3998, 6001, 8003, 10000), (0, 1, 3, 4, 5)),
    (10, (0, 2000, 4000, 6000, 8000, 9999), ()),  # not enough elapsed time
    (5, (0, 3000, 5600, 6900, 8000), ()),  # two targets share one nearest tick
    (10, (0, 3700, 6500, 8300, 10000), ()),
])
def test_pattern_uses_distinct_observed_bids_and_breaks_ties_earlier(seconds, times, selected):
    study = Study()
    observed = [pair(100+i, 100-2*i) for i in range(len(times))]
    for at, row in zip(times, observed, strict=True):
        study.step(at, row)
    for symbol in SYMBOLS:
        expected = tuple(observed[i][symbol][1] for i in selected) or None
        assert study.pattern(symbol, seconds) == expected


@pytest.mark.parametrize("costs", [BASE, STRESS])
def test_gradual_rise_needs_the_selected_window_and_its_own_costed_forecasts(costs):
    study, entries = Study(), Entries()
    signals = {"peak", "trailing", "adaptive_exit"}
    # A 0.04% step at the start cannot cover the fees over the adjacent window.
    # The 30 s change clears the Baseline margin only. Both clear it over 60 s.
    for i in range(80):
        quotes = costed(10000+4*i, costs)
        study.step(i*2000, quotes)
        assert not entries.step(quotes, study)
        assert not entries.step(quotes, study, fixed_s=5)
        assert not entries.step(quotes, study, fixed_s=10)
        thirty = entries.step(quotes, study, fixed_s=30)
        minute = entries.step(quotes, study, fixed_s=60)
        assert set(thirty) == (signals if i >= 49 and costs == BASE else set())
        assert set(minute) == (signals if i >= 79 else set())


def test_pattern_span_and_history_stay_bounded_on_dense_input(monkeypatch):
    assert [pattern_seconds(s) for s in HORIZONS] == [8, *HORIZONS[1:]]
    for invalid in (0, 10.0, 8, True):
        with pytest.raises(ValueError):
            pattern_seconds(invalid)
    monkeypatch.setattr(learning, "HORIZONS", (14400,))
    study = Study()
    # Stress the study clock near its two-samples-per-two-seconds limit.
    count = learning._KEEP+learning._TRIM+1
    for i in range(count):
        study.step(i*1001, pair(100+i))
    assert len(study._sales[BTC]) == learning._KEEP+1
    latest = count-1
    expected = tuple(99.5+latest-round(offset*3_600_000/1001) for offset in (4, 3, 2, 1, 0))
    assert study.pattern(BTC, 14400) == expected


@pytest.mark.parametrize("costs", [BASE, STRESS])
def test_confirmed_dip_uses_longer_pattern_with_a_real_forecast(costs):
    study, entries = Study(), Entries()
    rise = [10000+14*i for i in range(84)]
    dip = [rise[-1]-220+8*i for i in range(9)]
    for i, ask in enumerate([*rise, *([rise[-1]]*8), *dip]):
        quotes = costed(ask, costs)
        study.step(i*2000, quotes)
        fixed = entries.step(quotes, study, fixed_s=30)
        if i < 100:
            assert "bottom" not in fixed
    # Five adjacent prices show a rise. Over 30 s we also observe the dip.
    assert "bottom" not in entries.step(quotes, study)
    assert fixed["bottom"].horizon_s == 30
    assert fixed["bottom"].edge_bps > 10
    assert "peak" not in fixed and "trailing" not in fixed
