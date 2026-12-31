"""Drive every exit policy through the actual reservation and fill worker."""

from decimal import Context, localcontext
from decimal import Decimal as D

import pytest
from test_forward_accounts import BTC, ETH, T, assess, tape

from app.backtest.design import BASE, STRESS
from app.horizons.entry import Candidate
from app.horizons.strategies import LOSS, NAMES, Strategy, _Position
from app.risk.limits import next_boundary_ms


def walk(rows, key, costs=BASE, *, horizon=60, skipped=(), requests=(0,), start=T):
    a = Strategy(key, costs)
    signal = Candidate(BTC, 220, horizon, "Synthetic positive signal")
    result = []
    with localcontext(Context(prec=160)):
        for i, raw in enumerate(rows):
            if i in skipped:
                continue
            a.step(assess(raw, start), signal if i in requests else None, i-1 in skipped)
            result.append(a.view())
    return result


@pytest.fixture(scope="module")
def loss():
    return tape([90, 90, 88, 88, 90, 90])


@pytest.mark.parametrize("cost", [BASE, STRESS])
@pytest.mark.parametrize("key", NAMES)
def test_fees_can_take_a_small_price_move_through_the_frozen_budget(loss, key, cost):
    _, fill, ask, sold, _, again = walk(loss, key, cost, requests=(0, 4))
    budget = D(fill["budget_aud"])
    # The raw AUD drop alone is smaller than the budget. Full liquidation
    # including fees, the two spreads and actual depth takes it past the limit.
    assert D(fill["point"]["qty"])*2*D("1.5") < budget == D(".25")
    assert -D(ask["position_net_aud"]) > budget and ask["exit_reason"] == LOSS
    assert ask["summary"]["pending"] and ask["point"]["action"] == "request_sell"
    assert D(ask["point"]["fees"]) == D(fill["point"]["fees"]) > 0
    assert sold["point"]["action"] == "sell" and sold["loss_breaches"] == 1
    assert D(sold["summary"]["realised_aud"]) == D(ask["position_net_aud"])
    assert D(sold["summary"]["fees_aud"]) > D(ask["point"]["fees"])
    assert D(sold["worst_overrun_aud"]) == -D(ask["position_net_aud"])-budget
    # A new position has a fresh, smaller risk allowance after a realised loss.
    assert again["point"]["action"] == "buy"
    assert D(again["budget_aud"]) == (D(sold["point"]["cash"])/200).quantize(
        D("1e-8"), rounding="ROUND_FLOOR"
    ) < budget
    assert again["triggers"] == 1 and again["exit_reason"] is None


@pytest.fixture(scope="module")
def delayed():
    return tape([100, 100, 96, 94, 99, 99])


@pytest.mark.parametrize("key", NAMES)
def test_protective_intent_survives_a_failed_sale_and_rebound(delayed, key):
    _, _, hit, refused, next_request, filled = walk(delayed, key)
    assert hit["triggers"] == 1 and refused["point"]["reason"] == "fok_unfilled"
    assert hit["point"]["fees"] == refused["point"]["fees"] == next_request["point"]["fees"]
    assert refused["summary"]["closed"] == 0 and refused["point"]["asset"] == BTC
    assert D(next_request["position_net_aud"]) > -D(".25")
    assert next_request["exit_reason"] == LOSS and next_request["summary"]["pending"]
    assert filled["summary"]["closed"] == filled["triggers"] == 1
    assert filled["point"]["asset"] is None and filled["loss_breaches"] == 0


def test_gap_can_mark_a_loss_but_cannot_fill_an_exit(delayed):
    _, _, gap, request, sale = walk(delayed, "bottom", STRESS, skipped=(2,))
    assert gap["point"]["action"] == "gap" and gap["exit_reason"] == LOSS
    assert not gap["summary"]["pending"] and gap["triggers"] == 1
    assert request["point"]["action"] == "request_sell" and sale["point"]["action"] == "sell"


def test_unrelated_quote_failure_does_not_hide_a_loss():
    rows = tape([100, 100, 96, 99, 99])
    rows[2]["depth"][ETH] = None
    rows[2]["frame"]["symbols"][ETH]["book"] = None
    _, _, gap, request, sale = walk(rows, "peak")
    assert gap["point"]["action"] == "gap" and gap["exit_reason"] == LOSS
    assert gap["point"]["asset"] == BTC and not gap["summary"]["pending"]
    assert request["point"]["action"] == "request_sell" and sale["triggers"] == 1


def test_daily_loss_blocks_new_buys_but_allows_protective_sale():
    _, _, hit, sold, buy, last = walk(tape([100, 100, 88, 88, 100, 100]), "trailing",
                                      requests=(0, 4))
    assert hit["point"]["stop"] == "daily loss suspension"
    assert hit["exit_reason"] == LOSS and sold["point"]["action"] == "sell"
    assert buy["point"]["action"] == "refused" and not last["summary"]["pending"]
    assert last["point"]["asset"] is None and last["point"]["cash"] == sold["point"]["cash"]


def test_terminal_drawdown_never_invents_an_exit_or_a_later_price():
    rows = tape([100, 100, 200, 100, 120, 90])
    _, _, peak, stopped, later, last = walk(rows, "peak", requests=(0, 4))
    assert D(peak["position_net_aud"]) > 8
    for item in (stopped, later, last):
        assert item["point"]["stop"] == "drawdown" and item["point"]["asset"] == BTC
        assert item["summary"]["closed"] == item["loss_breaches"] == 0
        assert not item["summary"]["pending"]
    assert last["position_net_aud"] is None and last["summary"]["net_aud"] is None


