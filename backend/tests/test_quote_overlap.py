"""Drive both public quote workers through an overlapping outage entirely offline."""

import asyncio
import json
from datetime import UTC, datetime
from unittest.mock import AsyncMock

import httpx
import pytest

from app.db import Base, make_engine
from app.market_data import aud_quote, independent_quote
from app.market_data.aud_quote import PAIR, SUBSCRIBE
from app.market_data.aud_reference import FX_SOURCE, AudRate, AudReference, KrakenPublicAudSource
from app.market_data.aud_venues import IR
from app.market_data.models import FeedError
from scripts.quote_evidence import QuoteEvidence

START = 1_800_000_000_000
ACK = {"method": "subscribe", "success": True, "result": {**SUBSCRIBE, "symbol": PAIR}}


def stamp(second):
    return datetime.fromtimestamp(START / 1000 + second, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def ticker(second, kind="update"):
    return dict(
        channel="ticker",
        type=kind,
        data=[
            dict(
                symbol=PAIR, timestamp=stamp(second), bid="1.499", ask="1.501", bid_qty=2, ask_qty=3
            )
        ],
    )


def book(second, bid=1.499, ask=1.501):
    return httpx.Response(
        200,
        json=dict(
            PrimaryCurrencyCode="USDT",
            SecondaryCurrencyCode="AUD",
            CreatedTimestampUtc=stamp(second),
            BuyOrders=[dict(OrderType="LimitBid", Price=bid, Volume=2)],
            SellOrders=[dict(OrderType="LimitOffer", Price=ask, Volume=3)],
        ),
    )


@pytest.fixture
def service(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'overlap.db'}")
    Base.metadata.create_all(engine)
    try:
        yield AudReference(
            engine, KrakenPublicAudSource(), True, quote_enabled=True, book_enabled=True
        )
    finally:
        engine.dispose()


@pytest.mark.parametrize("trade_present", [False, True])
def test_stall_during_book_timeout_and_independent_recovery(service, monkeypatch, trade_present):
    now = START
    evidence = QuoteEvidence()
    monkeypatch.setattr(aud_quote, "now_ms", lambda: now)
    monkeypatch.setattr(independent_quote, "now_ms", lambda: now)

    def poll(slot):
        prices = [
            dict(symbol=s, price="10", fresh=True, event_ms=now) for s in ("BTCUSDT", "ETHUSDT")
        ]
        row = service.snapshot(prices, now)
        evidence.sample(row, slot)
        return row

    async def exercise():
        nonlocal now
        if trade_present:
            await service.accept(AudRate(1, START, START, "1.50"), "rest")
            service.state = "observing"

        # Stop the workers only at their public I/O boundaries. All parsing, persistence,
        # quote expiry, retry state, selection and recovery run through production code.
        incoming, ready = asyncio.Queue(), asyncio.Queue()
        delays, resume = asyncio.Queue(), asyncio.Queue()
        responses = iter(
            [book(25), httpx.ReadTimeout("offline"), book(35), book(40, 1.52, 1.522), book(45)]
        )

        def respond(request):
            item = next(responses)
            if isinstance(item, Exception):
                raise item
            return item

        async def receive():
            ready.put_nowait("reading")
            msg = await incoming.get()
            if isinstance(msg, Exception):
                raise msg
            return json.dumps(msg)

        async def pause(delay):
            if asyncio.current_task() is primary:
                ready.put_nowait(("retry", delay))
                await incoming.get()
            else:
                delays.put_nowait(delay)
                await resume.get()

        socket = AsyncMock()
        socket.__aenter__.return_value.recv.side_effect = receive
        monkeypatch.setattr(aud_quote, "connect", lambda *a, **kw: socket)
        client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: client)
        monkeypatch.setattr(asyncio, "sleep", pause)

        async def send(frame, expected="reading"):
            incoming.put_nowait(frame)
            assert await ready.get() == expected

        primary = asyncio.create_task(service.quotes.run())
        backup = None
        try:
            assert await ready.get() == "reading"
            await send(ACK)
            await send(ticker(0, "snapshot"))
            assert poll(0)["quote_source"] == FX_SOURCE
            now = START + 15_000
            assert poll(1)["quote_fresh"]
            now += 1
            await send({"channel": "heartbeat"})
            assert not poll(2)["quote_usable"]

            now = START + 25_000
            backup = asyncio.create_task(service.book.run())
            assert await delays.get() == 5
            assert poll(3)["quote_source"] == IR

            now = START + 30_000
            await send(FeedError("quote_stream_stalled"), ("retry", 5))
            resume.put_nowait(None)
            assert await delays.get() == 5
            row = poll(4)
            assert row["book"]["error"] == "ReadTimeout" and not row["book"]["fresh"]
            assert row["book"]["quote"]["event_ms"] == START + 25_000
            assert row["quote_diagnostics"]["retry_causes"] == {"no_progress": 1}
            assert not row["quote_usable"] and row["quote_source"] is None
            assert row["trade_fresh"] is trade_present
            assert row["basis"] == ("last_trade" if trade_present else "unavailable")
            assert all((s["indicative_aud"] is not None) == trade_present for s in row["symbols"])

            now = START + 35_000
            await send(None)  # end primary retry delay
            await send(ACK)
            await send(ticker(0, "snapshot"))
            row = poll(5)
            assert row["quote_state"] == "awaiting_update" and not row["quote_usable"]
            resume.put_nowait(None)
            assert await delays.get() == 5
            row = poll(6)
            assert row["book"]["recoveries"] == 1 and row["quote_source"] == IR
            assert row["basis"] == ("last_trade" if trade_present else "quote_midpoint")

            await send(ticker(35))
            row = poll(7)
            assert row["quote_recovery"]["same_socket_recoveries"] == 1
            assert row["quote_source"] == FX_SOURCE

            now = START + 40_000
            resume.put_nowait(None)
            assert await delays.get() == 5
            row = poll(8)
            assert row["quote_fresh"] and row["book"]["fresh"]
            assert row["basis"] == "disagreement" and not row["quote_usable"]
            assert row["selected_source"] is row["quote_source"] is None
            assert all(s["indicative_aud"] is None for s in row["symbols"])

            now = START + 45_000
            resume.put_nowait(None)
            assert await delays.get() == 5
            row = poll(9)
            assert row["quote_source"] == FX_SOURCE and row["conflict_key"] is None
            assert row["basis"] == ("last_trade" if trade_present else "quote_midpoint")
            now = START + 65_001
            row = poll(10)
            assert row["basis"] == "unavailable" and not row["trade_fresh"]
            assert not row["quote_usable"] and row["selected_source"] is None
        finally:
            tasks = [task for task in (primary, backup) if task]
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def bounded():
        async with asyncio.timeout(5):
            await exercise()

    asyncio.run(bounded())
    assert service.quotes.state == service.book.state == "stopped"
    report = evidence.report()
    assert report["fresh_but_vetoed"] == 1 and report["backup_selected"] == 2
    assert report["misses_by_state"] == {"stale": 3, "retry": 1, "awaiting_update": 2}
    assert report["overlap"] == {
        "backup_only_vetoed": 0,
        "neither_fresh": 4,
        "trade_aligned_during_absence": 3 if trade_present else 0,
        "backup_read_timeout_during_absence": 2,
        "sequences": 3,
        "longest_polls": 2,
        "trailing_polls": 1,
        "interrupted": 0,
        "first_return": {IR: 2},
    }


