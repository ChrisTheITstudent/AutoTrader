import asyncio
import time
from collections.abc import Iterator
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy.engine import Engine

from app.config import Settings
from app.db import Base, make_engine
from app.market_data.archive import VENUE_FORMAT, capture, inspect, replay
from app.market_data.aud_quote import AudQuote
from app.market_data.aud_reference import AudRate, AudReference, KrakenPublicAudSource
from app.market_data.aud_venues import (
    BTC_BASE,
    BTCM,
    IR,
    PAIR,
    VenueTrade,
    VenueWorker,
    fetch,
    history,
    latest,
    save_trade,
    verify_market,
)
from app.market_data.micro_models import AggregateTrade
from app.market_data.micro_storage import save_micro
from app.market_data.models import FeedError

TS = 1800000000000
GUID = "11111111-2222-3333-4444-555555555555"
MARKET = {
    "marketId": "USDT-AUD",
    "baseAssetName": "USDT",
    "quoteAssetName": "AUD",
    "status": "Online",
}
ROW = {"id": "234", "price": "1.501", "timestamp": "2027-01-15T08:00:00.000000Z", "amount": "24"}
PRICES = [{"symbol": "BTCUSDT", "fresh": True, "event_ms": TS, "price": "10"}]


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    db = make_engine(f"sqlite:///{tmp_path / 'venue.db'}")
    Base.metadata.create_all(db)
    try:
        yield db
    finally:
        db.dispose()


def ir_payload() -> dict[str, Any]:
    return {
        "PrimaryCurrencyCode": "Usdt",
        "SecondaryCurrencyCode": "Aud",
        "Trades": [
            {
                "TradeGuid": GUID,
                "TradeTimestampUtc": "2027-01-15T08:00:00.0000999Z",
                "SecondaryCurrencyTradePrice": Decimal("1.50001"),
                "PrimaryCurrencyAmount": 2,
            }
        ],
    }


def test_direct_pair_and_native_ids() -> None:
    item = latest(IR, ir_payload(), TS)
    assert item == VenueTrade(IR, PAIR, GUID, TS, TS, "1.50001", "2")
    assert item.fresh(TS + 65000) and not item.fresh(TS + 65001)
    assert not replace(item, trade_ms=TS - 300001).fresh(TS)
    assert latest(BTCM, [ROW, dict(ROW, id="233")], TS).native_id == "234"
    assert not Settings().aud_venues_enabled
    with pytest.raises(ValueError):
        Settings(aud_venues_enabled=True, aud_reference_enabled=False)


@pytest.mark.parametrize(
    "field,value",
    [
        ("id", True),
        ("id", "-1"),
        ("id", "00"),
        ("timestamp", "2027-01-15T08:00:00"),
        ("timestamp", "2027-01-15T08:00:05.001Z"),
        ("amount", "0"),
        ("price", "Infinity"),
        ("price", "-1"),
        ("price", "1e9999999"),
    ],
)
def test_reject_invalid_samples(field: str, value: Any) -> None:
    with pytest.raises(FeedError):
        latest(BTCM, [{**ROW, field: value}], TS)


def test_reject_pair_confusion_and_inactive_instruments() -> None:
    verify_market([MARKET])
    for data in (
        [],
        [MARKET, MARKET],
        [dict(MARKET, status="Offline")],
        [dict(MARKET, quoteAssetName="USD")],
    ):
        with pytest.raises(FeedError):
            verify_market(data)
    for payload in (
        dict(ir_payload(), SecondaryCurrencyCode="USD"),
        dict(ir_payload(), Trades=[]),
        dict(ir_payload(), PrimaryCurrencyCode="USDC"),
    ):
        with pytest.raises(FeedError):
            latest(IR, payload, TS)
    with pytest.raises(FeedError):
        latest(BTCM, [ROW, dict(ROW, price="1.6")], TS)
    with pytest.raises(FeedError):
        VenueTrade(IR, PAIR, "123", TS, TS, "1", "2")


