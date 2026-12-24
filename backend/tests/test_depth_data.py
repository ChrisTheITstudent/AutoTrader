import asyncio
from collections.abc import AsyncGenerator
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from app.config import Settings
from app.db import Base, make_engine, recent_events
from app.market_data.coverage import candle_coverage
from app.market_data.depth_feed import DepthWorker
from app.market_data.depth_models import (
    TOP_LEVELS,
    DepthDelta,
    DepthSnapshot,
    LocalBook,
    parse_delta,
    parse_snapshot,
)
from app.market_data.depth_storage import prune_depth, recent_depth, save_depth
from app.market_data.models import MINUTE_MS, Candle, FeedError
from app.market_data.source import now_ms
from app.market_data.storage import save_closed

SYMBOL = "BTCUSDT"


def raw_snapshot() -> dict[str, Any]:
    return {
        "lastUpdateId": 100,
        "bids": [[str(price), "1.00000001"] for price in range(100, 60, -1)],
        "asks": [[str(price), "2.00000001"] for price in range(101, 141)],
    }


def snapshot() -> DepthSnapshot:
    return parse_snapshot(SYMBOL, raw_snapshot())


def delta(
    first: int, last: int, bids: tuple[tuple[str, str], ...] = (),
    asks: tuple[tuple[str, str], ...] = (),
) -> DepthDelta:
    timestamp = now_ms()
    return DepthDelta(SYMBOL, first, last, timestamp, timestamp, bids, asks)


def test_snapshot_bridge_overlap_deletion_sort_and_precision() -> None:
    book = LocalBook(snapshot())
    assert book.observation(now_ms(), 15_000) is None
    assert not book.apply(delta(98, 100))
    assert book.apply(delta(99, 102, (("100", "0"), ("99.5", "0.00000001"))))
    data = book.observation(now_ms(), 15_000)
    assert data is not None
    assert data["update_id"] == 102
    assert data["bids"][0] == ["99.5", "0.00000001"]
    assert len(data["bids"]) == len(data["asks"]) == TOP_LEVELS
    assert not book.apply(delta(102, 102, (("99.5", "0"),)))
    assert book.apply(delta(103, 103, (("0.0001", "99"),)))  # outside known region
    assert Decimal("0.0001") not in book.bids
    assert book.observation(now_ms() + 30_000, 15_000) is None


def test_sequence_gap_invalidates_without_stale_book() -> None:
    book = LocalBook(snapshot())
    assert book.apply(delta(101, 101))
    with pytest.raises(FeedError, match="depth_sequence_gap"):
        book.apply(delta(103, 105))
    assert book.observation(now_ms(), 15_000) is None
    with pytest.raises(FeedError, match="depth_requires_resync"):
        book.apply(delta(102, 102))


@pytest.mark.parametrize("bids,reason", [
    ((("101", "1"),), "crossed_depth_book"),
    (tuple((str(price), "0") for price in range(100, 70, -1)), "depth_known_region_depleted"),
])
def test_crossing_or_known_region_depletion_invalidates(
    bids: tuple[tuple[str, str], ...], reason: str,
) -> None:
    book = LocalBook(snapshot())
    with pytest.raises(FeedError, match=reason):
        book.apply(delta(101, 101, bids))
    assert book.observation(now_ms(), 15_000) is None


def test_memory_cap_invalidates() -> None:
    book = LocalBook(snapshot())
    bids = tuple((str(Decimal("90") + Decimal(i) / 100_000), "1") for i in range(2000))
    with pytest.raises(FeedError, match="depth_memory_cap"):
        book.apply(delta(101, 101, bids))


@pytest.mark.parametrize("field,value", [
    ("U", 120), ("u", -1), ("s", "OTHER"), ("b", [["1", "-1"]]),
    ("a", [["101", "1"], ["101.0", "2"]]), ("E", 4_102_444_800_000),
    ("b", [["1"]]),
])
def test_reject_malformed_deltas(field: str, value: Any) -> None:
    timestamp = now_ms()
    row = {"s": SYMBOL, "e": "depthUpdate", "U": 101, "u": 101,
           "E": timestamp, "b": [], "a": []}
    row[field] = value
    with pytest.raises(FeedError):
        parse_delta(SYMBOL, {"stream": "btcusdt@depth@100ms", "data": row}, timestamp)


