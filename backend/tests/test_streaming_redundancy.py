"""Independent qualification, stream fault recovery and venue isolation."""
import asyncio
from collections.abc import AsyncGenerator
from dataclasses import asdict, replace
from pathlib import Path
from unittest.mock import Mock

import pytest

from app.db import Base, make_engine, recent_events
from app.market_data import reference_feed
from app.market_data.kraken_reference import KrakenPublicPriceSource
from app.market_data.models import FeedError
from app.market_data.okx_reference import OkxPublicPriceSource, parse_trades, verify_pair
from app.market_data.reference_feed import RedundantReferenceFeed, StreamingWorker
from app.market_data.reference_models import (
    PRIMARY,
    SECONDARY,
    TERTIARY,
    PriceObservation,
    ReferencePolicy,
)
from app.market_data.reference_storage import reference_history, save_reference
from app.market_data.source import now_ms

TS = 1_800_000_000_000


def p(source: str, stamp: int = TS, price: str = "100", trade_id: int = 1) -> PriceObservation:
    if source == PRIMARY:
        return PriceObservation(PRIMARY, "BTCUSDT", "BTCUSDT", "BTC", "USDT",
                                "aggregate_trade", trade_id, stamp, stamp, price)
    if source == SECONDARY:
        return PriceObservation(SECONDARY, "BTCUSDT", "XBTUSDT", "BTC", "USDT",
                                "trade", trade_id, stamp, stamp, price)
    return PriceObservation(TERTIARY, "BTCUSDT", "BTC-USDT", "BTC", "USDT",
                            "aggregate_trade", trade_id, stamp, stamp, price)


def test_metadata_rejects_nonspot_and_wrong_currency() -> None:
    row = {"instId": "BTC-USDT", "instType": "SPOT", "baseCcy": "BTC",
           "quoteCcy": "USDT", "state": "live"}
    verify_pair("BTCUSDT", {"code": "0", "data": [row]})
    for field, invalid in (("instType", "SWAP"), ("baseCcy", "ETH"),
                           ("quoteCcy", "USD"), ("state", "suspend")):
        with pytest.raises(FeedError):
            verify_pair("BTCUSDT", {"code": "0", "data": [{**row, field: invalid}]})


def test_trade_strict_venue_price_timestamp_and_id() -> None:
    row = {"instId": "BTC-USDT", "tradeId": "1", "px": "100.00000001", "ts": str(TS)}
    payload = {"arg": {"channel": "trades", "instId": "BTC-USDT"}, "data": [row]}
    assert parse_trades("BTCUSDT", payload, TS) == [p(TERTIARY, price="100.00000001")]
    for field, invalid in (("instId", "ETH-USDT"), ("tradeId", "-1"),
                           ("px", "0"), ("ts", str(TS + 6000)), ("px", 10.0)):
        with pytest.raises(FeedError):
            parse_trades("BTCUSDT", {**payload, "data": [{**row, field: invalid}]}, TS)


def test_independent_backup_anchors_and_sticky_switch() -> None:
    policy = ReferencePolicy("BTCUSDT", 15_000, 100)
    policy.evaluate(TS, p(PRIMARY), p(SECONDARY))
    assert not policy.eligible(TS, p(TERTIARY))
    assert policy.evaluate(TS + 1000, None, None, p(TERTIARY)).selected is None
    policy.evaluate(TS + 5000, p(PRIMARY, TS + 5000), p(SECONDARY, TS + 5000),
                    p(TERTIARY, TS + 5000))
    policy.evaluate(TS + 10_000, p(PRIMARY, TS + 10_000), p(SECONDARY, TS + 10_000),
                    p(TERTIARY, TS + 10_000))
    first = policy.evaluate(TS + 11_000, None, p(SECONDARY, TS + 11_000),
                            p(TERTIARY, TS + 10_000))
    assert first.selected is not None and first.selected.source == SECONDARY
    sticky = policy.evaluate(TS + 12_000, None, p(SECONDARY, TS + 11_000),
                             p(TERTIARY, TS + 12_000))
    assert sticky.selected is not None and sticky.selected.source == SECONDARY
    switched = policy.evaluate(TS + 13_000, None, None, p(TERTIARY, TS + 13_000))
    assert switched.selected is not None and switched.selected.source == TERTIARY


