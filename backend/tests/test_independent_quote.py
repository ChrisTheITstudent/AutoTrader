import asyncio
import json
from dataclasses import replace
from decimal import Decimal

import httpx
import pytest

from app.config import Settings
from app.db import Base, make_engine
from app.market_data import independent_quote as book
from app.market_data.archive import capture, replay
from app.market_data.aud_quote import save_quote
from app.market_data.aud_reference import AudRate, AudReference, KrakenPublicAudSource
from app.market_data.aud_venues import IR, PAIR, VenueTrade
from app.market_data.micro_models import AggregateTrade
from app.market_data.micro_storage import save_micro
from app.market_data.models import FeedError

TS = 1800000000000
BID = dict(OrderType="LimitBid", Price=Decimal("1.540"), Volume=10)
ASK = dict(OrderType="LimitOffer", Price=Decimal("1.542"), Volume=12)
BOOK = dict(
    PrimaryCurrencyCode="Usdt",
    SecondaryCurrencyCode="Aud",
    CreatedTimestampUtc="2027-01-15T08:00:00.0001000Z",
    BuyOrders=[BID | {"Price": 1}, BID],
    SellOrders=[ASK | {"Price": 2}, ASK],
)
QUOTE = book.parse_book(BOOK, TS)
PRICES = [dict(symbol="BTCUSDT", price="10", event_ms=TS, fresh=True)]


@pytest.fixture
def service(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'test.db'}")
    Base.metadata.create_all(engine)
    ref = AudReference(engine, KrakenPublicAudSource(), True, True, True, book_enabled=True)
    ref.book.state = "observing"
    ref.book.quote = QUOTE
    try:
        yield ref
    finally:
        engine.dispose()


def test_opt_in_and_exact_price():
    assert not Settings().aud_book_enabled
    with pytest.raises(ValueError, match="AUD book"):
        Settings(aud_book_enabled=True)
    assert QUOTE.midpoint == Decimal("1.541")
    assert (QUOTE.bid_qty, QUOTE.ask_qty) == ("10", "12")


@pytest.mark.parametrize(
    "bad",
    [
        {"PrimaryCurrencyCode": "USD"},
        {"SecondaryCurrencyCode": "NZD"},
        {"BuyOrders": []},
        {"SellOrders": [BID]},
        {"BuyOrders": [BID | {"Volume": 0}]},
        {"SellOrders": [ASK | {"Price": 2}]},
        {"SellOrders": [ASK | {"Price": 1}]},
        {"CreatedTimestampUtc": "2027-01-15T07:59:44Z"},
        {"CreatedTimestampUtc": "2027-01-15T08:00:06Z"},
        {"CreatedTimestampUtc": "2027-01-15T08:00:00"},
    ],
)
def test_bad_book(bad):
    with pytest.raises(FeedError):
        book.parse_book(BOOK | bad, TS)


def test_priority_expiry_disconnect_recovery(service):
    ref = service
    ref.quotes.state = "observing"
    ref.quotes.quote = replace(QUOTE, event_ms=TS - 1, received_ms=TS - 1)
    assert ref.snapshot(PRICES, TS)["quote_source"] == "kraken_spot"
    out = ref.snapshot(PRICES, TS + 15000)
    assert out["quote_source"] == out["selected_source"] == IR
    assert out["quote_usable"] and not out["quote_fresh"]
    assert out["basis"] == "quote_midpoint"
    assert Decimal(out["symbols"][0]["indicative_aud"]) == Decimal("15.41")
    assert not ref.snapshot(PRICES, TS + 15001)["quote_usable"]
    ref.quotes.state = ref.book.state = "retry"
    assert not ref.snapshot(PRICES, TS)["fresh"]
    ref.quotes.state = "observing"
    assert ref.snapshot(PRICES, TS)["quote_source"] == "kraken_spot"


def test_no_self_confirmation(service):
    worker = service.venues[0]
    assert worker.source == IR
    worker.state = "observing"
    worker.trade = VenueTrade(
        IR, PAIR, "11111111-2222-3333-4444-555555555555", TS, TS, "1.541", "1"
    )
    assert service.snapshot(PRICES, TS)["basis"] == "quote_midpoint"
    service.quotes.state = "observing"
    service.quotes.quote = QUOTE
    assert service.snapshot(PRICES, TS)["basis"] == "last_trade"


@pytest.mark.parametrize("use_trade", [False, True])
def test_suppress_conflicting_quotes_and_trades(service, use_trade):
    if use_trade:
        service.state = "observing"
        service.rate = AudRate(1, TS, TS, "1.6")
    else:
        service.quotes.state = "observing"
        service.quotes.quote = replace(QUOTE, bid="1.60", ask="1.601")
    out = service.snapshot(PRICES, TS)
    assert out["basis"] == "disagreement"
    assert not out["quote_usable"] and out["quote_source"] is None
    assert not out["fresh"] and out["symbols"][0]["indicative_aud"] is None


def test_replay_preserves_independent_identity(service):
    engine = service.engine
    save_micro(
        engine, [AggregateTrade("BTCUSDT", 1, TS, "1", "1", False, 1, 1, TS, None, "rest")], []
    )
    save_quote(engine, QUOTE)
    save_quote(engine, QUOTE, IR)
    save_quote(engine, QUOTE, IR)
    rows = list(replay(capture(engine, "BTCUSDT", TS, TS + 5)))
    assert sorted(e["data"]["source"] for e in rows if e["kind"] == "aud_quote") == [
        IR,
        "kraken_spot",
    ]