def test_reject_bad_snapshot() -> None:
    raw = raw_snapshot()
    raw["bids"][0][1] = "0"
    with pytest.raises(FeedError):
        parse_snapshot(SYMBOL, raw)


def test_archive_dedup_prune_and_candle_coverage(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'depth.db'}")
    Base.metadata.create_all(engine)
    ts = now_ms()
    book = LocalBook(snapshot())
    book.apply(delta(101, 101))
    observed = book.observation(now_ms(), 15_000)
    assert observed is not None
    save_depth(engine, observed, ts)
    save_depth(engine, observed, ts)
    book.apply(delta(102, 102))
    observed2 = book.observation(now_ms(), 15_000)
    assert observed2 is not None
    save_depth(engine, observed2, ts)
    assert len(recent_depth(engine, SYMBOL, 10)) == 2
    end = ts // MINUTE_MS * MINUTE_MS
    bar = end - 2 * MINUTE_MS
    save_closed(engine, [
        Candle(SYMBOL, bar, bar + MINUTE_MS - 1, "1", "2", "1", "1", "1", "1", 1, True)
    ])
    assert prune_depth(engine, ts - 5000, 1) == 1
    stored = recent_depth(engine, SYMBOL, 10)
    assert len(stored) == 1 and stored[0]["update_id"] == 102
    assert stored[0]["bids"][0] == ["100", "1.00000001"]
    report = candle_coverage(engine, SYMBOL, 4, end)
    assert report["stored_candles"] == 1 and report["missing_candles"] == 3
    assert report["missing_ranges"] == [
        {"start_ms": end - 4 * MINUTE_MS, "end_exclusive_ms": bar, "missing_candles": 2},
        {"start_ms": end - MINUTE_MS, "end_exclusive_ms": end, "missing_candles": 1},
    ]
    assert candle_coverage(engine, SYMBOL, 1, bar + MINUTE_MS)["complete_in_window"]
    engine.dispose()


class FakeSource:
    def __init__(self) -> None:
        self.opened = False
        self.closed = False

    async def depth_stream(self, symbol: str) -> AsyncGenerator[DepthDelta, None]:
        self.opened = True
        try:
            yield delta(99, 100)
            yield delta(101, 101)
            yield delta(103, 103)
        finally:
            self.closed = True

    async def depth_snapshot(self, symbol: str) -> DepthSnapshot:
        assert self.opened
        return snapshot()


def test_worker_sync_archive_and_gap_cleanup(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'worker.db'}")
    Base.metadata.create_all(engine)
    source = FakeSource()
    worker = DepthWorker(engine, source, SYMBOL, 15_000, True)
    with pytest.raises(FeedError, match="depth_sequence_gap"):
        asyncio.run(worker.cycle())
    assert source.closed
    assert worker.snapshot(now_ms())["book"] is None
    assert len(recent_depth(engine, SYMBOL, 10)) == 1
    assert any(event["event_type"] == "depth.ready" for event in recent_events(engine, 10))
    engine.dispose()


def test_depth_config_requires_primary() -> None:
    with pytest.raises(ValueError, match="requires market data"):
        Settings(depth_data_enabled=True, market_data_enabled=False)


