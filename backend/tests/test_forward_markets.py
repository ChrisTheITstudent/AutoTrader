"""Public screening uses only invented metadata and prices in development tests."""

import asyncio
import json
from dataclasses import replace
from decimal import Decimal as D

import pytest

from app.forward import markets
from app.forward.markets import CANDIDATES, TTL, MarketWatch, Row, _parse
from app.market_data.aud_quote import AudQuote
from app.market_data.micro_models import BookQuote
from app.market_data.models import FeedError
from app.market_data.reference_models import PAIRS
from app.observer.prices import SYMBOLS
from app.watch_replay.types import Frame

NOW = 1_800_000_000_000
BTC, ETH = SYMBOLS
SOL, XRP, BNB, ADA = CANDIDATES


def instrument(symbol: str) -> Row:
    return dict(
        symbol=symbol, baseAsset=symbol.removesuffix("USDT"), quoteAsset="USDT",
        status="TRADING", orderTypes=["LIMIT"], isSpotTradingAllowed=True,
        filters=[
            dict(filterType="PRICE_FILTER", minPrice="0.01", maxPrice="100000", tickSize="0.01"),
            dict(filterType="LOT_SIZE", minQty="0.0001", maxQty="1000", stepSize="0.0001"),
            dict(filterType="NOTIONAL", minNotional="5", maxNotional="100000"),
        ],
    )


def frame() -> Frame:
    return Frame(
        0, NOW, quote(BTC), quote(ETH), AudQuote(NOW-150, NOW-100, "1.499", "1.500", "100", "100"),
        "kraken_spot",
    )


def quote(symbol: str) -> BookQuote:
    return BookQuote(symbol, 12, "99.95", "1", "100", "1", NOW-100)


def watch() -> MarketWatch:
    w = MarketWatch()
    for group in (SYMBOLS, CANDIDATES):
        rows = [instrument(s) for s in group]
        w._groups[group] = (NOW-500, _parse({"symbols": rows}, group))
    w._books.update({s: quote(s) for s in CANDIDATES})
    return w


def snapshot(w: MarketWatch, obs: Frame | None = None) -> dict[str, Row]:
    result = w.snapshot(obs or frame())
    assert len(result) == 6 and set(s["symbol"] for s in result) == {*SYMBOLS, *CANDIDATES}
    return {s["symbol"]: s for s in result}


def test_fresh_costs_rerank_after_new_quotes_without_extending_risk_registry():
    w = watch()
    w._books[SOL] = replace(quote(SOL), bid="99.99")
    first = snapshot(w)
    assert first[SOL]["rank"] == 1 and first[SOL]["state"] == "estimated"
    assert first[BTC]["rank"] == first[ETH]["rank"] == 2
    assert D(first[SOL]["cost_bps"]) < D(first[BTC]["cost_bps"])
    assert D(first[SOL]["spread_bps"]) < D(first[SOL]["cost_bps"])
    # 0.0506 is the minimum valid lot for a stressed exit at 98.99.
    assert first[SOL]["minimum_aud"] == "7.60518759"
    w._books[SOL] = replace(quote(SOL), bid="99.90", update_id=13)
    assert snapshot(w)[SOL]["rank"] == 6
    assert first[SOL]["rank"] == 1 and set(PAIRS) == set(SYMBOLS)
    assert set(w.rules(NOW)) == set(SYMBOLS)
    w.rules(NOW).clear()
    assert set(w.rules(NOW)) == set(SYMBOLS)


@pytest.mark.parametrize("bad", [
    dict(status="HALT"), dict(quoteAsset="USD"), dict(isSpotTradingAllowed=1),
    dict(baseAsset="WRONG"), dict(orderTypes=["MARKET"]), dict(filters=[]),
    dict(filters=[*instrument(BTC)["filters"], instrument(BTC)["filters"][0]]),
])
def test_refuse_malformed_metadata_and_preserve_sibling_observations(bad):
    for group in (SYMBOLS, CANDIDATES):
        first, second = group[:2]
        broken = instrument(first) | bad
        valid = instrument(second)
        assert set(_parse(dict(symbols=[broken, valid]), group)) == {second}
        assert _parse(dict(symbols=[valid, valid]), group) == {}


def test_filters_expire_and_any_missing_control_prevents_rules():
    w = watch()
    assert not w.rules(NOW-501) and not w.rules(NOW-500+TTL)
    assert w.rules(NOW-500+TTL-1)
    w._groups[SYMBOLS][1].pop(BTC)
    assert w.rules(NOW) == {}
    rows = snapshot(w)
    assert rows[ETH]["state"] == "no_filters" and rows[SOL]["state"] == "estimated"
    del w._groups[CANDIDATES]
    assert all(r["rank"] is None for r in snapshot(w).values())