def test_selection_requires_independent_confirmation(engine: Engine) -> None:
    ref = AudReference(engine, KrakenPublicAudSource(), True, True, True)
    ir, btc, _, _ = ref.venues
    ir.state = btc.state = "observing"
    ir.trade = latest(IR, ir_payload(), TS)
    assert not ref.snapshot(PRICES, TS)["fresh"]
    btc.trade = latest(BTCM, [ROW], TS)
    assert not ref.snapshot(PRICES, TS)["fresh"]
    btc.until = time.monotonic() + 100
    info = ref.snapshot(PRICES, TS)
    assert info["basis"] == "last_trade" and info["selected_source"] == IR
    assert info["symbols"][0]["indicative_aud"] == "15.00010"
    assert info["rate"] is None and not info["trade_fresh"]
    btc.state = "retry"
    assert not ref.snapshot(PRICES, TS)["fresh"]
    ref.quotes.state = "observing"
    ref.quotes.quote = AudQuote(TS, TS, "1.500", "1.501", "1", "1")
    assert ref.snapshot(PRICES, TS)["selected_source"] == IR
    ref.state = "observing"
    ref.rate = AudRate(1, TS, TS, "1.5")
    assert ref.snapshot(PRICES, TS)["selected_source"] == "kraken_spot"
    ir.trade = replace(ir.trade, aud_per_usdt="1.6")
    conflict = ref.snapshot(PRICES, TS)
    assert conflict["basis"] == "disagreement" and conflict["selected_source"] is None
    assert conflict["symbols"][0]["indicative_aud"] is None
    assert conflict["conflict_detail"]["high"] == "independent_reserve/trade"
    assert conflict["conflict_detail"]["low"] == "kraken_spot/trade"
    ir.trade = replace(ir.trade, aud_per_usdt="1.51500001")
    assert ref.snapshot(PRICES, TS)["basis"] == "disagreement"
    ir.trade = replace(ir.trade, aud_per_usdt="1.515")
    recovered = ref.snapshot(PRICES, TS)
    assert recovered["fresh"] and recovered["conflict_detail"] is None
    ir.state = "retry"
    ref.rate = replace(ref.rate, trade_ms=TS - 300001)
    assert ref.snapshot(PRICES, TS)["basis"] == "quote_midpoint"
    assert not ref.snapshot(PRICES, TS + 15001)["fresh"]


def test_replay_and_immutable_native_ids(engine: Engine) -> None:
    trade = latest(IR, ir_payload(), TS + 100)
    save_trade(engine, trade)
    save_trade(engine, replace(trade, received_ms=TS + 200))
    save_trade(engine, latest(BTCM, [ROW], TS + 50))
    with pytest.raises(FeedError):
        save_trade(engine, replace(trade, aud_per_usdt="1.2"))
    assert history(engine, IR, 1)[0]["received_ms"] == TS + 100
    assert history(engine, BTCM, 1)[0]["native_id"] == "234"
    with pytest.raises(ValueError, match="No symbol"):
        capture(engine, "BTCUSDT", TS, TS + 201)
    save_micro(
        engine, [AggregateTrade("BTCUSDT", 1, TS, "1", "1", False, 1, 1, TS, None, "rest")], []
    )
    raw = capture(engine, "BTCUSDT", TS, TS + 201)
    assert inspect(raw)["format"] == VENUE_FORMAT
    assert len(list(replay(raw, through_ms=TS + 99))) == 2
    assert list(replay(raw))[-1]["data"]["native_id"] == GUID
    save_trade(engine, replace(trade, received_ms=TS + 604800001))
    assert not history(engine, IR, 1) and history(engine, BTCM, 1)


@pytest.mark.parametrize("code", [301, 429, 451, 200])
def test_http_limits(code: int) -> None:
    async def exercise() -> None:
        def response(request: httpx.Request) -> httpx.Response:
            return httpx.Response(code, headers={"Retry-After": "370"}, content=b"x" * 262145)

        async with httpx.AsyncClient(transport=httpx.MockTransport(response)) as client:
            with pytest.raises(FeedError) as exc:
                await fetch(client, BTC_BASE)
            if code != 200:
                assert exc.value.retry_after == 370
            else:
                assert exc.value.reason == "oversized_aud_response"

    asyncio.run(exercise())


