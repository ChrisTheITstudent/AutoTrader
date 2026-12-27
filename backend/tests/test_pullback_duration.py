"""Cheap prefix and result checks. The complete comparison runs only in the offline CLI."""

from decimal import Decimal
from itertools import product

import pytest

from app.exits.adaptive import ARMS
from app.exits.paths import END
from scripts.pullback_duration import (
    DIP_MS,
    DIRECTIONS,
    DURATIONS,
    SIZES,
    STARTS,
    matched,
    path,
    summary,
)


def test_shared_rise_exact_dip_and_symmetric_divergence_on_the_same_clock():
    for duration, cents in product(DURATIONS, SIZES):
        a, b = (path(duration, cents, direction) for direction in DIRECTIONS)
        split = (DIP_MS + duration) // 500
        assert a.probes == b.probes and a.ticks[:split] == b.ticks[:split]
        assert a.ticks[-1].at_ms - a.ticks[0].at_ms == END
        assert a.ticks[DIP_MS // 500 - 1].btc == "103.00"
        bottom = Decimal(103) - Decimal(cents) / 100
        assert all(Decimal(t.btc) == bottom for t in a.ticks[DIP_MS // 500:split])
        assert a.ticks[split].btc == "103.00"
        for x, y in zip(a.ticks[split:], b.ticks[split:], strict=True):
            assert x.at_ms == y.at_ms and Decimal(x.btc) > Decimal(y.btc)
            assert Decimal(x.btc) + Decimal(y.btc) == 2 * bottom
    with pytest.raises(ValueError):
        path(250, SIZES[0], "rebound")


def test_decisions_cannot_see_direction_but_later_fills_can():
    a, b = [dict(duration_ms=1000, dip_cents=90, direction=d, runs=[
        dict(request=DIP_MS + 500, fill=DIP_MS + 1000, mark=".1", peak=".2", gap=".06",
             reason="Trailing floor reached", fees=".04", realised=".1", net=".1"),
    ]) for d in DIRECTIONS]
    b["runs"][0].update(fill=None, net="-.1", realised=None)
    matched(a, b)
    b["runs"][0]["request"] += 500
    with pytest.raises(ValueError, match="direction"):
        matched(a, b)
    b["runs"][0]["request"] -= 500
    a["duration_ms"] = b["duration_ms"] = 1500
    with pytest.raises(ValueError, match="settled"):
        matched(a, b)


def test_open_losses_stay_in_cost_comparisons_and_rejections_cannot_be_misses():
    cases = []
    for duration, size, direction in product(DURATIONS, SIZES, DIRECTIONS):
        gain = direction == "rebound"
        cases.append(dict(duration_ms=duration, dip_cents=size, direction=direction, runs=[
            dict(rule=rule, step_ms=step, request=7500, status="Sold" if gain else "Marked open",
                 net=".10" if gain else "-.20", drawdown=".30") for rule, step in ARMS
        ]))
    report = summary(cases)
    assert len(report) == 6 * len(ARMS)
    for row in report[:len(ARMS)]:
        assert row["sold"] == row["gains"] == row["losses"] == row["fok_unfilled"] == 6
        assert row["rejected"] == 0 and Decimal(row["mean_aud"]) == Decimal("-.05")
        assert row["vs_control"]["same"] == row["vs_cadence"]["same"] == 12
    with pytest.raises(ValueError, match="incomplete"):
        summary(cases[:-1])
    cases[0]["runs"][0]["status"] = "Rejected"
    with pytest.raises(ValueError, match="unverified"):
        summary(cases)


def test_changing_alignment_preserves_earlier_inputs_and_the_end():
    for start, duration, cents in product(STARTS, DURATIONS, SIZES):
        pair = [path(duration, cents, d, start=start) for d in DIRECTIONS]
        a, b = pair
        split = (start + duration) // 500
        assert a.ticks[:split] == b.ticks[:split]
        for alt, direction in zip(pair, DIRECTIONS, strict=True):
            base = path(duration, cents, direction)
            assert base.probes == alt.probes
            assert base.ticks[:start // 500] == alt.ticks[:start // 500]
            assert alt.ticks[split].btc == base.ticks[(DIP_MS + duration) // 500].btc
            assert alt.ticks[(DIP_MS + duration) // 500:] == base.ticks[(DIP_MS + duration) // 500:]
            assert all(t.btc == base.ticks[DIP_MS // 500].btc
                       for t in alt.ticks[start // 500:split])
    for invalid in (5500.0, True, 5250, 7500):
        with pytest.raises(ValueError):
            path(500, 90, "decline", start=invalid)