@pytest.mark.parametrize("fields, state", [
    (dict(received_ms=NOW+1), "stale"), (dict(received_ms=NOW), "stale"),
    (dict(received_ms=NOW-2001), "stale"), (dict(ask="99.95"), "invalid_quote"),
    (dict(ask="100.001"), "invalid_quote"), (dict(bid="NaN"), "invalid_quote"),
    (dict(bid_quantity="0.001"), "insufficient_size"),
    (dict(ask_quantity="0.001"), "insufficient_size"), (dict(bid="98"), "loss_limit"),
])
def test_bad_candidate_cannot_rank_or_change_controls(fields, state):
    w = watch()
    w._books[SOL] = replace(quote(SOL), **fields)
    rows = snapshot(w)
    assert rows[SOL]["state"] == state and rows[SOL]["rank"] is None
    assert rows[SOL]["cost_bps"] is None and rows[BTC]["rank"] == 1


def test_conversion_outages_high_minimum_and_disjoint_books():
    w = watch()
    f = frame()
    assert f.fx
    for fx in [None, replace(f.fx, event_ms=NOW+1),
               replace(f.fx, event_ms=NOW-15001, received_ms=NOW-15001),
               replace(f.fx, bid_qty="1"), replace(f.fx, ask_qty="1")]:
        assert all(r["rank"] is None for r in snapshot(w, replace(f, fx=fx)).values())
    _, instruments = w._groups[CANDIDATES]
    instruments[SOL] = replace(instruments[SOL], minimum=D("10"))
    rows = snapshot(w, replace(f, btc=None))
    assert rows[SOL]["state"] == "not_affordable" and D(rows[SOL]["minimum_aud"]) > 10
    assert rows[BTC]["state"] == "no_quote" and rows[XRP]["state"] == "estimated"


def test_public_worker_separation_and_shutdown(monkeypatch):
    async def exercise():
        w = MarketWatch()
        ready = asyncio.Event()
        done = asyncio.Event()
        calls = []
        streams = []
        monkeypatch.setattr(markets, "now_ms", lambda: NOW-100)

        async def discover(path, params):
            assert path == "/api/v3/exchangeInfo"
            requested = tuple(json.loads(params["symbols"]))
            calls.append(requested)
            return {"symbols": [instrument(s) for s in requested]}

        async def messages(names):
            streams.append(names)
            for update in (3, 3):
                yield {"stream": "solusdt@bookTicker",
                       "data": dict(u=update, s=SOL, b="99.99", B="1", a="100", A="1")}
            ready.set()
            await done.wait()

        monkeypatch.setattr(w._source, "_messages", messages)
        monkeypatch.setattr(w._source, "_get", discover)
        task = asyncio.create_task(w.run())
        await asyncio.wait_for(ready.wait(), 2)
        assert set(calls) == {CANDIDATES, SYMBOLS}
        assert streams == ["/".join(f"{s.lower()}@bookTicker" for s in CANDIDATES)]
        assert snapshot(w)[SOL]["rank"] is None  # Duplicate cannot refresh the quote.
        assert set(w.rules(NOW)) == set(SYMBOLS)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert w.rules(NOW) == {} and not w._books

    asyncio.run(exercise())


def test_missing_or_rate_limited_provider_retires_metadata(monkeypatch):
    w = watch()

    async def failing(*args):
        raise FeedError("provider_rate_or_access_limit", 370)

    async def delay(seconds):
        assert seconds == 370
        raise asyncio.CancelledError

    monkeypatch.setattr(w._source, "_get", failing)
    monkeypatch.setattr(asyncio, "sleep", delay)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(w._discover(CANDIDATES))
    assert set(w.rules(NOW)) == set(SYMBOLS)
    assert snapshot(w)[SOL]["state"] == "no_filters"


@pytest.mark.parametrize("clock", [NOW+5001, NOW-60_001, True])
def test_stale_or_invalid_metadata_cannot_reauthorise_controls(monkeypatch, clock):
    w = watch()
    monkeypatch.setattr(markets, "now_ms", lambda: NOW)

    async def discovery(*args):
        return {"symbols": [instrument(s) for s in SYMBOLS], "serverTime": clock}

    async def delay(seconds):
        assert seconds == 60
        raise asyncio.CancelledError

    monkeypatch.setattr(w._source, "_get", discovery)
    monkeypatch.setattr(asyncio, "sleep", delay)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(w._discover(SYMBOLS))
    assert w.rules(NOW) == {}
    assert snapshot(w)[SOL]["state"] == "estimated"