def test_restarted_book_uses_first_receipt_within_its_own_source(service, monkeypatch):
    async def fetch(client, url):
        return BOOK

    monkeypatch.setattr(book, "fetch", fetch)
    monkeypatch.setattr(book, "now_ms", lambda: TS + 1)
    save_quote(service.engine, replace(QUOTE, ask_qty="99"))
    first = replace(QUOTE, received_ms=TS - 1000)
    save_quote(service.engine, first, IR)
    service.book.quote = None
    asyncio.run(service.book.poll(None))
    assert service.book.quote == first

    service.book.quote = None
    monkeypatch.setattr(book, "now_ms", lambda: TS + 14001)
    with pytest.raises(FeedError, match="book_expired_during_save"):
        asyncio.run(service.book.poll(None))
    assert service.book.quote is None


def test_restarted_book_rejects_conflicting_size(service, monkeypatch):
    async def fetch(client, url):
        return BOOK

    monkeypatch.setattr(book, "fetch", fetch)
    monkeypatch.setattr(book, "now_ms", lambda: TS + 1)
    save_quote(service.engine, replace(QUOTE, ask_qty="99"), IR)
    service.book.quote = None
    with pytest.raises(FeedError, match="conflicting_aud_quote"):
        asyncio.run(service.book.poll(None))
    assert service.book.quote is None


def test_poll_rejects_duplicate_or_regressing_book(service, monkeypatch):
    async def fetch(client, url):
        return BOOK

    monkeypatch.setattr(book, "fetch", fetch)
    monkeypatch.setattr(book, "now_ms", lambda: TS + 1)
    service.book.quote = None

    async def exercise():
        await service.book.poll(None)
        with pytest.raises(FeedError, match="nonadvancing"):
            await service.book.poll(None)
        assert service.book.quote.received_ms == TS + 1

    asyncio.run(exercise())


def test_closed_connection_waits_for_next_book_poll(service, monkeypatch):
    worker = service.book
    worker.quote = None
    opened, calls, waits = [], [], []
    original = httpx.AsyncClient

    def respond(request):
        calls.append(request)
        if len(calls) <= 2:
            raise httpx.RemoteProtocolError("server disconnected")
        return httpx.Response(200, content=json.dumps(BOOK, default=str))

    def make(**kwargs):
        assert kwargs["timeout"] == 8 and kwargs["follow_redirects"] is False
        assert kwargs.get("verify", True) is True
        assert kwargs["limits"] == httpx.Limits(
            max_connections=4, max_keepalive_connections=2, keepalive_expiry=45
        )
        client = original(**kwargs, transport=httpx.MockTransport(respond))
        opened.append(client)
        return client

    async def sleep(delay):
        waits.append(delay)
        assert len(calls) == len(waits)
        if len(waits) <= 2:
            assert worker.error == "RemoteProtocolError" and worker.quote is None
        else:
            assert worker.quote == QUOTE and worker.error is None
            worker.enabled = False

    monkeypatch.setattr(httpx, "AsyncClient", make)
    monkeypatch.setattr(book, "now_ms", lambda: TS)
    monkeypatch.setattr(asyncio, "sleep", sleep)
    asyncio.run(worker.run())
    assert len(opened) == 1 and opened[0].is_closed
    assert all(r.method == "GET" and str(r.url) == book.URL for r in calls)
    assert waits == [5, 10, 5]
    assert (worker.failures, worker.recoveries) == (2, 1)


def test_only_advancing_wide_books_keep_normal_cadence(service, monkeypatch):
    worker = service.book

    def snapshot(second, price):
        return BOOK | {
            "CreatedTimestampUtc": f"2027-01-15T08:00:0{second}.000Z",
            "SellOrders": [ASK | {"Price": Decimal(price)}],
        }

    responses = iter([
        snapshot(1, "1.55"), snapshot(2, "1.55"), snapshot(2, "1.55"),
        snapshot(1, "1.542"), snapshot(3, "1.54"), FeedError("rate_limit", 90),
        snapshot(4, "1.542"),
    ])
    waits = []

    async def fetch(client, url):
        item = next(responses)
        if isinstance(item, FeedError):
            raise item
        return item

    async def sleep(delay):
        waits.append(delay)
        status = service.snapshot(PRICES, TS + 4000)
        if len(waits) < 7:
            assert not status["quote_usable"] and worker.state == "retry"
            assert worker.quote == QUOTE
        else:
            assert status["quote_usable"] and worker.quote.event_ms == TS + 4000
            worker.enabled = False

    monkeypatch.setattr(book, "fetch", fetch)
    monkeypatch.setattr(book, "now_ms", lambda: TS + 4000)
    monkeypatch.setattr(book.asyncio, "sleep", sleep)
    asyncio.run(worker.run())
    assert waits == [5, 5, 5, 10, 20, 90, 5]
    assert (worker.failures, worker.wide_books, worker.recoveries) == (6, 2, 1)


def test_expired_wide_book_is_not_a_fresh_market_rejection():
    data = BOOK | {"SellOrders": [ASK | {"Price": Decimal("1.55")}]}
    with pytest.raises(FeedError) as failure:
        book.parse_book(data, TS + 15001)
    assert not isinstance(failure.value, book.WideQuote)
