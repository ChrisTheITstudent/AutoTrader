import asyncio
from collections.abc import AsyncGenerator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from app.config import Settings
from app.db import Base, make_engine
from app.market_data.feed import MarketFeed
from app.market_data.models import MINUTE_MS, Candle, FeedError, rest_candle, stream_candle
from app.market_data.source import now_ms
from app.market_data.storage import latest_open, recent_candles, save_closed

BASE = 1_800_000_000_000
SYMBOL = "BTCUSDT"


def candle(open_ms: int = BASE, closed: bool = True) -> Candle:
    return Candle(
        SYMBOL, open_ms, open_ms + 59_999, "123.00000001", "125", "122",
        "124.123456789012345678", "10.1", "1240.2", 10, closed,
    )


def payload(open_ms: int = BASE, closed: bool = True) -> dict[str, Any]:
    c = candle(open_ms, closed)
    return {"stream": "btcusdt@kline_1m", "data": {
        "e": "kline", "E": c.close_ms + 1, "s": SYMBOL, "k": {
            "s": SYMBOL, "t": c.open_ms, "T": c.close_ms, "i": "1m", "o": c.open,
            "h": c.high, "l": c.low, "c": c.close, "v": c.volume,
            "q": c.quote_volume, "n": c.trades, "x": closed,
        }
    }}


def test_rest_normalisation() -> None:
    c = candle()
    row = [c.open_ms, c.open, c.high, c.low, c.close, c.volume,
           c.close_ms, c.quote_volume, c.trades]
    assert rest_candle(SYMBOL, row, c.close_ms + 1) == c
    assert not rest_candle(SYMBOL, row, c.open_ms + 1).closed


def test_stream_normalisation() -> None:
    c, event = stream_candle(payload(), (SYMBOL,))
    assert c == candle()
    assert event == c.close_ms + 1


@pytest.mark.parametrize("field,value", [
    ("c", "NaN"), ("h", "1"), ("x", "true"), ("t", BASE + 1),
    ("i", "5m"), ("v", "-1"), ("s", "ETHUSDT"),
])
def test_reject_invalid_stream(field: str, value: Any) -> None:
    message = payload()
    message["data"]["k"][field] = value
    with pytest.raises(FeedError):
        stream_candle(message, (SYMBOL,))


def test_exact_decimal_storage_dedup_and_order(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'market.db'}")
    Base.metadata.create_all(engine)
    first = candle()
    second = candle(BASE + MINUTE_MS)
    save_closed(engine, [second, first, first])
    result = recent_candles(engine, SYMBOL, 10)
    assert len(result) == 2
    assert result[0]["close"] == first.close
    assert latest_open(engine, SYMBOL) == second.open_ms
    with pytest.raises(FeedError, match="unfinished_candle"):
        save_closed(engine, [replace(second, closed=False)])
    engine.dispose()


class FakeSource:
    async def discover(self, symbols: tuple[str, ...]) -> None:
        assert symbols == (SYMBOL,)

    async def history(self, symbol: str, limit: int) -> list[Candle]:
        return [candle(BASE), candle(BASE + MINUTE_MS)]

    async def history_range(
        self, symbol: str, start_ms: int, end_ms: int, limit: int,
    ) -> list[Candle]:
        return [candle(start_ms + i * MINUTE_MS) for i in range(limit)]

    async def stream(self, symbols: tuple[str, ...]) -> AsyncGenerator[tuple[Candle, int], None]:
        yield candle(BASE + 2 * MINUTE_MS), now_ms()


