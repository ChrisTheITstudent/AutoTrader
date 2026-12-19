"""Fixed public Kraken spot endpoints; timestamped last trade, never a broker quote."""

import json
from decimal import Decimal, InvalidOperation
from typing import Any, Protocol

import httpx

from app.market_data.micro_models import identifier
from app.market_data.models import FeedError, decimal_text, integer
from app.market_data.reference_models import PAIRS, SECONDARY, PriceObservation
from app.market_data.source import now_ms


def verify_pair(symbol: str, payload: Any) -> None:
    if symbol not in PAIRS:
        raise FeedError("unsupported_reference_instrument")
    _, native, wsname, base = PAIRS[symbol]
    try:
        if payload["error"] != []:
            raise FeedError("secondary_provider_error", 60)
        data = payload["result"]
        if set(data) != {native}:
            raise FeedError("secondary_pair_mismatch")
        pair = data[native]
        if (
            pair["altname"] != native
            or pair["wsname"] != wsname
            or pair["base"] != base
            or pair["quote"] != "USDT"
            or pair["status"] != "online"
        ):
            raise FeedError("secondary_pair_mismatch")
    except (KeyError, TypeError, AttributeError) as exc:
        raise FeedError("invalid_secondary_pair") from exc


def parse_trades(symbol: str, payload: Any, received_ms: int) -> PriceObservation:
    try:
        base, native, _, _ = PAIRS[symbol]
        if payload["error"] != []:
            raise FeedError("secondary_provider_error", 60)
        result = payload["result"]
        if set(result) != {native, "last"}:
            raise FeedError("secondary_pair_mismatch")
        rows = result[native]
        if not isinstance(rows, list) or not 1 <= len(rows) <= 10:
            raise FeedError("invalid_secondary_trades")
        observations = []
        for row in rows:
            if not isinstance(row, list) or len(row) < 7:
                raise FeedError("invalid_secondary_trade")
            raw_time = row[2]
            if isinstance(raw_time, bool) or not isinstance(raw_time, (int, Decimal)):
                raise FeedError("invalid_secondary_time")
            seconds = Decimal(raw_time)
            if not seconds.is_finite() or not 0 <= seconds < Decimal("4102444800"):
                raise FeedError("invalid_secondary_time")
            traded = integer(int(seconds * 1000))
            if traded > received_ms + 5000:
                raise FeedError("future_secondary_trade")
            observations.append(
                PriceObservation(
                    SECONDARY,
                    symbol,
                    native,
                    base,
                    "USDT",
                    "trade",
                    identifier(row[6]),
                    traded,
                    received_ms,
                    decimal_text(row[0], positive=True),
                )
            )
        return max(observations, key=lambda item: (item.trade_ms, item.trade_id))
    except (KeyError, TypeError, AttributeError, ValueError, InvalidOperation) as exc:
        raise FeedError("invalid_secondary_payload") from exc


class SecondarySource(Protocol):
    async def discover(self, symbol: str) -> None: ...
    async def fetch(self, symbol: str) -> PriceObservation: ...


class KrakenPublicPriceSource:
    async def _get(self, path: str, params: dict[str, str | int]) -> Any:
        async with httpx.AsyncClient(
            base_url="https://api.kraken.com",
            timeout=10,
            follow_redirects=False,
        ) as client:
            reply = await client.get(path, params=params)
        if reply.status_code != 200:
            retry = reply.headers.get("Retry-After", "")
            minimum = 300 if reply.status_code in (403, 418, 451) else 60
            raise FeedError(
                "secondary_provider_http_error",
                max(minimum, int(retry) if retry.isdecimal() else 0),
            )
        try:
            return json.loads(reply.content, parse_float=Decimal)
        except ValueError as exc:
            raise FeedError("invalid_secondary_json") from exc

    async def discover(self, symbol: str) -> None:
        if symbol not in PAIRS:
            raise FeedError("unsupported_reference_instrument")
        verify_pair(symbol, await self._get("/0/public/AssetPairs", {"pair": PAIRS[symbol][1]}))

    async def fetch(self, symbol: str) -> PriceObservation:
        if symbol not in PAIRS:
            raise FeedError("unsupported_reference_instrument")
        data = await self._get("/0/public/Trades", {"pair": PAIRS[symbol][1], "count": 10})
        return parse_trades(symbol, data, now_ms())