def test_cross_backup_disagreement_revokes_both_anchors() -> None:
    policy = ReferencePolicy("BTCUSDT", 15_000, 100)
    policy.evaluate(TS, p(PRIMARY), p(SECONDARY), p(TERTIARY))
    outcome = policy.evaluate(TS + 1000, None, p(SECONDARY, TS + 1000, "100"),
                              p(TERTIARY, TS + 1000, "102"))
    assert outcome.state == "disagreement" and outcome.selected is None
    assert not policy.agreements
    assert policy.evaluate(TS + 2000, None, None, p(TERTIARY, TS + 2000)).selected is None


def test_stale_primary_anchor_not_renewed_by_other_venue() -> None:
    policy = ReferencePolicy("BTCUSDT", 15_000, 100)
    policy.evaluate(TS, p(PRIMARY), p(SECONDARY), p(TERTIARY))
    stamp = TS + 125_000
    policy.evaluate(stamp, p(PRIMARY, stamp), None, p(TERTIARY, stamp))
    assert not policy.eligible(stamp, p(SECONDARY, stamp))
    assert policy.eligible(stamp, p(TERTIARY, stamp))


def test_venue_storage_isolation(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'ref.db'}")
    Base.metadata.create_all(engine)
    save_reference(engine, p(SECONDARY))
    save_reference(engine, p(TERTIARY))
    save_reference(engine, p(TERTIARY))
    rows = reference_history(engine, "BTCUSDT", 10)
    assert len(rows) == 2
    assert {r["source"] for r in rows} == {SECONDARY, TERTIARY}
    assert reference_history(engine, "BTCUSDT", 10, TERTIARY)[0]["source"] == TERTIARY
    assert len(reference_history(engine, "BTCUSDT", 10, TERTIARY)) == 1
    # A fresh OKX write must not prune Kraken's independent cache.
    save_reference(engine, p(TERTIARY, TS + 8 * 24 * 3_600_000, trade_id=2))
    assert {r["source"] for r in reference_history(engine, "BTCUSDT", 10)} == {
        SECONDARY, TERTIARY,
    }
    engine.dispose()