def test_feed_freshness_disconnect_and_gap(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'feed.db'}")
    Base.metadata.create_all(engine)
    feed = MarketFeed(engine, FakeSource(), (SYMBOL,), True, 241, 15)

    async def scenario() -> None:
        with pytest.raises(FeedError, match="stream_ended"):
            await feed.cycle()
        assert feed.snapshot()["connected"] is True
        assert len(recent_candles(engine, SYMBOL, 10)) == 3
        assert not feed.snapshot(now_ms() + 16_000)["connected"]
        with pytest.raises(FeedError, match="stale_or_future_event"):
            await feed.accept(candle(BASE + 3 * MINUTE_MS), now_ms() - 20_000)
        with pytest.raises(FeedError, match="stream_history_gap"):
            await feed.accept(candle(BASE + 5 * MINUTE_MS), now_ms())
        feed.state = "reconnecting"
        assert not feed.snapshot()["connected"]

    asyncio.run(scenario())
    engine.dispose()


def test_symbol_configuration_rejects_bad_input() -> None:
    with pytest.raises(ValueError):
        Settings(market_data_symbols=("BTCUSDT?order",))
    with pytest.raises(ValueError):
        Settings(market_data_symbols=(SYMBOL, SYMBOL))


def test_backfill_repairs_bounded_historical_gap(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'repair.db'}")
    Base.metadata.create_all(engine)
    save_closed(engine, [candle(BASE - 4 * MINUTE_MS)])
    feed = MarketFeed(engine, FakeSource(), (SYMBOL,), True, 241, 15)
    asyncio.run(feed._backfill(SYMBOL))
    assert feed.repaired_candles == 3
    assert feed.history_gap_detected is False
    assert len(recent_candles(engine, SYMBOL, 10)) == 6
    engine.dispose()


def test_backfill_flags_gap_beyond_repair_budget(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'gap.db'}")
    Base.metadata.create_all(engine)
    save_closed(engine, [candle(BASE - 2002 * MINUTE_MS)])
    feed = MarketFeed(engine, FakeSource(), (SYMBOL,), True, 241, 15)
    asyncio.run(feed._backfill(SYMBOL))
    assert feed.repaired_candles == 0
    assert feed.history_gap_detected
    assert len(recent_candles(engine, SYMBOL, 10)) == 3
    engine.dispose()


@pytest.mark.parametrize("fault", ["none", "wrong_pair", "open", "displaced", "empty", "limit"])
def test_repair_one_stream_minute(tmp_path: Path, fault: str) -> None:
    class Source(FakeSource):
        async def history_range(
            self, symbol: str, start_ms: int, end_ms: int, limit: int,
        ) -> list[Candle]:
            assert not feed.snapshot()["connected"]
            assert (symbol, start_ms, end_ms, limit) == (SYMBOL, missing, missing, 1)
            if fault == "limit":
                raise FeedError("provider_rate_or_access_limit", 300)
            if fault == "empty":
                return []
            if fault == "wrong_pair":
                return [replace(candle(missing), symbol="ETHUSDT")]
            if fault == "displaced":
                return [candle(missing - MINUTE_MS)]
            return [candle(missing, fault != "open")]

    engine = make_engine(f"sqlite:///{tmp_path / 'bridge.db'}")
    Base.metadata.create_all(engine)
    feed = MarketFeed(engine, Source(), (SYMBOL,), True, 241, 15)
    feed.state = "streaming"
    missing = (now_ms() // MINUTE_MS - 2) * MINUTE_MS
    asyncio.run(feed.accept(candle(missing - MINUTE_MS), now_ms()))
    event = candle(missing + MINUTE_MS)
    if fault == "none":
        asyncio.run(feed.accept(event, now_ms()))
        rows = recent_candles(engine, SYMBOL, 3)
        assert [row["ingest_method"] for row in rows] == ["websocket", "rest", "websocket"]
        assert feed.snapshot()["connected"] and feed.repaired_candles == 1
        assert feed.last_closed[SYMBOL] == event.open_ms
    else:
        with pytest.raises(FeedError) as exc:
            asyncio.run(feed.accept(event, now_ms()))
        if fault == "limit":
            assert exc.value.retry_after == 300
        assert not feed.snapshot()["connected"]
        assert latest_open(engine, SYMBOL) == feed.last_closed[SYMBOL] == missing - MINUTE_MS
    engine.dispose()