def test_backup_veto_and_missed_slot_do_not_invent_coverage():
    from scripts.review_evidence import verify_overlap

    evidence = QuoteEvidence()
    missing = dict(
        quote_fresh=False,
        quote_state="retry",
        quote_source=None,
        quote_usable=False,
        book={"fresh": False},
        basis="disagreement",
    )
    backup_blocked = missing | {"book": {"fresh": True}}
    evidence.sample(missing, 0)
    evidence.sample(backup_blocked, 2)
    evidence.sample(missing, 3)
    evidence.sample(backup_blocked, 4)
    report = evidence.report()
    data = report["overlap"]
    assert data["backup_only_vetoed"] == data["neither_fresh"] == 2
    assert data["interrupted"] == 1 and data["first_return"] == {"vetoed": 1}
    counts = dict(polls=4, quote_usable=0, quote_backup=0, book_fresh=2, aud_trade=0)
    verify_overlap(report, counts)
    data["first_return"]["vetoed"] = 2
    with pytest.raises(ValueError):
        verify_overlap(report, counts)
    data["first_return"]["vetoed"] = 1
    data["backup_only_vetoed"] = 0
    with pytest.raises(ValueError):
        verify_overlap(report, counts)


@pytest.mark.parametrize("trade_present", [True, False])
@pytest.mark.parametrize("fault", ["duplicate", "older", "same_time_new_price", "same_time_wide"])
def test_stale_primary_with_nonadvancing_backup(service, monkeypatch, trade_present, fault):
    """A retained book can be recent yet unusable until a later fetch advances."""
    now = START + 17_000
    service.quotes.quote = aud_quote.parse_quote(ticker(0, "snapshot"), START)
    service.quotes.state = "observing"
    if trade_present:
        service.rate = AudRate(1, START, START, "1.50")
        service.state = "observing"
    invalid = {
        "duplicate": book(17),
        "older": book(16),
        "same_time_new_price": book(17, 1.500, 1.502),
        "same_time_wide": book(17, 1.49, 1.52),
    }[fault]
    replies = iter([book(17), invalid, book(27)])
    evidence = QuoteEvidence()
    waits = []

    def sample(second):
        at = START + second * 1000
        prices = [
            dict(symbol=s, price="10", fresh=True, event_ms=at) for s in ("BTCUSDT", "ETHUSDT")
        ]
        row = service.snapshot(prices, at)
        evidence.sample(row, evidence.polls)
        assert row["quote_state"] == "observing" and not row["quote_fresh"]
        return row

    async def inspect_wait(delay):
        nonlocal now
        waits.append(delay)
        if len(waits) == 1:
            assert sample(20)["quote_source"] == IR
        elif len(waits) == 2:
            for second in (22, 24, 26):
                row = sample(second)
                backup = row["book"]
                assert backup["error"] == "nonadvancing_aud_book"
                assert backup["state"] == "retry" and not backup["fresh"]
                retained = backup["quote"]
                assert retained["event_ms"] == retained["received_ms"] == START + 17_000
                assert retained["bid"] == "1.499"
                assert row["quote_source"] is None and not row["quote_usable"]
                assert row["basis"] == ("last_trade" if trade_present else "unavailable")
        else:
            recovered = sample(28)
            assert recovered["quote_source"] == IR and recovered["book"]["recoveries"] == 1
            assert recovered["book"]["quote"]["event_ms"] == START + 27_000
            service.book.enabled = False
        now += delay * 1000

    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda request: next(replies)))
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: client)
    monkeypatch.setattr(independent_quote, "now_ms", lambda: now)
    monkeypatch.setattr(asyncio, "sleep", inspect_wait)
    asyncio.run(service.book.run())
    assert waits == [5, 5, 5]
    overlap = evidence.report()["overlap"]
    assert overlap["neither_fresh"] == overlap["longest_polls"] == 3
    assert overlap["trade_aligned_during_absence"] == (3 if trade_present else 0)
    assert overlap["first_return"] == {IR: 1}
