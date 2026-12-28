"""Public spot market screen. Only the two existing controls can supply paper rules."""

import asyncio
import json
from contextlib import aclosing
from decimal import ROUND_CEILING, ROUND_FLOOR, Context, localcontext
from decimal import Decimal as D
from math import lcm
from typing import Any

from app.backtest.design import BASE, FX_TICK
from app.market_data.micro_models import BookQuote, identifier, parse_micro
from app.market_data.models import FeedError, integer
from app.market_data.source import BinancePublicSource, now_ms
from app.observer.prices import INTERVAL, SYMBOLS
from app.paper.replay import BPS, UNIT, settlement
from app.paper.venue import Rules, positive
from app.risk.pricing import SHOCK
from app.watch_replay.types import Frame

# No generic URL, user-supplied symbols, order adapter or model inputs.
CANDIDATES = ("SOLUSDT", "XRPUSDT", "BNBUSDT", "ADAUSDT")
TTL = 30 * 60 * 1000
Row = dict[str, Any]


def _filters(item: Row) -> Rules:
    symbol = item["symbol"]
    if (item["status"] != "TRADING" or item["isSpotTradingAllowed"] is not True
            or item["quoteAsset"] != "USDT" or item["baseAsset"] != symbol.removesuffix("USDT")
            or type(item["orderTypes"]) is not list or "LIMIT" not in item["orderTypes"]
            or type(item["filters"]) is not list):
        raise ValueError("unsupported instrument")
    if symbol in SYMBOLS:
        return Rules.parse(item)
    # The M3/M4 pair registry remains closed. Check the same subset locally for
    # the four extra comparison rows without registering a tradable instrument.
    if symbol not in CANDIDATES:
        raise ValueError("unexpected instrument")
    filters = {f["filterType"]: f for f in item["filters"]}
    if len(filters) != len(item["filters"]):
        raise ValueError("duplicate filter")
    price, lot = filters["PRICE_FILTER"], filters["LOT_SIZE"]
    minimum = max(positive(filters[k]["minNotional"])
                  for k in ("MIN_NOTIONAL", "NOTIONAL") if k in filters)
    maximum = positive(filters["NOTIONAL"]["maxNotional"]) if "NOTIONAL" in filters else None
    rules = Rules(
        symbol, positive(price["minPrice"]), positive(price["maxPrice"]),
        positive(price["tickSize"]), positive(lot["minQty"]), positive(lot["maxQty"]),
        positive(lot["stepSize"]), minimum, maximum,
    )
    if (rules.min_price > rules.max_price or rules.min_qty > rules.max_qty
            or maximum is not None and minimum > maximum):
        raise ValueError("inconsistent bounds")
    return rules


def _parse(data: Any, symbols: tuple[str, ...]) -> dict[str, Rules]:
    rows = data["symbols"]
    if type(rows) is not list or len(rows) > len(symbols):
        return {}
    result: dict[str, Rules] = {}
    for symbol in symbols:
        try:
            row, = [r for r in rows if isinstance(r, dict) and r.get("symbol") == symbol]
            result[symbol] = _filters(row)
        except (ValueError, LookupError, TypeError, FeedError):
            continue
    return result


def _step(step: D) -> D:
    scale = 10**18
    return D(lcm(int(step*scale), int(D(BASE.quantity_step)*scale))) / scale


