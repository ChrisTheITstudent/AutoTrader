"""Backup trade identity, receipt freshness and restart safety."""

import asyncio
from collections.abc import AsyncGenerator, Iterator
from dataclasses import asdict, replace
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock

import pytest
from sqlalchemy.engine import Engine

from app.db import Base, make_engine
from app.market_data import kraken_reference, okx_reference, reference_feed
from app.market_data.models import FeedError
from app.market_data.reference_feed import SecondaryWorker, StreamingWorker
from app.market_data.reference_models import (
    PAIRS,
    PRIMARY,
    SECONDARY,
    TERTIARY,
    PriceObservation,
    ReferencePolicy,
)
from app.market_data.reference_storage import reference_history, save_reference

TS = 1_800_000_000_000
PRICE = "123456789012345678901234.123456789012345678"
CHANGED = PRICE[:-1] + "9"


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    database = make_engine(f"sqlite:///{tmp_path / 'refs.db'}")
    Base.metadata.create_all(database)
    try:
        yield database
    finally:
        database.dispose()


@pytest.fixture(params=["BTCUSDT", "ETHUSDT"])
def symbol(request: pytest.FixtureRequest) -> str:
    return str(request.param)


def okx_trade(symbol: str) -> PriceObservation:
    base = PAIRS[symbol][0]
    return PriceObservation(TERTIARY, symbol, f"{base}-USDT", base, "USDT", "aggregate_trade",
                            7, TS, TS, "100")


def kraken_trade(symbol: str) -> PriceObservation:
    base, native, _, _ = PAIRS[symbol]
    return PriceObservation(SECONDARY, symbol, native, base, "USDT", "trade", 7, TS, TS, "100")


def test_okx_validates_entire_batch_before_yielding(symbol: str) -> None:
    trade = okx_trade(symbol)
    native = trade.venue_symbol
    row = {"instId": native, "tradeId": "7", "ts": str(TS), "px": "100"}
    alias = {**row, "tradeId": "007", "px": "100.0"}
    newer = {**row, "tradeId": "8"}
    arg = {"channel": "trades", "instId": native}
    payload = {"arg": arg, "data": [row, newer, alias]}
    assert okx_reference.parse_trades(symbol, payload, TS) == [trade, replace(trade, trade_id=8)]
    for conflict in ({"px": "100.01"}, {"ts": str(TS + 1)}):
        payload["data"] = [row, newer, {**alias, **conflict}]
        with pytest.raises(FeedError, match="conflicting_reference_trade"):
            okx_reference.parse_trades(symbol, payload, TS)


def test_kraken_validates_non_selected_rows_with_native_precision(symbol: str) -> None:
    trade = kraken_trade(symbol)
    native = trade.venue_symbol
    row = ["100", "1", Decimal("1800000000.0001"), "b", "m", "", 7]
    newer = ["100", "1", 1800000000, "b", "m", "", 8]
    alias = ["100.00", "1", Decimal("1800000000.00010"), "b", "m", "", 7]
    rows = [row, newer, alias]
    payload = {"error": [], "result": {native: rows, "last": "ignored"}}
    assert kraken_reference.parse_trades(symbol, payload, TS) == replace(trade, trade_id=8)
    for index, value in ((0, "100.01"), (2, Decimal("1800000000.0002"))):
        rows[-1] = alias.copy()
        rows[-1][index] = value
        with pytest.raises(FeedError, match="conflicting_reference_trade"):
            kraken_reference.parse_trades(symbol, payload, TS)


def test_storage_checks_full_precision_and_keeps_first_receipt(engine: Engine, symbol: str) -> None:
    for item in (kraken_trade(symbol), okx_trade(symbol)):
        first = replace(item, trade_id=0, price=PRICE)
        assert save_reference(engine, first) == 0
        assert save_reference(engine, replace(first, received_ms=TS + 1)) == 0
        for conflict in (replace(first, price=CHANGED), replace(first, trade_ms=TS + 1)):
            with pytest.raises(FeedError, match="conflicting_reference_trade"):
                save_reference(engine, conflict)
        assert reference_history(engine, symbol, 5, item.source) == [asdict(first)]


def test_stream_replay_cannot_requalify_or_restore_a_connection(
    engine: Engine, symbol: str,
) -> None:
    async def exercise() -> None:
        worker = StreamingWorker(engine, okx_reference.OkxPublicPriceSource(), symbol)
        trade = okx_trade(symbol)
        policy = ReferencePolicy(symbol, 15_000, 100)
        primary = replace(trade, source=PRIMARY, venue_symbol=symbol)
        assert await worker.accept(trade, True)
        policy.evaluate(TS, primary, None, worker.observation)
        assert policy.eligible(TS, worker.observation)
        replay = replace(trade, received_ms=TS + 18_000, price="100.000")
        assert not await worker.accept(replay, True)
        assert worker.observation == trade
        assert policy.qualification(TS + 18_000, worker.observation) == "receipt_stale"
        assert worker.available(TS + 18_000, 15_000) is None
        assert policy.evaluate(TS + 18_000, None, None, worker.observation).selected is None
        for conflict in (replace(replay, price="100.01"), replace(replay, trade_ms=TS + 1)):
            with pytest.raises(FeedError, match="tertiary_trade_regressed"):
                await worker.accept(conflict, False)
        worker.state = "verifying"
        assert not await worker.accept(replay, True)
        assert worker.state == "verifying" and worker.observation == trade

    asyncio.run(exercise())


