"""Kraken depth reconstruction, timestamps and failure containment without a socket."""

import json
from decimal import Decimal
from zlib import crc32

import pytest

from app.market_data.models import FeedError
from scripts.kraken_book_shadow import Book

TS = 1_800_000_000_000


def level(price, qty):
    return {"price": Decimal(price), "qty": Decimal(qty)}


def frame(digits, *, bids=None, asks=None, second=0, snapshot=False):
    row = {
        "symbol": "USDT/AUD",
        "timestamp": f"2027-01-15T08:00:{second:02}.000000Z",
        "checksum": crc32(digits.encode("ascii")),
    }
    if asks is not None:
        row["asks"] = asks
    if bids is not None:
        row["bids"] = bids
    return {"channel": "book", "type": "snapshot" if snapshot else "update", "data": [row]}


def opening():
    return frame(
        "150110000015010000000",
        asks=[level("1.501", "0.00100000")],
        bids=[level("1.50", "0.10000000")],
        snapshot=True,
    )


def test_ordered_edits_deletions_and_exact_wire_scale():
    book = Book()
    first = book.apply(opening(), TS)
    assert first.bid == "1.50" and first.ask_qty == "0.00100000"
    change = json.loads(
        '[{"price":1.50,"qty":0},{"price":1.500,"qty":2},{"price":1.500,"qty":1.00}]',
        parse_float=Decimal,
    )
    latest = book.apply(frame("15011000001500100", bids=change, second=1), TS + 1100)
    assert latest.bid == "1.500" and latest.bid_qty == "1.00"
    assert latest.event_ms == TS + 1000 and latest.received_ms == TS + 1100


def test_deep_change_and_repeated_best_do_not_refresh_top():
    book = Book()
    start = book.apply(opening(), TS)
    deeper = frame("15011000001502215010000000", asks=[level("1.502", 2)], second=14)
    assert book.apply(deeper, TS + 15000) is start
    assert not book.apply(deeper, TS + 15001)
    latest = frame("1501100000150221503", bids=[level("1.50", 3)], second=16)
    assert book.apply(latest, TS + 16000).bid_qty == "3"


def test_truncate_sides_after_whole_frame():
    book = Book()
    initial = [level(x, 1) for x in range(1000, 990, -1)]
    bids = "".join(f"{x}1" for x in range(1000, 990, -1))
    asks = "".join(f"{x}1" for x in range(1002, 1012))
    msg = frame(
        asks + bids, bids=initial, asks=[level(x, 1) for x in range(1011, 1001, -1)], snapshot=True
    )
    assert book.apply(msg, TS).bid == "1000"
    updated = asks + "10012" + bids[:-4]
    assert book.apply(frame(updated, bids=[level(1001, 2)], second=1), TS + 1000).bid == "1001"
    remove = frame(asks + bids[:-4], bids=[level(1001, 0)], second=2)
    assert book.apply(remove, TS + 2000).bid == "1000"


@pytest.mark.parametrize("missing_time", [True, False])
def test_untimed_or_expired_snapshot_seeds_levels_only(missing_time):
    book = Book()
    msg = opening()
    if missing_time:
        del msg["data"][0]["timestamp"]
    assert book.apply(msg, TS + (0 if missing_time else 15001)) is None
    update = frame("15011000001502", bids=[level("1.50", 2)], second=16)
    assert book.apply(update, TS + 16000).event_ms == TS + 16000


def test_wide_clears_quote_then_recovers_but_crossed_invalidates():
    book = Book()
    assert book.apply(opening(), TS)
    wide = frame("151115010000000", asks=[level("1.501", 0), level("1.51", 1)], second=1)
    assert book.apply(wide, TS + 1000) is None and book.wide
    narrow = frame("15011151115010000000", asks=[level("1.501", 1)], second=2)
    assert book.apply(narrow, TS + 2000) and not book.wide
    cross = frame("149115011151115010000000", asks=[level("1.49", 1)], second=3)
    with pytest.raises(FeedError, match="book_crossed"):
        book.apply(cross, TS + 3000)
    assert book.quote is None


@pytest.mark.parametrize(
    "change",
    [
        {"symbol": "AUD/USDT"},
        {"timestamp": "2027-01-15T07:59:59Z"},
        {"timestamp": "2027-01-15T08:00:05.001Z"},
        {"timestamp": None},
        {"checksum": 1},
        {"checksum": True},
        {"bids": [level("1.50", 0)]},
        {"bids": [level("1.50", -1)]},
        {"bids": [level("1.50", "NaN")]},
        {"bids": [level("1e9999999", 1)]},
        {"bids": [{"price": 1.50, "qty": 2}]},
        {"bids": [{"price": Decimal("1.50"), "qty": True}]},
        {"bids": [{"price": "1.50", "qty": 2}]},
        {"bids": []},
    ],
)
def test_bad_update_requires_new_snapshot(change):
    book = Book()
    update = frame("15011000001502", bids=[level("1.50", 2)])
    bad = {**update, "data": [{**update["data"][0], **change}]}
    assert book.apply(opening(), TS)
    with pytest.raises(FeedError):
        book.apply(bad, TS)
    assert book.quote is None
    with pytest.raises(FeedError, match="unexpected_book"):
        book.apply(update, TS)
    assert book.apply(opening(), TS)


def test_repeated_snapshot_and_clock_regression():
    book = Book()
    assert book.apply(opening(), TS)
    with pytest.raises(FeedError, match="unexpected_book"):
        book.apply(opening(), TS)
    assert book.apply(opening(), TS)
    with pytest.raises(FeedError, match="book_time"):
        book.apply(frame("15011000001502", bids=[level("1.50", 2)]), TS - 1)
    assert book.quote is None
