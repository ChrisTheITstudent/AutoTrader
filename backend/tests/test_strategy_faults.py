"""Faults in the first synthetic holdout, with the actual M4 risk ledger."""

from dataclasses import replace
from decimal import Decimal

import pytest

from app.backtest.design import BASE, BTC, ETH
from app.strategies.fixtures import schedule
from app.strategies.simulation import alternative, sample, strategy


def observe(changes, *, stop=None, length=20):
    day = schedule()[1]
    ticks = tuple(replace(t, **changes.get(i, {})) for i, t in enumerate(day.ticks[:length]))
    return sample(replace(day, ticks=ticks, stop_ms=ticks[stop].at_ms if stop else None))


def requests(trial):
    return [(r["symbol"], r["side"]) for r in trial["manifest"]["orders"]]


@pytest.mark.parametrize("fault", ["thin", "unknown"])
def test_no_short_after_failed_entry_and_a_later_independent_round_trip(fault):
    edit = {"ask_qty": "0.051"} if fault == "thin" else {"orders_known": False}
    observed = observe({4: edit})
    trial, choices, _ = strategy(observed, BASE, "momentum")
    assert [c["selected"] for c in choices] == [BTC, ETH]
    assert requests(trial) == [(BTC, "buy"), (ETH, "buy"), (ETH, "sell")]
    assert [r["exit_reason"] for r in trial["exit_reviews"]] == ["no_fill", "exit_requested"]
    assert trial["accounting"]["counts"]["settlement_filled"] == 2
    assert Decimal(trial["accounting"]["positions"][BTC]["quantity"]) == 0
    events = trial["events"]
    assert events[3]["record"]["decision"]["status"] == "reserved"
    if fault == "thin":
        assert events[4]["record"]["outcome"]["reasons"] == ["fok_unfilled"]
        other = alternative(observed, BASE, observed.day.entries[0], BTC)
        assert other["status"] == "unavailable" and other["net_aud"] is None
    else:
        assert events[4]["record"]["outcome"]["reasons"] == ["unknown_orders"]
        assert events[5]["record"]["outcome"]["reasons"] == ["prior_uncertainty"]
        assert trial["performance"]["net_aud"] is None


def test_unsold_inventory_blocks_another_entry_and_requires_new_exit_evidence():
    observed = observe({8: {"btc": "100.50"}, 19: {"depth": False}})
    trial, choices, _ = strategy(observed, BASE, "momentum")
    assert trial["events"][8]["record"]["outcome"]["reasons"] == ["fok_unfilled"]
    assert requests(trial) == [(BTC, "buy"), (BTC, "sell")]
    assert choices[1]["reason"] == "still_holding" and choices[1]["selected"] is None
    assert trial["accounting"]["positions"][BTC]["quantity"] == "0.060"
    assert trial["accounting"]["exit_proceeds_aud"] is None
    assert trial["performance"]["net_aud"] is None
    assert "missing_mark" in trial["performance"]["reasons"]


def test_missing_book_withholds_entry_until_recovery_but_does_not_erase_gap():
    observed = observe({2: {"depth": False}}, length=19)
    trial, choices, missing = strategy(observed, BASE, "momentum")
    assert missing and choices[0]["reason"] == "missing_inputs"
    assert choices[1]["selected"] == ETH and requests(trial) == [(ETH, "buy"), (ETH, "sell")]
    assert trial["accounting"]["counts"]["settlement_filled"] == 2
    assert "evidence_errors" in trial["performance"]["reasons"]
    # Even a completed sale cannot mature an alternative before its fixed horizon.
    other = alternative(observed, BASE, observed.day.entries[1], ETH)
    assert other["status"] == "immature" and other["net_aud"] is None


def test_estimated_gains_never_authorise_exposure_or_loss_limit_overrides():
    edits = {i: {"btc": p} for i, p in enumerate(("150", "151", "152", "152"))}
    edits.update({10 + i: {"eth": p} for i, p in enumerate(("294", "297", "300", "300"))})
    trial, choices, _ = strategy(observe(edits), BASE, "momentum")
    assert [c["reason"] for c in choices] == ["positive_edge"] * 2
    assert requests(trial) == [(BTC, "buy"), (ETH, "buy")]
    assert trial["events"][3]["record"]["decision"]["reasons"] == ["loss_limit"]
    assert set(trial["events"][13]["record"]["decision"]["reasons"]) == {
        "loss_limit", "exposure_limit",
    }
    assert Decimal(trial["accounting"]["cash_aud"]) == 50
    assert Decimal(trial["accounting"]["fees_aud"]) == 0


def test_recovery_in_price_cannot_reset_a_daily_suspension():
    trial, choices, _ = strategy(observe({5: {"btc": "86.00"}}), BASE, "momentum")
    events = trial["events"]
    assert events[5]["limits"]["suspended"] and events[13]["limits"]["suspended"]
    assert events[8]["record"]["outcome"]["status"] == "filled"
    assert choices[1]["selected"] == ETH
    assert events[13]["record"]["decision"]["reasons"] == ["daily_suspension"]
    assert requests(trial) == [(BTC, "buy"), (BTC, "sell"), (ETH, "buy")]


@pytest.mark.parametrize("reason", ["emergency", "drawdown"])
def test_terminal_stop_ends_requests_and_preserves_position(reason):
    observed = observe({}, stop=4) if reason == "emergency" else observe({5: {"btc": "200.00"}})
    trial, choices, _ = strategy(observed, BASE, "momentum")
    assert trial["status"] == "stopped" and trial["stop_reason"] == reason
    assert choices[1]["reason"] == "terminal_stop" and choices[1]["selected"] is None
    assert requests(trial) == [(BTC, "buy")]
    assert trial["performance"]["net_aud"] is None
    held = Decimal(trial["accounting"]["positions"][BTC]["quantity"])
    assert held == (0 if reason == "emergency" else Decimal("0.060"))


def test_recent_but_unmatched_depth_cannot_price_an_exit():
    observed = observe({6: {"depth": False}})
    trial, choices, missing = strategy(observed, BASE, "momentum")
    # The book at tick 5 is still young, but its ask predates the trade at tick 6.
    assert missing and trial["exit_reviews"][0]["exit_reason"] == "missing_exit_inputs"
    assert requests(trial) == [(BTC, "buy")]
    assert choices[1]["reason"] == "still_holding"
    assert trial["accounting"]["positions"][BTC]["quantity"] == "0.060"
    assert trial["performance"]["net_aud"] is None