def test_stream_restart_checks_latest_per_pair_and_venue(engine: Engine, symbol: str) -> None:
    async def exercise() -> None:
        trade = okx_trade(symbol)
        save_reference(engine, trade)
        save_reference(engine, replace(kraken_trade(symbol), trade_id=10))
        other = next(pair for pair in PAIRS if pair != symbol)
        save_reference(engine, replace(okx_trade(other), trade_id=10))
        engine.dispose()
        worker = StreamingWorker(engine, okx_reference.OkxPublicPriceSource(), symbol)
        for conflict in (replace(trade, price="101"), replace(trade, trade_ms=TS + 1)):
            with pytest.raises(FeedError, match="conflicting_reference_trade"):
                await worker.accept(conflict, True)
        for older in (replace(trade, trade_id=6), replace(trade, trade_id=8, trade_ms=TS - 1)):
            with pytest.raises(FeedError, match="reference_trade_regressed"):
                await worker.accept(older, True)
        assert worker.observation is None
        assert reference_history(engine, symbol, 10, TERTIARY) == [asdict(trade)]
        assert not await worker.accept(replace(trade, received_ms=TS + 1, price="100.0"), True)
        assert worker.observation == trade
        assert worker.available(TS + 1, 15_000) is None
        newer = replace(trade, trade_id=8, received_ms=TS + 2)
        assert await worker.accept(newer, True)
        assert worker.available(TS + 2, 15_000) == newer

    asyncio.run(exercise())


def test_replay_does_not_consume_next_sample_slot(
    engine: Engine, monkeypatch: pytest.MonkeyPatch,
) -> None:
    trade = okx_trade("ETHUSDT")
    clock = Mock()
    clock.monotonic.side_effect = [0.0, 0.5, 1.0, 1.1]
    monkeypatch.setattr(reference_feed, "time", clock)

    class Stream:
        async def discover(self, symbol: str) -> None:
            pass

        async def stream(self, symbol: str) -> AsyncGenerator[PriceObservation, None]:
            yield trade
            yield replace(trade, trade_id=8, received_ms=TS + 500)
            yield replace(trade, trade_id=8, received_ms=TS + 1000)
            yield replace(trade, trade_id=9, received_ms=TS + 1100)
            raise asyncio.CancelledError

    worker = StreamingWorker(engine, Stream(), trade.symbol)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(asyncio.wait_for(worker.run(), timeout=3))
    rows = reference_history(engine, trade.symbol, 10, TERTIARY)
    assert [row["trade_id"] for row in rows] == [9, 7]
    assert not worker.failures


def test_rest_confirmation_renews_receipt_only_in_memory(
    engine: Engine, symbol: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    trade = kraken_trade(symbol)
    save_reference(engine, trade)
    latest = replace(trade, received_ms=TS + 18_000)
    replies = iter([replace(trade, price="100.0", received_ms=TS + 5000), latest])

    class Rest:
        async def discover(self, symbol: str) -> None:
            pass

        async def fetch(self, symbol: str) -> PriceObservation:
            reply = next(replies, None)
            if reply is None:
                raise asyncio.CancelledError
            return reply

    monkeypatch.setattr(reference_feed, "POLL_SECONDS", .001)
    worker = SecondaryWorker(engine, Rest(), symbol)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(asyncio.wait_for(worker.run(), timeout=3))
    assert not worker.failures and worker.observation == latest
    assert reference_history(engine, symbol, 10, SECONDARY) == [asdict(trade)]


def test_rest_restart_rejects_a_regression(engine: Engine, symbol: str) -> None:
    trade = kraken_trade(symbol)
    save_reference(engine, trade)

    class Rest:
        async def discover(self, symbol: str) -> None:
            pass

        async def fetch(self, symbol: str) -> PriceObservation:
            return replace(trade, trade_id=6, received_ms=TS + 1)

    async def exercise() -> None:
        worker = SecondaryWorker(engine, Rest(), symbol)
        task = asyncio.create_task(worker.run())
        try:
            async with asyncio.timeout(3):
                while not worker.failures:
                    await asyncio.sleep(.01)
            assert worker.error == "reference_trade_regressed"
            assert worker.observation is None
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    asyncio.run(exercise())
    assert reference_history(engine, symbol, 10, SECONDARY) == [asdict(trade)]