def test_poll_and_regression(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.market_data.aud_venues.now_ms", lambda: TS)
    worker = VenueWorker(engine, BTCM)
    rows = iter([[MARKET], [ROW], [dict(ROW, id="233")]])

    async def exercise() -> None:
        def respond(request: httpx.Request) -> httpx.Response:
            assert request.method == "GET" and request.url.host == "api.btcmarkets.net"
            return httpx.Response(200, json=next(rows))

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            await worker.poll(client)
            with pytest.raises(FeedError, match="regressed"):
                await worker.poll(client)

    asyncio.run(exercise())
    assert len(history(engine, BTCM, 10)) == 1


def test_coinjar_ids_are_venue_scoped(engine: Engine) -> None:
    from app.market_data.aud_venues import CJ, verify_coinjar

    product = {
        "id": "USDT-AUD",
        "name": "USDT/AUD",
        "base_currency": {"iso_code": "USDT"},
        "counter_currency": {"iso_code": "AUD"},
    }
    verify_coinjar(product)
    with pytest.raises(FeedError):
        verify_coinjar(dict(product, counter_currency={"iso_code": "USD"}))
    raw = {"tid": 234, "price": "1.503", "timestamp": ROW["timestamp"], "size": "0.05"}
    with pytest.raises(FeedError):
        latest(CJ, [dict(raw, tid=True)], TS)
    sample = latest(CJ, [raw], TS)
    save_trade(engine, sample)
    save_trade(engine, latest(BTCM, [ROW], TS))
    assert history(engine, CJ, 1)[0]["native_id"] == history(engine, BTCM, 1)[0]["native_id"]
    assert history(engine, CJ, 1)[0]["aud_per_usdt"] == "1.503"
    ref = AudReference(engine, KrakenPublicAudSource(), True, False, True)
    _, btc, cj, _ = ref.venues
    for worker in (btc, cj):
        worker.state = "observing"
        worker.until = time.monotonic() + 10
    cj.trade = sample
    btc.trade = latest(BTCM, [ROW], TS - 1)
    btc.trade = replace(btc.trade, trade_ms=TS - 1)
    assert ref.snapshot(PRICES, TS)["selected_source"] == CJ
    cj.until = 0
    assert not ref.snapshot(PRICES, TS)["fresh"]


def test_json_small_decimals_do_not_expand_unbounded_values() -> None:
    from app.market_data.models import numeric_text

    assert numeric_text(Decimal("1e-8")) == "0.00000001"
    for value in ("1e-19", "1e9000000", "-1e-8", "NaN", "0e-1000000"):
        with pytest.raises(FeedError):
            numeric_text(Decimal(value))


def test_provider_failure_does_not_reuse_stale_samples(engine: Engine) -> None:
    ref = AudReference(engine, KrakenPublicAudSource(), True, True, True)
    ir, btc, _, _ = ref.venues
    ref.quotes.state = "observing"
    ref.quotes.quote = AudQuote(TS, TS, "1.5", "1.501", "10", "20")
    btc.until = time.monotonic() + 60
    btc.state = ir.state = "observing"
    ir.trade = latest(IR, ir_payload(), TS)
    btc.trade = latest(BTCM, [ROW], TS)
    assert ref.snapshot(PRICES, TS)["basis"] == "last_trade"
    ir.state = "retry"
    assert ref.snapshot(PRICES, TS)["selected_source"] == BTCM
    btc.trade = replace(btc.trade, trade_ms=TS - 300001)
    assert ref.snapshot(PRICES, TS)["basis"] == "quote_midpoint"
    assert not ref.snapshot(PRICES, TS + 15001)["fresh"]


def test_http_date_retry_respects_provider_and_minimum(monkeypatch):
    from app.market_data.aud_venues import retry_seconds

    monkeypatch.setattr(time, "time", lambda: 1800000000.1)
    assert retry_seconds("Fri, 15 Jan 2027 08:07:00 GMT", 60) == 420
    assert retry_seconds("Fri, 15 Jan 2027 07:00:00 GMT", 60) == 60
    assert retry_seconds("invalid", 300) == 300
    assert retry_seconds(" 640 ", 300) == 640


def test_venue_failure_then_recovery_is_isolated(engine, monkeypatch):
    worker = VenueWorker(engine, BTCM)
    other = VenueWorker(engine, IR)
    other.state = "observing"
    waits = []

    async def poll(client):
        if not waits:
            raise FeedError("unavailable", 370)

    async def sleep(delay):
        waits.append(delay)
        assert other.state == "observing" and other.failures == 0
        if len(waits) == 1:
            assert worker.state == "retry" and worker.available(TS) is None
        else:
            assert worker.state == "observing" and worker.error is None
            raise asyncio.CancelledError()

    monkeypatch.setattr(worker, "poll", poll)
    monkeypatch.setattr(asyncio, "sleep", sleep)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(worker.run())
    assert waits == [370, 30]
    assert worker.failures == worker.recoveries == 1


def test_repeated_aud_failover_and_recovery(engine: Engine) -> None:
    """One synthetic day of minute snapshots. Rotate through every fallback venue."""
    ref = AudReference(engine, KrakenPublicAudSource(), True, True, True, book_enabled=True)
    ir, *others = ref.venues
    deadline = time.monotonic() + 300
    for cycle in range(180):
        first = ref.venues[cycle % len(ref.venues)]
        second = others[0] if first is ir else ir
        phases = (
            "normal",
            "fallback",
            "uncorroborated",
            "conflict",
            "agreement",
            "midpoint",
            "stale",
            "restored",
        )
        for step, phase in enumerate(phases):
            index = cycle * len(phases) + step
            now = TS + index * 60000
            prices = [PRICES[0] | {"event_ms": now}]
            ref.state = "observing" if phase in ("normal", "restored") else "retry"
            if ref.state == "observing":
                ref.rate = AudRate(index + 1, now, now, "1.5")
            ref.book.state = "observing" if phase == "midpoint" else "retry"
            if phase == "midpoint":
                ref.book.quote = AudQuote(now, now, "1.499", "1.501", "1", "1")
            for worker in ref.venues:
                worker.state = "retry"
            for offset, worker in enumerate((first, second)):
                worker.until = deadline
                worker.state = "observing"
                if phase in ("uncorroborated", "midpoint", "stale") and offset:
                    worker.state = "retry"
                stamp_ms = now - offset - (300001 if phase in ("midpoint", "stale") else 0)
                native = (
                    f"11111111-2222-3333-4444-{index + 1:012x}" if worker is ir else str(index + 1)
                )
                price = "1.53" if phase == "conflict" and offset else "1.5"
                worker.trade = VenueTrade(worker.source, PAIR, native, stamp_ms, now, price, "1")

            result = ref.snapshot(prices, now)
            if phase in ("uncorroborated", "conflict", "stale"):
                assert result["basis"] == ("disagreement" if phase == "conflict" else "unavailable")
                assert result["selected_source"] is None
                assert result["symbols"][0]["indicative_aud"] is None
            else:
                assert result["basis"] == (
                    "quote_midpoint" if phase == "midpoint" else "last_trade"
                )
                expected = {"normal": "kraken_spot", "midpoint": IR, "restored": "kraken_spot"}.get(
                    phase, first.source
                )
                assert result["selected_source"] == expected
                assert Decimal(result["symbols"][0]["indicative_aud"]) == Decimal("15")


def test_okx_trade_93640_blocks_until_expiry(engine: Engine) -> None:
    """Reproduce the observed 100.419226 bps conflict with rolling fresh inputs."""
    ref = AudReference(engine, KrakenPublicAudSource(), True, True, True, book_enabled=True)
    trade_ms = 1797929059579
    okx = next(v for v in ref.venues if v.source == "okx_spot")
    okx.state = ref.state = ref.quotes.state = ref.book.state = "observing"
    okx.until = time.monotonic() + 60
    for age in (202000, 300000, 300001):
        now = trade_ms + age
        okx.trade = VenueTrade(okx.source, PAIR, "93640", trade_ms, now, "1.554", "19.305")
        ref.rate = AudRate(age, now, now, "1.5388")
        ref.quotes.quote = AudQuote(now, now, "1.5385", "1.5386", "1", "1")
        ref.book.quote = AudQuote(now, now, "1.53899", "1.53900", "1", "1")
        result = ref.snapshot([PRICES[0] | {"event_ms": now}], now)
        if age <= 300000:
            assert result["conflict_key"] == "low=kraken_spot/quote,high=okx_spot/trade"
            assert result["conflict_detail"]["range_bps"] == "100.419226"
            assert not result["quote_usable"] and result["selected_source"] is None
            assert result["symbols"][0]["indicative_aud"] is None
        else:
            assert result["basis"] == "last_trade" and result["quote_usable"]
            assert result["selected_source"] == "kraken_spot"


def test_two_backup_trades_disagree_even_when_each_is_near_kraken(engine: Engine) -> None:
    """Observed native trade pair, with fresh receipts and rolling corroborating quotes."""
    ref = AudReference(engine, KrakenPublicAudSource(), True, True, True, book_enabled=True)
    okx = next(v for v in ref.venues if v.source == "okx_spot")
    btc = next(v for v in ref.venues if v.source == BTCM)
    okx.state = btc.state = ref.state = ref.quotes.state = ref.book.state = "observing"
    okx.until = btc.until = time.monotonic() + 60
    low, center, high = Decimal("1.5295"), Decimal("1.5391"), Decimal("1.5515")
    assert (center - low) * 100 < low and (high - center) * 100 < center
    for age in (38768, 298769, 300000, 300001, 300771):
        now = 1798008518879 + age
        okx.trade = VenueTrade(okx.source, PAIR, "93662", 1798008518879, now, "1.5515", "728.3274")
        btc.trade = VenueTrade(
            BTCM, PAIR, "7010123343", 1798008553531, now, "1.5295", "95.59785046"
        )
        ref.rate = AudRate(age, now, now, "1.5391")
        ref.quotes.quote = AudQuote(now, now, "1.5392", "1.5395", "20", "65")
        ref.book.quote = AudQuote(now, now, "1.53772", "1.54078", "28", "115")
        result = ref.snapshot([PRICES[0] | {"event_ms": now}], now)
        if age <= 300000:
            assert result["basis"] == "disagreement"
            assert result["conflict_key"] == "low=btc_markets/trade,high=okx_spot/trade"
            assert result["conflict_detail"]["range_bps"] == "143.837856"
            assert result["selected_source"] is None and not result["quote_usable"]
            assert result["symbols"][0]["indicative_aud"] is None
        else:
            assert result["basis"] == "last_trade" and result["selected_source"] == "kraken_spot"
            assert result["quote_usable"]


def test_stream_receipt_expires_until_same_trade_is_reconfirmed(engine: Engine) -> None:
    """Reproduce the observed REST timeout without treating an open socket as a new receipt."""
    ref = AudReference(engine, KrakenPublicAudSource(), True, True, True, book_enabled=True)
    ref.state = "reconnecting"
    ref.stream_state = ref.quotes.state = "observing"
    event, received = 1798015542640, 1798015542771
    ref.highest = ref.stream_rate = AudRate(4934591, event, received, "1.5382")
    ref.quotes.quote = AudQuote(1798015597762, 1798015597889, "1.5383", "1.5384", "8985", "61")
    for age in (65000, 65001, 65695, 67701):
        result = ref.snapshot([], received + age)
        assert result["trade_fresh"] is (age == 65000)
        assert result["basis"] == ("last_trade" if age == 65000 else "quote_midpoint")
    ref.rate = AudRate(4934591, event, 1798015610778, "1.538200")
    ref.state = "observing"
    result = ref.snapshot([], 1798015612466)
    assert result["basis"] == "last_trade" and result["trade_transport"] == "rest"
    ref.rate = replace(ref.rate, received_ms=event + 300001)
    assert ref.snapshot([], event + 300001)["trade_fresh"] is False