def test_midnight_blocks_a_request_and_preserves_protective_exit_after_cut():
    start = next_boundary_ms(T)-20_000
    rows = tape([100, 100]+[96]*12, start=start)
    history = walk(rows, "adaptive_exit", start=start, requests=(0, 13))
    assert history[2]["exit_reason"] == LOSS
    assert history[2]["point"]["reason"] == "avoid_pending_at_midnight"
    assert history[10]["point"]["action"] == "gap" and not history[10]["summary"]["pending"]
    assert history[11]["point"]["action"] == "request_sell"
    assert history[12]["point"]["action"] == "sell"
    assert history[13]["point"]["stop"] == "missing midnight evidence"
    assert not history[13]["summary"]["pending"]


def test_bottom_takes_the_net_recovery_and_adaptive_uses_issue_clock():
    rows = tape([100, 100, 103, 103, 103])
    bottom = walk(rows, "bottom", horizon=10)
    assert bottom[2]["exit_reason"] == "Recovery target" and bottom[3]["summary"]["wins"] == 1
    adaptive = walk(rows, "adaptive_exit", horizon=5)
    assert adaptive[2]["exit_reason"] is None and adaptive[3]["exit_reason"] == "Holding deadline"
    assert adaptive[4]["summary"]["wins"] == 1


@pytest.mark.parametrize("key", ["trailing", "adaptive_exit"])
def test_dynamic_floor_never_retreats_and_triggers_on_equality(key):
    pos = _Position(key, Candidate(BTC, 500, 60, "synthetic"), T, D(9), D(".25"))
    for i, value in enumerate([".01", ".04", ".05", ".11", ".20", ".16"]):
        prior = pos.floor
        pos.observe(T+i*2000, D(value), False)
        assert pos.floor >= prior and pos.reason is None
        if i < 2:
            assert pos.floor == -D(".25")
    assert pos.peak == D(".20") and pos.floor == D(".14")
    pos.observe(T+12000, pos.floor, False)
    assert pos.reason == "Trailing floor"
    pos.observe(T+14000, -pos.budget, False)
    assert pos.reason == LOSS


def test_gap_resets_decline_confirmation_but_keeps_exit_floor():
    p = _Position("peak", Candidate(BTC, 400, 60, "synthetic"), T, D(9), D(".25"))
    for i, value in enumerate([D(".2"), D(".15"), None, D(".12"), D(".09")]):
        p.observe(T+i*2000, value, value is None)
        assert p.reason is None and p.floor == D("-.25")
    p.observe(T+10000, D(".07"), False)
    assert p.reason == "Two declines after a gain"


@pytest.mark.parametrize("cost", [BASE, STRESS])
@pytest.mark.parametrize("horizon", [5, 10])
def test_old_depth_cannot_fill_after_signal_expires(cost, horizon):
    from copy import deepcopy

    prices = tape([100]*8)
    original = prices[0]
    for raw in prices[1:-1]:
        raw["depth"] = deepcopy(original["depth"])
        for k, frame in raw["frame"]["symbols"].items():
            frame["book"] = deepcopy(original["frame"]["symbols"][k]["book"])
    states = walk(prices, "adaptive_exit", cost, horizon=horizon)
    assert all(row["summary"]["pending"] for row in states[:-1])
    last = states[-1]
    assert last["point"]["reason"] == "cancelled_in_flight"
    assert last["point"]["asset"] is None and not last["summary"]["pending"]
    assert D(last["point"]["fees"]) == 0 and D(last["point"]["cash"]) == 50


@pytest.mark.parametrize("cost", [BASE, STRESS])
def test_cancellation_keeps_an_earlier_exchange_event_received_late(cost):
    from copy import deepcopy

    prices = tape([100]*4)
    for raw in prices[1:3]:
        raw["depth"] = deepcopy(prices[0]["depth"])
        for k, frame in raw["frame"]["symbols"].items():
            frame["book"] = deepcopy(prices[0]["frame"]["symbols"][k]["book"])
    # Last receipt is after 5 s, but the order filled on an event just before 5 s.
    from app.risk.recording import digest

    book = prices[3]["depth"][BTC]
    book["event_ms"] = prices[0]["at_ms"]+4999
    prices[3]["frame"]["symbols"][BTC]["book"]["sha256"] = digest(book)
    state = walk(prices, "adaptive_exit", cost, horizon=5)[-1]
    assert state["point"]["action"] == "buy"
    assert state["exit_reason"] == "Holding deadline" and state["point"]["asset"] == BTC


@pytest.mark.parametrize("cost", [BASE, STRESS])
def test_below_venue_minimum_proves_a_breach_without_a_fictitious_mark(cost):
    states = walk(tape([100, 100, 40, 40, 100, 100]), "peak", cost)
    for row in states[2:4]:
        assert row["point"]["action"] == "gap" and row["exit_reason"] == LOSS
        assert row["summary"]["net_aud"] is row["position_net_aud"] is None
        assert row["triggers"] == 1 and row["loss_breaches"] == 0
        assert row["point"]["asset"] == BTC and not row["summary"]["pending"]
    assert states[4]["point"]["action"] == "request_sell"
    assert states[5]["point"]["action"] == "sell"