def _estimate(frame: Frame, q: BookQuote, rule: Rules, row: Row) -> str:
    """Test an immediate round trip on a fresh AUD 50 scenario. Never a trade signal."""
    bid, ask = positive(q.bid), positive(q.ask)
    if bid >= ask or bid % rule.tick or ask % rule.tick:
        return "invalid_quote"
    bid_qty, ask_qty = positive(q.bid_quantity), positive(q.ask_quantity)
    row.update(bid=q.bid, ask=q.ask, spread_bps=format((ask-bid)*BPS/bid, ".4f"))
    fx, source = frame.fx, frame.source
    if (not fx or source not in ("kraken_spot", "independent_reserve")
            or not fx.fresh(frame.at_ms) or fx.event_ms > frame.at_ms
            or D(fx.bid) % FX_TICK or D(fx.ask) % FX_TICK):
        return "no_conversion"
    # Minimum whole lot that could still exit above the venue minimum
    # following the existing 1% price and conversion shocks.
    low = (bid*SHOCK // rule.tick)*rule.tick
    if not low:
        return "invalid_filters"
    step = _step(rule.step)
    floor = max(rule.minimum, D(BASE.minimum_usdt))
    size = max(rule.min_qty, floor/low)
    qty = (size/step).to_integral_value(rounding=ROUND_CEILING)*step
    for price in (ask, bid, low):
        rule.check(qty, price)
    if qty > min(bid_qty, ask_qty):
        return "insufficient_size"
    debit, _, _ = settlement(qty*ask, True, fx, source, BASE, {}, {})
    row.update(minimum_aud=format(debit, "f"))
    if debit > D("10"):
        return "not_affordable"
    proceeds, _, _ = settlement(qty*bid, False, fx, source, BASE, {}, {})
    stressed_fx = (D(fx.bid)*SHOCK // FX_TICK)*FX_TICK
    if not stressed_fx:
        return "no_conversion"
    # Match M4 liquidation: convert the stressed USDT proceeds once at the
    # reduced rate. A shocked price is not a fresh market quote.
    _, _, converted = settlement(qty*low, False, fx, source, BASE, {}, {})
    value = converted*stressed_fx
    charge = (value*BASE.fx_bps/BPS).quantize(UNIT, rounding=ROUND_CEILING)
    stressed = (value-charge).quantize(UNIT, rounding=ROUND_FLOOR)
    if debit-stressed > D("50.00")/200:
        return "loss_limit"
    row["cost_bps"] = format((debit-proceeds)*BPS/debit, ".4f")
    return "estimated"


class MarketWatch:
    """A bounded cache with independent public workers for controls and candidate data."""

    def __init__(self) -> None:
        self._source = BinancePublicSource()
        self._groups: dict[tuple[str, ...], tuple[int, dict[str, Rules]]] = {}
        self._books: dict[str, BookQuote] = {}
        self._highest: dict[str, int] = {}

    def _fresh(self, group: tuple[str, ...], at_ms: int) -> dict[str, Rules]:
        entry = self._groups.get(group)
        if not entry or type(at_ms) is not int or not 0 <= at_ms-entry[0] < TTL:
            return {}
        return entry[1].copy()

    def rules(self, at_ms: int) -> dict[str, Rules]:
        current = self._fresh(SYMBOLS, at_ms)
        return current if set(current) == set(SYMBOLS) else {}

    async def _discover(self, group: tuple[str, ...]) -> None:
        while True:
            delay: float = 60
            try:
                started = now_ms()
                response = await self._source._get("/api/v3/exchangeInfo", {
                    "symbols": json.dumps(group, separators=(",", ":"))
                })
                received = now_ms()
                # Receipt time governs the cache. Never keep an already stale
                # response or accept a provider clock well ahead of the host.
                if ("serverTime" in response
                        and not -5000 <= received-integer(response["serverTime"]) <= 60_000):
                    raise ValueError("invalid provider clock")
                current = _parse(response, group)
                if not 0 <= received-started <= 15_000 or not current:
                    raise ValueError("invalid discovery")
                self._groups[group] = (received, current)
                if len(current) == len(group):
                    delay = TTL/1000 - 60
            except Exception as error:
                # A rejected refresh invalidates prior data, even before normal expiry.
                self._groups.pop(group, None)
                if isinstance(error, FeedError):
                    delay = max(delay, error.retry_after)
            await asyncio.sleep(delay)

    async def _listen(self) -> None:
        streams = "/".join(f"{s.lower()}@bookTicker" for s in CANDIDATES)
        while True:
            delay: float = 60
            try:
                async with aclosing(self._source._messages(streams)) as messages:
                    async for raw in messages:
                        q = parse_micro(raw, CANDIDATES, now_ms())
                        if not isinstance(q, BookQuote):
                            raise FeedError("unexpected_stream")
                        if q.update_id <= self._highest.get(q.symbol, -1):
                            self._books.pop(q.symbol, None)
                            continue
                        self._highest[q.symbol] = q.update_id
                        self._books[q.symbol] = q
            except Exception as error:
                if isinstance(error, FeedError):
                    delay = max(delay, error.retry_after)
            finally:
                self._books.clear()
            await asyncio.sleep(delay)

    async def run(self) -> None:
        """Start only from the explicit forward session. No dependency on a browser."""
        try:
            async with asyncio.TaskGroup() as group:
                group.create_task(self._discover(SYMBOLS))
                group.create_task(self._discover(CANDIDATES))
                group.create_task(self._listen())
        finally:
            self._groups.clear()
            self._books.clear()

    def snapshot(self, frame: Frame) -> list[Row]:
        """Rank viable rows by baseline round-trip cost. Do not rank outages."""
        rules = {**self.rules(frame.at_ms), **self._fresh(CANDIDATES, frame.at_ms)}
        books = {**self._books, SYMBOLS[0]: frame.btc, SYMBOLS[1]: frame.eth}
        rows: list[Row] = []
        with localcontext(Context(prec=160)):
            for symbol in (*SYMBOLS, *CANDIDATES):
                row: Row = dict(symbol=symbol, state="no_quote", age_ms=None, bid=None, ask=None,
                                spread_bps=None, minimum_aud=None, cost_bps=None, rank=None)
                rows.append(row)
                q = books.get(symbol)
                if not q or q.symbol != symbol:
                    continue
                try:
                    identifier(q.update_id)
                    age = integer(frame.at_ms)-integer(q.received_ms)
                    row["age_ms"] = age if age >= 0 else None
                    if not 0 < age <= INTERVAL:
                        row["state"] = "stale"
                    elif symbol not in rules:
                        row["state"] = "no_filters"
                    else:
                        row["state"] = _estimate(frame, q, rules[symbol], row)
                except FeedError as error:
                    row["state"] = ("insufficient_fx_depth" if error.reason
                                    == "insufficient_fx_depth" else "invalid_quote")
                except (ArithmeticError, TypeError, ValueError):
                    row["state"] = "invalid_quote"
        ranked = sorted((r for r in rows if r["cost_bps"] is not None),
                        key=lambda r: D(r["cost_bps"]))
        for rank, row in enumerate(ranked, 1):
            previous = ranked[rank-2] if rank > 1 else None
            tied = previous and row["cost_bps"] == previous["cost_bps"]
            row["rank"] = previous["rank"] if previous and tied else rank
        return rows
