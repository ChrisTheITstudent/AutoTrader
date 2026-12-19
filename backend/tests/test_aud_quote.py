import asyncio
import json
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest

from app.config import Settings
from app.db import Base, make_engine
from app.market_data import aud_quote
from app.market_data.aud_quote import PAIR, SUBSCRIBE, QuoteFeed, parse_quote
from app.market_data.aud_reference import AudRate, AudReference, KrakenPublicAudSource
from app.market_data.models import FeedError

TS = 1800000000000


def message(**changes: Any) -> dict[str, Any]:
    row = {
        "symbol": PAIR,
        "bid": "1.50",
        "ask": "1.501",
        "bid_qty": 1,
        "ask_qty": 2,
        "timestamp": datetime.fromtimestamp(TS / 1000, UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        **changes,
    }
    return {"channel": "ticker", "type": "update", "data": [row]}


@pytest.mark.parametrize(
    "change",
    [
        {"symbol": "USD/AUD"},
        {"bid": "NaN"},
        {"ask_qty": 0},
        {"bid_qty": -1},
        {"bid": "1.502"},
        {"ask": "1.55"},
        {"timestamp": "bad"},
        {"bid": True},
    ],
)
def test_invalid_quote(change: dict[str, Any]) -> None:
    with pytest.raises(FeedError):
        parse_quote(message(**change), TS)


def test_opt_in_and_time_boundaries() -> None:
    assert not Settings().aud_quote_enabled
    with pytest.raises(ValueError):
        Settings(aud_quote_enabled=True, aud_reference_enabled=False)
    sample = parse_quote(message(), TS)
    assert sample.midpoint == Decimal("1.5005")
    assert sample.fresh(TS + 15000)
    assert not sample.fresh(TS + 15001)
    for receipt in [TS - 5001, TS + 15001]:
        with pytest.raises(FeedError):
            parse_quote(message(), receipt)


def test_selection_and_fail_closed() -> None:
    engine = make_engine("sqlite://")
    service = AudReference(engine, KrakenPublicAudSource(), True, True)
    service.quotes.state = "observing"
    service.quotes.quote = parse_quote(message(), TS)
    prices = [{"symbol": "BTCUSDT", "fresh": True, "price": "10", "event_ms": TS}]
    result = service.snapshot(prices, TS)
    assert result["basis"] == "quote_midpoint" and result["rate"] is None
    assert result["symbols"][0]["indicative_aud"] == "15.0050"
    assert not service.snapshot(prices, TS + 15001)["fresh"]
    service.state = "observing"
    service.rate = AudRate(1, TS, TS, "1.501")
    assert service.snapshot(prices, TS)["basis"] == "last_trade"
    service.rate = AudRate(2, TS, TS, "1.8")
    conflict = service.snapshot(prices, TS)
    assert conflict["basis"] == "disagreement" and not conflict["fresh"]
    assert conflict["symbols"][0]["indicative_aud"] is None
    service.rate = AudRate(3, TS - 300001, TS, "1.50")
    assert service.snapshot(prices, TS)["basis"] == "quote_midpoint"
    service.quotes.state = "retry"
    assert not service.snapshot(prices, TS)["fresh"]
    engine.dispose()


def test_subscription_and_regression(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'quote.db'}")
    Base.metadata.create_all(engine)
    feed = QuoteFeed(engine, True)
    frames = iter(
        [
            {"method": "subscribe", "result": {**SUBSCRIBE, "symbol": PAIR}, "success": True},
            message(),
            {"channel": "heartbeat"},
            message(),
            message(timestamp="2027-01-15T07:59:59.999Z"),
        ]
    )

    class Socket:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def send(self, raw):
            assert json.loads(raw)["params"] == {**SUBSCRIBE, "symbol": [PAIR]}

        async def recv(self):
            return json.dumps(next(frames))

    monkeypatch.setattr(aud_quote, "connect", lambda *args, **kwargs: Socket())
    monkeypatch.setattr(aud_quote, "now_ms", lambda: TS)
    with pytest.raises(FeedError, match="regressed_quote"):
        asyncio.run(feed.stream())
    assert feed.quote is None and feed.last_event == TS
    engine.dispose()
