import asyncio
from dataclasses import asdict, replace
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

import pytest

from app.config import Settings
from app.db import Base, make_engine, recent_events
from app.market_data.kraken_reference import KrakenPublicPriceSource, parse_trades, verify_pair
from app.market_data.models import FeedError
from app.market_data.reference_feed import RedundantReferenceFeed
from app.market_data.reference_models import PAIRS, PriceObservation, ReferencePolicy
from app.market_data.reference_storage import reference_history, save_reference
from app.market_data.source import now_ms

TS = 1_800_000_000_000


def observation(
    source: Literal["binance_spot", "kraken_spot"],
    ts: int = TS,
    price: str = "100.00000001",
    symbol: str = "BTCUSDT",
    trade_id: int = 5,
) -> PriceObservation:
    base, native, _, _ = PAIRS[symbol]
    return PriceObservation(
        source,
        symbol,
        symbol if source == "binance_spot" else native,
        base,
        "USDT",
        "aggregate_trade" if source == "binance_spot" else "trade",
        trade_id,
        ts,
        ts,
        price,
    )


def metadata(symbol: str) -> dict[str, Any]:
    _, native, wsname, base = PAIRS[symbol]
    return {
        "error": [],
        "result": {
            native: {
                "altname": native,
                "wsname": wsname,
                "base": base,
                "quote": "USDT",
                "status": "online",
            }
        },
    }


@pytest.mark.parametrize("symbol", ["BTCUSDT", "ETHUSDT"])
def test_verified_pair_and_native_trade_identity(symbol: str) -> None:
    verify_pair(symbol, metadata(symbol))
    native = PAIRS[symbol][1]
    data = {
        "error": [],
        "result": {
            native: [
                ["100.00000001", "1", Decimal(TS) / 1000, "b", "m", "", 5],
                ["99", "1", Decimal(TS - 2000) / 1000, "s", "m", "", 4],
            ],
            "last": "cursor",
        },
    }
    assert parse_trades(symbol, data, TS) == observation("kraken_spot", symbol=symbol)


@pytest.mark.parametrize(
    "field,value",
    [
        ("quote", "USD"),
        ("base", "XETH"),
        ("wsname", "XBT/USD"),
        ("status", "cancel_only"),
        ("altname", "XBTUSD"),
    ],
)
def test_metadata_rejects_incompatible_instrument(field: str, value: str) -> None:
    data = metadata("BTCUSDT")
    data["result"]["XBTUSDT"][field] = value
    with pytest.raises(FeedError, match="secondary_pair_mismatch"):
        verify_pair("BTCUSDT", data)


def test_wrong_pair_and_future_trade_rejected() -> None:
    data = {"error": [], "result": {"ETHUSDT": [], "last": "cursor"}}
    with pytest.raises(FeedError, match="secondary_pair_mismatch"):
        parse_trades("BTCUSDT", data, TS)
    data = {
        "error": [],
        "result": {
            "XBTUSDT": [
                ["100", "1", Decimal(TS + 6000) / 1000, "b", "m", "", 5],
            ],
            "last": "cursor",
        },
    }
    with pytest.raises(FeedError, match="future_secondary_trade"):
        parse_trades("BTCUSDT", data, TS)


def test_startup_no_unqualified_backup() -> None:
    policy = ReferencePolicy("BTCUSDT", 15_000, 100)
    result = policy.evaluate(TS, None, observation("kraken_spot"))
    assert result.state == "unavailable" and result.selected is None
    result = policy.evaluate(TS, observation("binance_spot"), observation("kraken_spot"))
    assert result.state == "primary" and result.selected is not None
    assert result.selected.source == "binance_spot"


def test_failover_bounded_recovery_and_failback() -> None:
    policy = ReferencePolicy("BTCUSDT", 15_000, 100)
    p, s = observation("binance_spot"), observation("kraken_spot")
    assert policy.evaluate(TS, p, s).state == "primary"
    fallback = policy.evaluate(TS + 2000, None, s)
    assert fallback.state == "fallback" and fallback.selected == s
    recovery = policy.evaluate(TS + 4000, observation("binance_spot", TS + 4000), s)
    assert recovery.state == "fallback"
    recovered = policy.evaluate(
        TS + 9000, observation("binance_spot", TS + 9000), observation("kraken_spot", TS + 9000)
    )
    assert recovered.state == "primary"
    assert recovered.selected is not None and recovered.selected.source == "binance_spot"
    assert policy.evaluate(TS + 130_000, None, observation("kraken_spot", TS + 130_000)).state == (
        "unavailable"
    )


