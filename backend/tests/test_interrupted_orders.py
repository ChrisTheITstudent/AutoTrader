"""Order and reservation boundaries on synthetic paper interruptions."""

from contextlib import closing
from copy import deepcopy
from decimal import Decimal

import pytest
from provider_rig import Rig, T
from test_forward_accounts import account, advance, feeds, tape

from app.forward.accounts import Forward
from app.forward.inputs import capture
from app.observer.prices import INTERVAL
from app.risk.limits import next_boundary_ms
from app.watch_replay.ledger import RULES


def test_adjacent_restart_releases_buy_reservation_without_filling():
    run = Forward(T)
    first, second = tape([100, 100])
    orders = advance(run, first)
    filled = advance(deepcopy(run), second)
    gap = advance(run, second, restart=True)
    for profile in orders:
        before = account(orders, cost=profile)
        assert Decimal(before["point"]["reserved_aud"]) == before["pending"]["debit"] > 0
        assert account(filled, cost=profile)["trade"]["side"] == "buy"
        after = account(gap, cost=profile)
        assert after["pending"] is after["trade"] is None
        assert Decimal(after["point"]["reserved_aud"]) == 0
        assert after["point"]["available_aud"] == before["point"]["cash"]


@pytest.mark.parametrize("midnights", [0, 2])
def test_interrupted_sell_needs_a_new_exit_even_when_purchases_are_blocked(midnights):
    start = T
    for _ in range(midnights):
        start = next_boundary_ms(start)
    run = Forward(T)
    with closing(Rig()) as rig:
        stream = feeds(rig)

        def sample(now, ask):
            rig.tick(now, ask=ask)
            return capture(stream, now+100, RULES)

        # Momentum buys at slot 5 and requests a sale at slot 9.
        for i in range(10):
            orders = advance(run, sample(T+i*INTERVAL, 100 if i < 4 else 101))
        adjacent = sample(T+10*INTERVAL, 101)
        control = advance(deepcopy(run), adjacent)
        first = sample(start+10*INTERVAL, 101) if midnights else adjacent
        gap = advance(run, first, restart=True)
        request = advance(run, sample(start+11*INTERVAL, 101))
        sale = advance(run, sample(start+12*INTERVAL, 101))
        for i in range(13, 16):
            entry = advance(run, sample(start+i*INTERVAL, 103 if i == 15 else 101))

    rows = orders, control, gap, request, sale, entry
    for profile in orders:
        before, normal, cut, renewed, sold, buy = (
            account(row, "momentum", profile) for row in rows
        )
        old = before["pending"]["order"]
        assert old["side"] == "sell" and normal["trade"]["order_id"] == old["order_id"]
        assert cut["trade"] is cut["pending"] is None
        assert "interrupted_window" in cut["transition"]["outcome"]["reasons"]
        for key in ("asset", "qty", "cash", "fees", "realised"):
            assert cut["point"][key] == before["point"][key]
        new = renewed["pending"]["order"]
        assert new["decision_ms"] > cut["point"]["at_ms"]
        assert sold["trade"]["side"] == "sell"
        assert sold["trade"]["order_id"] == new["order_id"] != old["order_id"]
        if midnights:
            for row in (cut, renewed, sold, buy):
                assert row["point"]["stop"] == "missing midnight evidence"
            assert buy["point"]["reason"] == "purchase_blocked" and buy["pending"] is None
        else:
            assert buy["pending"]["order"]["side"] == "buy"
