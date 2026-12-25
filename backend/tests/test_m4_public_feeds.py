"""Exercise public worker lifetimes with in-process stand-ins only. Never open a feed."""

import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

from app.db import make_engine
from app.market_data.aud_quote import QuoteFeed
from app.market_data.aud_reference import AudReference, KrakenPublicAudSource
from app.market_data.aud_venues import VENUES, VenueWorker
from app.market_data.depth_feed import DepthFeed
from app.market_data.feed import MarketFeed
from app.market_data.independent_quote import IndependentQuote
from app.market_data.kraken_reference import KrakenPublicPriceSource
from app.market_data.micro_feed import MicroFeed
from app.market_data.okx_reference import OkxPublicPriceSource
from app.market_data.reference_feed import RedundantReferenceFeed
from app.market_data.source import BinancePublicSource
from scripts.m4_public_feeds import PublicFeedError, observe_feeds


@pytest.fixture
def isolated(monkeypatch):
    state = SimpleNamespace(
        clients=[], closed=[], started=[], stopped=[], fault=None,
        engines=(make_engine("sqlite://"), make_engine("sqlite://")),
    )

    @asynccontextmanager
    async def client(source):
        if state.fault == "setup" and isinstance(source, KrakenPublicPriceSource):
            raise OSError("PRIVATE setup")
        state.clients.append(source)
        try:
            yield
        finally:
            assert len(state.stopped) == len(state.started)
            state.closed.append(source)
            if state.fault == "shutdown":
                raise OSError("PRIVATE shutdown")

    def stub(method):
        async def run(worker):
            assert len(state.clients) == 2 and not state.closed
            state.started.append((worker, method))
            try:
                if isinstance(worker, MarketFeed):
                    if state.fault == "return":
                        return
                    if state.fault == "cancel":
                        raise asyncio.CancelledError
                    if state.fault == "raise":
                        raise OSError("PRIVATE failure")
                await asyncio.Event().wait()
            finally:
                await asyncio.sleep(0)
                state.stopped.append((worker, method))

        return run

    for source in (KrakenPublicAudSource, KrakenPublicPriceSource):
        monkeypatch.setattr(source, "lifespan", client)
    for cls in (
        MarketFeed, MicroFeed, DepthFeed, RedundantReferenceFeed,
        AudReference, QuoteFeed, IndependentQuote, VenueWorker,
    ):
        monkeypatch.setattr(cls, "run", stub("run"))
    for method in ("run_stream", "monitor_basis"):
        monkeypatch.setattr(AudReference, method, stub(method))
    try:
        yield state
    finally:
        for engine in state.engines:
            engine.dispose()
        assert state.closed == state.clients[::-1]
        assert set(state.started) == set(state.stopped)


def test_fixed_public_configuration_and_separate_periodic_depth(isolated, monkeypatch):
    monkeypatch.setenv("AUTOTRADER_MARKET_DATA_SYMBOLS", "PRIVATE override")
    monkeypatch.setenv("AUTOTRADER_DEPTH_SAMPLE_MS", "5000")
    monkeypatch.setenv("AUTOTRADER_REFERENCE_MAX_DEVIATION_BPS", "10")

    async def check():
        before = asyncio.all_tasks()
        main, periodic = isolated.engines
        async with observe_feeds(main, periodic) as feeds:
            await asyncio.sleep(0)
            assert feeds.policy().model_dump() == {"stale_ms": 15000, "deviation_bps": 100}
            candles, ref, aud, depth = feeds.candles, feeds.reference, feeds.aud, feeds.depth
            micro = ref.primary
            assert candles.symbols == micro.symbols == ref.symbols == ("BTCUSDT", "ETHUSDT")
            assert candles.history_limit == 241 and micro.row_cap == 100_000
            assert depth.row_cap == 10_000
            assert micro.retention_ms == depth.retention_ms == 86_400_000
            assert isinstance(candles.source, BinancePublicSource)
            assert candles.source is micro.source
            for worker in depth.workers:
                assert worker.source is candles.source and worker.sample_seconds == 0.25
                assert worker.engine is periodic
            assert all(w.source is isolated.clients[1] for w in ref.workers.values())
            assert all(
                isinstance(w.source, OkxPublicPriceSource) for w in ref.tertiary_workers.values()
            )
            assert aud.source is isolated.clients[0]
            assert tuple(w.source for w in aud.venues) == VENUES
            expected = (candles, micro, depth, ref, aud, aud.book, aud.quotes, *aud.venues)
            assert len(isolated.started) == len(expected) + 2
            assert set(isolated.started) == {(w, "run") for w in expected} | {
                (aud, "run_stream"), (aud, "monitor_basis")
            }
            for worker in expected:
                assert worker.engine is (periodic if worker is depth else main)
        assert asyncio.all_tasks() == before

    asyncio.run(check())