def test_worker_disconnect_recovery_and_regression(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    class FakeSource:
        attempts = 0

        async def discover(self, symbol: str) -> None:
            self.attempts += 1

        async def stream(self, symbol: str) -> AsyncGenerator[PriceObservation, None]:
            if self.attempts == 1:
                raise FeedError("simulated_disconnect")
            yield p(TERTIARY, now_ms(), trade_id=2)
            await asyncio.Event().wait()

    async def exercise() -> None:
        engine = make_engine(f"sqlite:///{tmp_path / 'ref.db'}")
        Base.metadata.create_all(engine)
        worker = StreamingWorker(engine, FakeSource(), "BTCUSDT")
        task = asyncio.create_task(worker.run())
        try:
            async with asyncio.timeout(3):
                while worker.state != "observing":
                    await asyncio.sleep(.01)
            assert worker.failures == 1 and worker.available(now_ms(), 15_000)
            assert worker.observation is not None
            with pytest.raises(FeedError, match="tertiary_trade_regressed"):
                await worker.accept(replace(worker.observation, trade_id=1), False)
            assert any(event["event_type"] == "reference.secondary_retry"
                       for event in recent_events(engine, 10))
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            assert worker.state == "stopped"
            engine.dispose()

    monkeypatch.setattr(reference_feed, "POLL_SECONDS", .01)
    asyncio.run(exercise())


def test_soak_tolerates_disappearing_journal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from scripts.market_data_soak import temporary_db_bytes

    db = tmp_path / "soak.db"
    db.write_bytes(b"123")
    journal = tmp_path / "soak.db-journal"
    journal.write_bytes(b"456")
    original_stat = Path.stat

    def stat(path: Path, *args, **kwargs):
        if path == journal:
            raise FileNotFoundError
        return original_stat(path, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", stat)
    assert temporary_db_bytes(tmp_path) == 3


def test_coordinator_switches_and_fails_closed_before_evaluation(tmp_path: Path) -> None:
    class Primary:
        online = True

        def snapshot(self, timestamp: int | None = None):
            return {"symbols": [{
                "symbol": "BTCUSDT", "trade_fresh": self.online,
                "trade": {**asdict(p(PRIMARY)), "origin": "websocket"},
            }]}

    async def exercise() -> None:
        engine = make_engine(f"sqlite:///{tmp_path / 'ref.db'}")
        Base.metadata.create_all(engine)
        primary = Primary()
        feed = RedundantReferenceFeed(
            engine, primary, KrakenPublicPriceSource(), ("BTCUSDT",), True, 15, 100,
            OkxPublicPriceSource(),
        )
        kraken, okx = feed.workers["BTCUSDT"], feed.tertiary_workers["BTCUSDT"]
        kraken.metadata_until = float("inf")
        kraken.observation, kraken.state = p(SECONDARY, TS), "observing"
        okx.observation, okx.state = p(TERTIARY, TS + 100), "observing"
        await feed.step(TS + 500)
        assert feed.snapshot(TS + 500)["redundancy_ready"]
        primary.online = False
        await feed.step(TS + 1000)
        assert feed.snapshot(TS + 1000)["symbols"][0]["selected"]["source"] == TERTIARY
        okx.state = "reconnecting"
        assert not feed.snapshot(TS + 1100)["reference_available"]
        await feed.step(TS + 1200)
        snapshot = feed.snapshot(TS + 1200)
        assert snapshot["symbols"][0]["selected"]["source"] == SECONDARY
        assert snapshot["execution_data_available_from_fallback"] is False
        assert recent_events(engine, 1)[0]["details"]["previous_source"] == TERTIARY
        okx.state = "observing"
        okx.observation = p(TERTIARY, TS + 1200, "103", 2)
        assert not feed.snapshot(TS + 1300)["reference_available"]
        assert not feed.snapshot(TS + 1300)["redundancy_ready"]
        await feed.step(TS + 1500)
        assert feed.snapshot(TS + 1500)["symbols"][0]["state"] == "disagreement"
        engine.dispose()

    asyncio.run(exercise())


@pytest.mark.parametrize("reject", [False, True])
def test_metadata_refresh_on_active_connection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reject: bool,
) -> None:
    class Source:
        checks = 0
        connections = 0

        async def discover(self, symbol: str) -> None:
            self.checks += 1
            if reject and self.checks > 1:
                raise FeedError("instrument_suspended", 60)

        async def stream(self, symbol: str) -> AsyncGenerator[PriceObservation, None]:
            self.connections += 1
            yield p(TERTIARY, now_ms())
            # Advance only the worker's read of the clock into its refresh window.
            # The event loop and outer timeout still use real monotonic time.
            clock.time.return_value += reference_feed.METADATA_RECHECK_SECONDS - 15
            yield p(TERTIARY, now_ms(), trade_id=2)
            await asyncio.Event().wait()

    async def exercise() -> None:
        engine = make_engine(f"sqlite:///{tmp_path / 'refresh.db'}")
        Base.metadata.create_all(engine)
        clock.time.return_value = asyncio.get_running_loop().time()
        source = Source()
        worker = StreamingWorker(engine, source, "BTCUSDT")
        task = asyncio.create_task(worker.run())
        try:
            async with asyncio.timeout(3):
                while not worker.failures and (
                    worker.observation is None or worker.observation.trade_id != 2
                ):
                    await asyncio.sleep(.01)
            assert source.connections == 1 and source.checks == 2
            if reject:
                assert worker.available(now_ms(), 15_000) is None
                assert worker.error == "instrument_suspended"
            else:
                assert worker.failures == 0 and worker.available(now_ms(), 15_000)
                assert recent_events(engine, 1)[0]["event_type"] == "reference.metadata_revalidated"
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            engine.dispose()

    api = Mock(wraps=asyncio)
    api.CancelledError = asyncio.CancelledError
    clock = Mock()
    api.get_running_loop.return_value = clock
    monkeypatch.setattr(reference_feed, "asyncio", api)
    asyncio.run(exercise())


@pytest.mark.parametrize("trade_age,receipt_age,reason", [
    (31000, 0, "trade_stale"), (0, 16000, "receipt_stale"),
    (-5001, 0, "clock_skew"), (0, 0, "awaiting_agreement")
])
def test_qualification_explains_unavailable_backup(
    trade_age: int, receipt_age: int, reason: str,
) -> None:
    policy = ReferencePolicy("BTCUSDT", 15000, 100)
    item = replace(p(SECONDARY, TS - trade_age), received_ms=TS - receipt_age)
    assert policy.qualification(TS, item) == reason
    assert not policy.eligible(TS, item)
