import asyncio
from collections.abc import AsyncGenerator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from app.config import Settings
from app.db import Base, make_engine, recent_events, record_event
from app.market_data.micro_feed import MicroFeed
from app.market_data.micro_models import AggregateTrade, BookQuote, parse_micro, parse_trade
from app.market_data.micro_storage import last_trade_id, prune_micro, recent_micro, save_micro
from app.market_data.models import FeedError
from app.market_data.source import now_ms

SYMBOL = "BTCUSDT"


def trade(id_: int, timestamp: int | None = None, origin: str = "websocket") -> AggregateTrade:
    ts = now_ms() if timestamp is None else timestamp
    return AggregateTrade(
        SYMBOL, id_, ts, "123.00000001", "0.01000000", False, id_, id_, ts,
        ts if origin == "websocket" else None, origin,
    )


def quote(id_: int, timestamp: int | None = None) -> BookQuote:
    return BookQuote(
        SYMBOL, id_, "123.00000000", "1.00000", "123.00000001", "2.00000",
        now_ms() if timestamp is None else timestamp,
    )


def test_parse_websocket_and_rest() -> None:
    ts = now_ms()
    raw = {"s": SYMBOL, "e": "aggTrade", "a": 5, "T": ts, "E": ts,
           "p": "123.00000001", "q": "0.01000000", "m": False, "f": 5, "l": 5}
    assert parse_micro({"stream": "btcusdt@aggTrade", "data": raw}, (SYMBOL,), ts) == trade(5, ts)
    assert parse_trade(SYMBOL, raw, ts, websocket=False) == trade(5, ts, "rest")
    q = {"s": SYMBOL, "u": 5, "b": "123.00000000", "a": "123.00000001",
         "B": "1.00000", "A": "2.00000"}
    assert parse_micro({"stream": "btcusdt@bookTicker", "data": q}, (SYMBOL,), ts) == quote(5, ts)


@pytest.mark.parametrize("field,value", [
    ("m", 1), ("a", -1), ("p", "NaN"), ("q", "0"), ("f", 9), ("a", 2**63),
])
def test_reject_invalid_aggregate_trade(field: str, value: Any) -> None:
    ts = now_ms()
    row = {"a": 5, "p": "123", "q": "1", "m": False, "f": 5, "l": 5, "T": ts, "E": ts}
    row[field] = value
    with pytest.raises(FeedError):
        parse_trade(SYMBOL, row, ts, websocket=True)


def test_reject_crossed_book() -> None:
    row = {"s": SYMBOL, "u": 1, "b": "200", "a": "100", "B": "1", "A": "1"}
    with pytest.raises(FeedError, match="crossed_book"):
        parse_micro({"stream": "btcusdt@bookTicker", "data": row}, (SYMBOL,), now_ms())


def test_storage_dedup_retention_and_exact_prices(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'micro.db'}")
    Base.metadata.create_all(engine)
    ts = now_ms()
    record_event(engine, "keep", {})
    save_micro(engine, [trade(1, ts - 10_000), trade(2, ts), trade(3, ts), trade(3, ts)],
               [quote(1, ts - 10_000), quote(2, ts), quote(3, ts), quote(3, ts)])
    assert last_trade_id(engine, SYMBOL) == 3
    assert len(recent_micro(engine, SYMBOL, 10, "trades")) == 3
    assert recent_micro(engine, SYMBOL, 1, "trades")[0]["price"] == "123.00000001"
    prune_micro(engine, ts - 5000, 1)
    assert [r["trade_id"] for r in recent_micro(engine, SYMBOL, 10, "trades")] == [3]
    assert [r["update_id"] for r in recent_micro(engine, SYMBOL, 10, "quotes")] == [3]
    assert recent_events(engine, 1)[0]["event_type"] == "keep"
    engine.dispose()


class FakeSource:
    async def micro_stream(
        self, symbols: tuple[str, ...]
    ) -> AsyncGenerator[AggregateTrade | BookQuote, None]:
        yield trade(1)
        yield quote(1)

    async def aggregate_history(
        self, symbol: str, start_id: int, limit: int,
    ) -> list[AggregateTrade]:
        return [trade(id_, origin="rest") for id_ in range(start_id, start_id + limit)]


def test_gap_repair_and_unrecoverable_gap(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'micro.db'}")
    Base.metadata.create_all(engine)
    feed = MicroFeed(engine, FakeSource(), (SYMBOL,), True, 15, 24, 100_000)

    async def scenario() -> None:
        feed.state = "streaming"
        await feed.accept(trade(10))
        await feed.accept(trade(13))
        await feed.accept(trade(13))
        await feed.accept(quote(3))
        await feed.accept(quote(2))  # older update must not replace current quote
        await feed.flush()
        assert feed.repaired == 2
        assert [r["trade_id"] for r in recent_micro(engine, SYMBOL, 10, "trades")] == [13,12,11,10]
        assert feed.snapshot()["symbols"][0]["trade_fresh"] is True
        assert feed.snapshot()["symbols"][0]["quote"]["update_id"] == 3
        assert not feed.snapshot(now_ms() + 20_000)["symbols"][0]["trade_fresh"]
        await feed.accept(trade(1015))
        await feed.flush()
        assert feed.gaps == 1
        assert recent_events(engine, 1)[0]["event_type"] == "micro.trade_gap"
        with pytest.raises(FeedError, match="stale_trade_event"):
            await feed.accept(replace(trade(1016), event_ms=now_ms() - 20_000))

    asyncio.run(scenario())
    engine.dispose()


def test_reconnect_checkpoint_and_final_flush(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'micro.db'}")
    Base.metadata.create_all(engine)
    save_micro(engine, [trade(1)], [])
    feed = MicroFeed(engine, FakeSource(), (SYMBOL,), True, 15, 24, 100_000)

    async def scenario() -> None:
        with pytest.raises(StopAsyncIteration):
            await feed.cycle()
        assert feed.checkpoints[SYMBOL] == 1
        assert len(recent_micro(engine, SYMBOL, 20, "trades")) == 1
        assert len(recent_micro(engine, SYMBOL, 20, "quotes")) == 1

    asyncio.run(scenario())
    engine.dispose()


def test_micro_requires_primary_feed() -> None:
    with pytest.raises(ValueError, match="requires market data"):
        Settings(micro_data_enabled=True, market_data_enabled=False)
