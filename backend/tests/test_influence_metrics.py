"""Hand-computed observations from invented M2 rows, with no feeds or database."""

from copy import deepcopy
from decimal import ROUND_UP, Inexact, localcontext

import pytest

from app.influences.metrics import measure
from app.market_data.archive import event_key


def depth():
    return {
        "kind": "depth", "available_ms": 120,
        "data": {
            "symbol": "BTCUSDT", "source": "binance_spot", "update_id": 1,
            "event_ms": 100, "received_ms": 103, "sampled_ms": 120,
            "bids": [[str(99 - i), str(i + 1)] for i in range(6)],
            "asks": [["101", "2"]],
            "known_bid_levels": 6, "known_ask_levels": 1,
            "snapshot_limit_per_side": 1000, "display_levels_per_side": 20,
        },
    }


def trades():
    return tuple(
        {
            "kind": "trade", "available_ms": 105 + i,
            "data": {
                "symbol": "ETHUSDT", "source": "binance_spot",
                "trade_id": i + 200, "first_id": 2 * i, "last_id": 2 * i + 1,
                "trade_ms": 100 + i, "event_ms": 101 + i, "received_ms": 105 + i,
                "origin": "websocket", "price": price, "quantity": size, "buyer_maker": maker,
            },
        }
        for i, (price, size, maker) in enumerate(
            [("5", "1", False), ("6", "2", True), ("5.0000", "3", False)]
        )
    )


def test_exact_units_signs_precision_and_input_immutability():
    book, tape = (depth(),), trades()
    original = deepcopy((book, tape))
    for event in book + tape:
        event_key(event, {"symbol": event["data"]["symbol"], "start_ms": 0, "end_ms": 200})

    with localcontext() as hostile:
        hostile.prec = 3
        hostile.rounding = ROUND_UP
        hostile.traps[Inexact] = True
        assert measure("mid_price", book, 121) == "100"
        assert measure("spread_bps", book, 121) == "200"
        assert measure("book_imbalance", book, 121) == "-0.333333333333"
        assert measure("bid_depth_5", book, 121) == "15"  # Sixth level excluded.
        assert measure("book_delay_ms", book, 121) == "20"
        assert measure("last_price", tape[-1:], 121) == "5"
        assert measure("return_bps", tape[-2:], 121) == "-1666.666666666667"
        assert measure("volume_3", tape, 121) == "6"
        assert measure("flow_3", tape, 121) == "0.333333333333"
    assert (book, tape) == original


def test_preserve_tiny_prices_and_sizes_and_canonical_zero():
    book = depth()
    book["data"]["bids"] = [["0.000000000000000001", "1"]]
    book["data"]["asks"] = [["0.000000000000000002", "1.000000000000000001"]]
    assert measure("mid_price", (book,), 121) == "0.0000000000000000015"
    assert measure("book_imbalance", (book,), 121) == "0"
    with pytest.raises(ValueError, match="^insufficient_depth$"):
        measure("bid_depth_5", (book,), 121)
    tape = trades()
    for row in tape:
        row["data"]["quantity"] = "0.000000000000000001"
    assert measure("volume_3", tape, 121) == "0.000000000000000003"


@pytest.mark.parametrize("at_ms", [119, 120])
def test_reject_future_or_same_millisecond_sample(at_ms):
    with pytest.raises(ValueError, match="^invalid_clock$"):
        measure("mid_price", (depth(),), at_ms)


@pytest.mark.parametrize("field,value", [
    ("event_ms", 104), ("received_ms", 121), ("sampled_ms", 119),
])
def test_reject_inconsistent_depth_clocks(field, value):
    event = depth()
    event["data"][field] = value
    with pytest.raises(ValueError, match="^invalid_clock$"):
        measure("book_delay_ms", (event,), 122)


@pytest.mark.parametrize("field,value,reason", [
    ("trade_id", 200, "trade_gap"), ("trade_id", 207, "trade_gap"),
    ("first_id", 1, "trade_gap"), ("first_id", 3, "trade_gap"),
    ("symbol", "BTCUSDT", "invalid_window"), ("source", "other", "invalid_window"),
    ("trade_ms", 99, "invalid_clock"), ("event_ms", 107, "invalid_clock"),
    ("received_ms", 104, "invalid_clock"),
])
def test_reject_bad_trade_windows(field, value, reason):
    tape = trades()
    tape[1]["data"][field] = value
    with pytest.raises(ValueError, match=f"^{reason}$"):
        measure("flow_3", tape, 108)


def test_ordered_ids_can_break_same_time_ties_and_rest_has_no_event_time():
    tape = trades()
    for row in tape:
        row["available_ms"] = 110
        row["data"].update(trade_ms=100, event_ms=None, received_ms=110, origin="rest")
    assert measure("flow_3", tape, 111) == "0.333333333333"
    with pytest.raises(ValueError, match="^trade_gap$"):
        measure("volume_3", tape[::-1], 111)


def test_delayed_rest_trade_completes_window_only_after_receipt():
    tape = trades()
    tape[1]["available_ms"] = 110
    tape[1]["data"].update(received_ms=110, event_ms=None, origin="rest")
    for at_ms in (109, 110):
        with pytest.raises(ValueError, match="^invalid_clock$"):
            measure("return_bps", tape[-2:], at_ms)
    assert measure("return_bps", tape[-2:], 111) == "-1666.666666666667"
    assert measure("volume_3", tape, 111) == "6"


def test_closed_formula_set_and_exact_input_count():
    with pytest.raises(ValueError, match="^unknown_metric$"):
        measure("unknown", (depth(),), 121)
    with pytest.raises(ValueError, match="^invalid_window$"):
        measure("return_bps", trades(), 121)
    with pytest.raises(ValueError, match="^invalid_window$"):
        measure("mid_price", trades()[:1], 121)