@pytest.mark.parametrize("fault", ["setup", "raise", "return", "cancel", "shutdown"])
def test_failure_stops_observation_without_private_diagnostics(isolated, fault, capsys):
    isolated.fault = fault

    async def check():
        before = asyncio.all_tasks()
        stage = fault if fault in ("setup", "shutdown") else "worker"
        async with asyncio.timeout(2):
            with pytest.raises(PublicFeedError, match=f"^public feed {stage} failed$"):
                async with observe_feeds(*isolated.engines):
                    await asyncio.sleep(0)
                    if stage == "worker":
                        await asyncio.Event().wait()
        assert asyncio.all_tasks() == before

    asyncio.run(check())
    assert capsys.readouterr() == ("", "")


@pytest.mark.parametrize("cancel", [False, True])
def test_caller_failure_or_cancellation_propagates_after_teardown(isolated, cancel):
    async def check():
        before = asyncio.all_tasks()
        error = asyncio.CancelledError if cancel else ValueError
        with pytest.raises(error):
            async with observe_feeds(*isolated.engines):
                await asyncio.sleep(0)
                if cancel:
                    asyncio.current_task().cancel()
                    await asyncio.sleep(0)
                raise ValueError("observer failed")
        assert asyncio.all_tasks() == before

    asyncio.run(check())


def test_expired_owner_deadline_drains_workers_then_closes_clients(isolated):
    async def check():
        before = asyncio.all_tasks()
        with pytest.raises(TimeoutError):
            async with asyncio.timeout(None) as deadline:
                async with observe_feeds(*isolated.engines):
                    await asyncio.sleep(0)
                    deadline.reschedule(asyncio.get_running_loop().time())
                    await asyncio.Event().wait()
        assert isolated.stopped and len(isolated.closed) == 2
        assert asyncio.all_tasks() == before

    asyncio.run(check())


def test_failed_final_flush_does_not_restart_the_public_stream(isolated, monkeypatch):
    retried = False

    async def failed_flush(micro):
        nonlocal retried
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            # Simulate MicroFeed.run catching a storage error from cycle's final flush.
            micro.state = "reconnecting"
            await asyncio.sleep(2)
            retried = True

    monkeypatch.setattr(MicroFeed, "run", failed_flush)

    async def check():
        before = asyncio.all_tasks()
        with pytest.raises(PublicFeedError):
            async with observe_feeds(*isolated.engines):
                await asyncio.sleep(0)
        assert not retried and asyncio.all_tasks() == before

    asyncio.run(check())


def test_shared_or_non_sqlite_engines_refused_before_clients(isolated, tmp_path):
    async def check():
        main, _ = isolated.engines
        external = SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))
        url = f"sqlite:///{tmp_path / 'duplicate.db'}"
        first, second = make_engine(url), make_engine(url)
        try:
            for pair in ((main, main), (main, external), (first, second)):
                with pytest.raises(PublicFeedError, match="separate"):
                    async with observe_feeds(*pair):
                        pytest.fail("unexpected startup")
        finally:
            first.dispose()
            second.dispose()
        assert not isolated.clients

    asyncio.run(check())
