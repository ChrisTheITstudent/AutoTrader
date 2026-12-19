import asyncio
from pathlib import Path

import pytest

from app.db import Base, make_engine, recent_events
from app.market_data.archive import capture
from app.market_data.models import MINUTE_MS, Candle, FeedError
from app.market_data.source import BinancePublicSource
from app.market_data.storage import recent_candles, save_closed
from scripts.repair_minutes import repair

START = 1700000040000
END = START + 3 * MINUTE_MS
SYMBOL = "BTCUSDT"


def candle(t: int, price: str = "1") -> Candle:
    return Candle(SYMBOL, t, t + 59999, "1", "2", "1", price, "1", "1", 2, True)


class Source(BinancePublicSource):
    requests = 0
    partial = False

    async def discover(self, symbols: tuple[str, ...]) -> None:
        assert symbols == (SYMBOL,)

    async def history_range(
        self, symbol: str, start_ms: int, end_ms: int, limit: int
    ) -> list[Candle]:
        self.requests += 1
        assert (symbol, start_ms, end_ms, limit) == (SYMBOL, START, END - MINUTE_MS, 3)
        page = [candle(t) for t in range(START, END, MINUTE_MS)]
        return page[:-1] if self.partial else page


def test_check_repair_and_repeat(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'cache.db'}")
    Base.metadata.create_all(engine)
    source = Source()
    save_closed(engine, [candle(START + MINUTE_MS, "2")])
    args = (engine, source, SYMBOL, 3, END)
    assert asyncio.run(repair(*args, apply=False))["before"]["missing_candles"] == 2
    assert source.requests == 0
    source.partial = True
    with pytest.raises(FeedError):
        asyncio.run(repair(*args, apply=True))
    assert len(recent_candles(engine, SYMBOL, 3)) == 1
    source.partial = False
    assert asyncio.run(repair(*args, apply=True))["after"]["complete_in_window"]
    assert asyncio.run(repair(*args, apply=True))["before"]["complete_in_window"]
    assert source.requests == 2
    rows = recent_candles(engine, SYMBOL, 3)
    assert [r["close"] for r in rows] == ["1", "2", "1"]
    assert all(r["ingested_ms"] > END for r in rows)
    with pytest.raises(ValueError, match="No symbol"):
        capture(engine, SYMBOL, START, END)
    assert len(recent_events(engine, 10)) == 4
    engine.dispose()


@pytest.mark.parametrize("minutes,end", [(0, END), (1001, END), (1, END + 1), (1, 4102444800000)])
def test_reject_bad_window(minutes: int, end: int) -> None:
    engine = make_engine("sqlite://")
    with pytest.raises(FeedError):
        asyncio.run(repair(engine, Source(), SYMBOL, minutes, end, apply=True))
    engine.dispose()