def test_disagreement_blocks_both_and_revokes_old_agreement() -> None:
    policy = ReferencePolicy("BTCUSDT", 15_000, 100)
    p, s = observation("binance_spot"), observation("kraken_spot")
    policy.evaluate(TS, p, s)
    bad = observation("kraken_spot", TS + 1000, "102")
    decision = policy.evaluate(TS + 1000, p, bad)
    assert decision.state == "disagreement" and decision.selected is None
    assert policy.last_agreement_ms is None
    assert policy.evaluate(TS + 2000, None, s).selected is None


def test_secondary_drift_and_receipt_expiry() -> None:
    policy = ReferencePolicy("BTCUSDT", 15_000, 100)
    p, s = observation("binance_spot"), observation("kraken_spot")
    policy.evaluate(TS, p, s)
    drift = observation("kraken_spot", TS + 1000, "102")
    assert policy.evaluate(TS + 1000, None, drift).selected is None
    assert policy.evaluate(TS + 16_000, None, s).selected is None
    assert policy.evaluate(TS + 31_000, None, replace(s, received_ms=TS + 31_000)).selected is None


def test_no_cross_symbol_or_unaligned_agreement() -> None:
    policy = ReferencePolicy("BTCUSDT", 15_000, 100)
    p = observation("binance_spot")
    policy.evaluate(TS, p, observation("kraken_spot", symbol="ETHUSDT"))
    assert policy.last_agreement_ms is None
    policy.evaluate(TS, p, replace(observation("kraken_spot", TS - 20_000), received_ms=TS))
    assert policy.last_agreement_ms is None


def test_reference_history_is_source_separate_and_deduplicated(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'ref.db'}")
    Base.metadata.create_all(engine)
    now = now_ms()
    old = replace(observation("kraken_spot", now - 8 * 24 * 3_600_000), received_ms=now)
    assert save_reference(engine, old) == 1
    rate = observation("kraken_spot", now)
    save_reference(engine, rate)
    save_reference(engine, rate)
    stored = reference_history(engine, "BTCUSDT", 10)
    assert len(stored) == 1 and stored[0]["venue_symbol"] == "XBTUSDT"
    assert stored[0]["price"] == "100.00000001"
    with pytest.raises(FeedError):
        save_reference(engine, observation("binance_spot", now))
    engine.dispose()


class FakePrimary:
    def __init__(self, price: PriceObservation) -> None:
        self.price = price
        self.online = True

    def snapshot(self, timestamp: int | None = None) -> dict[str, Any]:
        return {
            "symbols": [
                {
                    "symbol": self.price.symbol,
                    "trade_fresh": self.online,
                    "trade": {**asdict(self.price), "origin": "websocket"},
                }
            ]
        }


def test_coordinator_audits_and_never_publishes_expired_selection(tmp_path: Path) -> None:
    async def run() -> None:
        engine = make_engine(f"sqlite:///{tmp_path / 'ref.db'}")
        Base.metadata.create_all(engine)
        p = FakePrimary(observation("binance_spot"))
        feed = RedundantReferenceFeed(
            engine, p, KrakenPublicPriceSource(), ("BTCUSDT",), True, 15, 100
        )
        worker = feed.workers["BTCUSDT"]
        worker.metadata_until = float("inf")
        worker.observation, worker.state = observation("kraken_spot"), "observing"
        await feed.step(TS)
        assert feed.snapshot(TS)["symbols"][0]["state"] == "primary"
        p.online = False
        assert not feed.snapshot(TS + 100)["reference_available"]
        await feed.step(TS + 1000)
        result = feed.snapshot(TS + 1000)
        assert result["symbols"][0]["selected"]["source"] == "kraken_spot"
        assert result["execution_data_available_from_fallback"] is False
        assert result["fallback_entries_this_run"] == 1
        assert not feed.snapshot(TS + 4000)["reference_available"]
        assert recent_events(engine, 1)[0]["details"]["to"] == "fallback"
        engine.dispose()

    asyncio.run(run())


def test_config_supplies_only_opt_in() -> None:
    with pytest.raises(ValueError, match="requires primary microstructure"):
        Settings(redundant_reference_enabled=True, micro_data_enabled=False)
    with pytest.raises(ValueError):
        Settings(reference_max_deviation_bps=101)
