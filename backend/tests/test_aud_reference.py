from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from app.config import Settings
from app.db import Base, make_engine
from app.market_data.aud_reference import (
    AudRate,
    AudReference,
    KrakenPublicAudSource,
    parse_aud_reference,
    recent_rates,
    save_rate,
)
from app.market_data.models import FeedError
from app.market_data.source import now_ms


def raw(now: int) -> dict[str, Any]:
    return {
        "error": [],
        "result": {"USDTAUD": [
            ["1.50000001", "1", Decimal(now - 1000) / 1000, "b", "m", "", 44],
            ["1.50000002", "1", Decimal(now) / 1000, "b", "m", "", 45],
        ], "last": "ignored"},
    }


def test_aud_exact_and_timestamp() -> None:
    now = now_ms()
    assert parse_aud_reference(raw(now), now) == AudRate(45, now, now, "1.50000002")


@pytest.mark.parametrize("index,value", [
    (0, "NaN"), (0, "-1"), (2, True), (2, Decimal("NaN")),
    (2, Decimal("4102444800")), (6, -1),
])
def test_invalid_aud_payload(index: int, value: Any) -> None:
    now = now_ms()
    payload = raw(now)
    payload["result"]["USDTAUD"][0][index] = value
    with pytest.raises(FeedError):
        parse_aud_reference(payload, now)


@pytest.mark.parametrize("trade", [0, 1])
@pytest.mark.parametrize("field", [0, 2])
@pytest.mark.parametrize("reverse", [False, True])
def test_reject_conflicting_trade_anywhere_in_rest_batch(
    trade: int, field: int, reverse: bool
) -> None:
    now = now_ms()
    payload = raw(now)
    rows = payload["result"]["USDTAUD"]
    duplicate = rows[trade].copy()
    duplicate[field] = "1.51" if field == 0 else duplicate[field] - Decimal("0.001")
    rows.append(duplicate)
    if reverse:
        rows.reverse()
    with pytest.raises(FeedError, match="conflicting_kraken_trade"):
        parse_aud_reference(payload, now)


def test_rest_batch_identical_trade_preserves_first_decimal_text() -> None:
    now = now_ms()
    payload = raw(now)
    rows = payload["result"]["USDTAUD"]
    rows.append(["1.500000020", *rows[1][1:]])
    assert parse_aud_reference(payload, now) == AudRate(45, now, now, "1.50000002")


def test_provider_error_no_conversion() -> None:
    with pytest.raises(FeedError, match="aud_provider_error"):
        parse_aud_reference({"error": ["provider error"]}, now_ms())


def test_indicative_mark_only_if_both_prices_fresh(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'aud.db'}")
    Base.metadata.create_all(engine)
    now = now_ms()
    service = AudReference(engine, KrakenPublicAudSource(), True)
    service.rate = AudRate(1, now, now, "1.50000001")
    service.state = "observing"
    prices = [
        {"symbol": "BTCUSDT", "price": "123.00000001", "event_ms": now, "fresh": True},
        {"symbol": "ETHUSDT", "price": "100", "event_ms": now, "fresh": False},
        {"symbol": "BTCUSDC", "price": "123", "event_ms": now, "fresh": True},
    ]
    rates = service.snapshot(prices, now)
    assert rates["fresh"]
    assert Decimal(rates["symbols"][0]["indicative_aud"]) == (
        Decimal("123.00000001") * Decimal("1.50000001")
    )
    assert rates["symbols"][1]["indicative_aud"] is None
    assert rates["symbols"][2]["indicative_aud"] is None
    assert service.snapshot(prices, now + 70_000)["symbols"][0]["indicative_aud"] is None
    service.rate = AudRate(1, now - 310_000, now, "1.50000001")
    assert not service.snapshot(prices, now)["fresh"]
    service.state = "reconnecting"
    assert not service.snapshot(prices, now)["fresh"]
    engine.dispose()


def test_reference_history_retention_dedup(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'aud.db'}")
    Base.metadata.create_all(engine)
    now = now_ms()
    save_rate(engine, AudRate(1, now - 8 * 24 * 3_600_000, now, "1.4"))
    rate = AudRate(2, now, now, "1.50000001")
    save_rate(engine, rate)
    save_rate(engine, rate)
    rows = recent_rates(engine, 20)
    assert len(rows) == 1 and rows[0]["aud_per_usdt"] == "1.50000001"
    engine.dispose()


def test_reference_requires_primary() -> None:
    with pytest.raises(ValueError, match="requires market data"):
        Settings(aud_reference_enabled=True, market_data_enabled=False)