@pytest.mark.parametrize("mode", ["ready", "old", "future", "timeout", "wrong_symbol"])
def test_refresh_requires_contiguous_verified_replacement(mode: str) -> None:
    from dataclasses import replace

    from app.market_data.depth_feed import DepthRefresh

    class RefreshSource(FakeSource):
        async def depth_snapshot(self, symbol: str) -> DepthSnapshot:
            if mode == "timeout":
                raise TimeoutError()
            return replace(
                snapshot(), symbol="ETHUSDT" if mode == "wrong_symbol" else symbol,
                last_id={"old": 99, "future": 103}.get(mode, 101),
            )

    async def run() -> None:
        original = LocalBook(snapshot())
        refresh = DepthRefresh(RefreshSource(), SYMBOL)
        refresh.next_attempt = 0
        first = delta(101, 101)
        assert original.apply(first)
        assert refresh.advance(original, first) is original
        await asyncio.sleep(0)
        second = delta(102, 102, (("100", "0"),))
        assert original.apply(second)
        if mode == "wrong_symbol":
            with pytest.raises(FeedError, match="unexpected_depth_symbol"):
                refresh.advance(original, second)
        else:
            result = refresh.advance(original, second)
            assert (result is not original) == (mode == "ready")
            assert result.last_id == 102 and result.bids == original.bids
            if mode == "future":
                for i in (103, 104):
                    event = delta(i, i)
                    assert original.apply(event)
                    result = refresh.advance(original, event)
                    assert (result is original) == (i == 103)
                    assert result.last_id == i
        await refresh.close()
        assert refresh.task is None and not refresh.buffer

    asyncio.run(run())


@pytest.mark.parametrize("fault", ["stale", "sequence", "crossed", "depleted"])
def test_between_samples_still_rejects_faults(tmp_path, monkeypatch, fault):
    from dataclasses import replace
    from types import SimpleNamespace

    from app.market_data import depth_feed

    rendered = []
    original = LocalBook.observation

    def observe(self, current_ms, stale_ms):
        rendered.append(self.last_id)
        return original(self, current_ms, stale_ms)

    class Burst(FakeSource):
        async def depth_stream(self, symbol):
            self.opened = True
            yield delta(101, 101)
            for i in range(102, 112):
                yield delta(i, i, (("99", str(i)),))
            if fault == "stale":
                yield replace(delta(112, 112), event_ms=now_ms() - 15_001)
            elif fault == "sequence":
                yield delta(113, 113)
            elif fault == "crossed":
                yield delta(112, 112, (("101", "1"),))
            else:
                yield delta(112, 112, tuple((str(i), "0") for i in range(100, 70, -1)))

    reasons = {
        "stale": "stale_depth_event",
        "sequence": "depth_sequence_gap",
        "crossed": "crossed_depth_book",
        "depleted": "depth_known_region_depleted",
    }
    monkeypatch.setattr(depth_feed, "time", SimpleNamespace(monotonic=lambda: 100.0))
    monkeypatch.setattr(LocalBook, "observation", observe)
    engine = make_engine(f"sqlite:///{tmp_path / 'burst.db'}")
    Base.metadata.create_all(engine)
    worker = DepthWorker(engine, Burst(), SYMBOL, 15_000, True, sample_ms=250)
    try:
        with pytest.raises(FeedError, match=reasons[fault]):
            asyncio.run(worker.cycle())
        assert rendered == [101]
        assert worker.samples == 1 and worker.book is None
    finally:
        engine.dispose()


def test_depth_readiness_audit_cannot_persist_an_expired_book(tmp_path, monkeypatch):
    from app.market_data import depth_feed

    clock = now_ms()

    async def delayed(engine, kind, details):
        nonlocal clock
        if kind == "depth.ready":
            clock += 16_000

    monkeypatch.setattr(depth_feed, "audit", delayed)
    monkeypatch.setattr(depth_feed, "now_ms", lambda: clock)
    monkeypatch.setitem(globals(), "now_ms", lambda: clock)
    engine = make_engine(f"sqlite:///{tmp_path / 'expired.db'}")
    Base.metadata.create_all(engine)
    worker = DepthWorker(engine, FakeSource(), SYMBOL, 15_000, True, sample_ms=250)
    try:
        with pytest.raises(FeedError, match="stale_depth_event"):
            asyncio.run(worker.cycle())
        assert worker.samples == 0 and worker.book is None
        assert recent_depth(engine, SYMBOL, 10) == []
    finally:
        engine.dispose()
