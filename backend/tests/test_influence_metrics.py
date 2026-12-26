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


def full_book():
    book = depth()
    book["data"].update(asks=[[str(101 + i), str(i + 2)] for i in range(6)], known_ask_levels=6)
    return book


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


def test_five_levels_and_trade_calculations_isolate_decimal_context():
    book, tape = (full_book(),), trades()
    for entry, price in zip(tape, ("7", "10", "2"), strict=True):
        entry["data"]["price"] = price
    original = deepcopy((book, tape))
    for event in book + tape:
        event_key(event, {"symbol": event["data"]["symbol"], "start_ms": 0, "end_ms": 200})
    with localcontext() as hostile:
        hostile.prec = 3
        hostile.rounding = ROUND_UP
        hostile.traps[Inexact] = True
        # Bid size 15, ask size 20. Ignore the sixth level on both sides.
        assert measure("ask_depth_5", book, 121) == "20"
        assert measure("depth_imbalance_5", book, 121) == "-0.142857142857"
        assert measure("trade_delay_ms", tape[-1:], 121) == "5"
        # (7 + 20 + 6) / 6 and (10 - 2) * 10,000 / 7.
        assert measure("vwap_3", tape, 121) == "5.5"
        assert measure("range_bps_3", tape, 121) == "11428.571428571429"
    assert (book, tape) == original


@pytest.mark.parametrize("short,available,total", [
    ("asks", "bid_depth_5", "15"), ("bids", "ask_depth_5", "20"),
])
def test_partial_book_only_blocks_required_sides(short, available, total):
    book = full_book()
    # The number of levels known to the source does not supply missing prices or sizes.
    book["data"][short] = book["data"][short][:4]
    assert measure(available, (book,), 121) == total
    for key in ("depth_imbalance_5", "ask_depth_5" if short == "asks" else "bid_depth_5"):
        with pytest.raises(ValueError, match="^insufficient_depth$"):
            measure(key, (book,), 121)


@pytest.mark.parametrize("tick", [1, 2])
def test_vwap_at_half_tick_rounds_to_even(tick):
    tape = trades()
    # Equal quantity on either side of the midpoint gives 1.5 or 2.5 minimum ticks.
    for i, entry in enumerate(tape):
        entry["data"]["price"] = f"0.{tick + (i == 2):018d}"
    assert measure("vwap_3", tape, 108) == "0.000000000000000002"


def test_extreme_prices_and_sizes_keep_output_precision():
    largest = "999999999999999999999999.999999999999999999"
    smallest = "0.000000000000000001"
    tape = trades()
    for row in tape:
        row["data"].update(price=largest, quantity=largest)
    assert measure("vwap_3", tape, 108) == largest
    assert measure("range_bps_3", tape, 108) == "0"
    tape[0]["data"].update(price=smallest, quantity=smallest)
    assert measure("range_bps_3", tape, 108) == str((10**42 - 2) * 10_000)
    assert measure("vwap_3", tape, 108) == largest


@pytest.mark.parametrize("key", ["vwap_3", "range_bps_3"])
def test_three_trade_calculations_require_contiguous_eligible_window(key):
    tape = trades()
    with pytest.raises(ValueError, match="^invalid_window$"):
        measure(key, tape[:2], 108)
    with pytest.raises(ValueError, match="^invalid_clock$"):
        measure(key, tape, 107)
    tape[-1]["data"]["first_id"] += 1
    with pytest.raises(ValueError, match="^trade_gap$"):
        measure(key, tape, 108)


def test_trade_delay_uses_original_trade_time_even_for_late_repairs():
    repair = trades()[1]
    repair["data"].update(event_ms=None, received_ms=110, origin="rest")
    repair["available_ms"] = 110
    with pytest.raises(ValueError, match="^invalid_clock$"):
        measure("trade_delay_ms", (repair,), 110)
    assert measure("trade_delay_ms", (repair,), 111) == "9"
    assert measure("trade_delay_ms", (repair,), 500) == "9"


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
