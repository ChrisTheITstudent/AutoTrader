"""OKX trade and book observations are descriptive only."""

import pytest

from app.market_data.aud_venues import OKX, PAIR, VenueTrade
from app.market_data.models import FeedError
from scripts.aud_liquidity import describe

NOW = 1797933659815
TRADE = VenueTrade(OKX, PAIR, "93645", NOW - 300001, NOW, "1.554", "1")
BOOK = dict(ts=str(NOW), bids=[["1.543", "100", "0", "1"]], asks=[["1.555", "5", "0", "1"]])


def test_wide_book_cannot_refresh_old_trade():
    result = describe(dict(code="0", data=[BOOK]), TRADE, NOW)
    assert result["wide"] and result["spread_bps"] == "77.7706"
    assert result["inside_current_book"] and not result["trade_fresh"]
    tight = BOOK | {"asks": [["1.544", "1", "0", "1"]]}
    result = describe(dict(code="0", data=[tight]), TRADE, NOW)
    assert not result["wide"] and not result["inside_current_book"]


@pytest.mark.parametrize(
    "change",
    [
        {"ts": str(NOW - 15001)},
        {"ts": str(NOW + 1)},
        {"ts": "0"},
        {"bids": [["1.555", "1", "0", "1"]]},
        {"asks": [["1.556", "0", "0", "1"]]},
        {"asks": [["1.556", "1"]]},
    ],
)
def test_invalid_book(change):
    with pytest.raises(FeedError):
        describe(dict(code="0", data=[BOOK | change]), TRADE, NOW)
