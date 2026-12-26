"""Fixed synthetic entry hypotheses. No order, sizing or risk override interface."""

import re
from dataclasses import asdict
from decimal import ROUND_FLOOR, Context, Decimal, localcontext
from itertools import pairwise
from typing import Any, Final

from app.backtest.design import BASE, STRESS
from app.influences.registry import MAX_AGE_MS, MAX_TIME, SYMBOLS, definition
from app.market_data.aud_quote import AudQuote
from app.market_data.aud_reference import FX_SOURCE
from app.market_data.models import SOURCE, FeedError
from app.paper.replay import BPS, Costs, settlement

RULES: Final = ("momentum", "reversion")
KEYS: Final = ("last_price", "mid_price", "spread_bps", "return_bps", "vwap_3")
_TICK = Decimal("0.01")
_ALLOWANCE = Decimal("0.02")
_LOT = Decimal("0.060")
Row = dict[str, Any]


def _check_row(row: Row, key: str, symbol: str, at_ms: int) -> None:
    spec = definition(key, 1)
    if (
        type(row) is not dict
        or set(row) != {"key", "symbol", "version", "stage", "unit", "at_ms",
                        "refs", "value", "reason"}
        or row["key"] != key or row["symbol"] != symbol or row["stage"] != "observing"
        or type(row["version"]) is not int or row["version"] != spec.version
        or row["unit"] != spec.unit or type(row["at_ms"]) is not int or row["at_ms"] != at_ms
        or type(row["refs"]) is not list or len(row["refs"]) > spec.count
    ):
        raise ValueError("unexpected strategy input")

    refs = row["refs"]
    for ref in refs:
        if (
            type(ref) is not dict
            or set(ref) != {"source", "kind", "id", "event_ms", "available_ms", "sha256"}
            or ref["source"] != SOURCE or ref["kind"] != spec.stream
            or type(ref["id"]) is not int or ref["id"] < 0 or type(ref["sha256"]) is not str
            or not re.fullmatch("[a-f0-9]{64}", ref["sha256"])
            or type(ref["event_ms"]) is not int or type(ref["available_ms"]) is not int
            or not 0 <= ref["event_ms"] <= ref["available_ms"] < at_ms
        ):
            raise ValueError("invalid or future strategy evidence")
    value = row["value"]
    if value is None:
        if row["reason"] not in ("missing", "insufficient_history", "stale", "trade_gap",
                                 "invalid_clock", "invalid_data", "insufficient_depth"):
            raise ValueError("unexplained missing observation")
        return
    if (
        row["reason"] is not None or len(refs) != spec.count
        or any(at_ms - r["event_ms"] > MAX_AGE_MS for r in refs)
        or any(b["id"] != a["id"] + 1 or b["event_ms"] < a["event_ms"]
               for a, b in pairwise(refs))
        or type(value) is not str or not re.fullmatch(r"-?[0-9]{1,24}(\.[0-9]{1,18})?", value)
        or Decimal(value) <= (-BPS if key == "return_bps" else 0)
    ):
        raise ValueError("invalid strategy measurement")


def _estimate(last: Decimal, forecast: Decimal, stamp: int, costs: Costs) -> Row:
    # The invented tape has a constant, known FX spread. Use that assumption
    # for both legs, never a later quote, balance, venue decision or fill.
    fx = AudQuote(stamp, stamp, "1.499", "1.500", "100", "100")
    ask = forecast.quantize(_TICK, rounding=ROUND_FLOOR)
    entry, exit_price = last + _ALLOWANCE, ask - _TICK - _ALLOWANCE
    buy: Row = {}
    sell: Row = {}
    debit, _, _ = settlement(entry * _LOT, True, fx, FX_SOURCE, costs, {}, buy)
    proceeds, _, _ = settlement(exit_price * _LOT, False, fx, FX_SOURCE, costs, {}, sell)
    edge = proceeds - debit
    return dict(
        action="enter" if edge > 0 else "abstain",
        reason="positive_edge" if edge > 0 else "costs_exceed_move",
        edge_aud=format(edge, "f"), forecast_ask_usdt=str(ask),
        entry_usdt=str(entry), exit_usdt=str(exit_price),
        debit_aud=str(debit), proceeds_aud=str(proceeds),
        fx_bid=fx.bid, fx_ask=fx.ask,
        entry_exchange_fee_usdt=str(buy["exchange_fee_usdt"]),
        entry_fx_fee_aud=str(buy["fx_fee_aud"]),
        exit_exchange_fee_usdt=str(sell["exchange_fee_usdt"]),
        exit_fx_fee_aud=str(sell["fx_fee_aud"]),
    )


def evaluate(
    rule: str, symbol: str, at_ms: int, rows: tuple[Row, ...], costs: Costs,
) -> Row:
    """Consume the five selected rows of a regenerated M5 sample, in KEYS order."""
    if (
        type(rule) is not str or rule not in RULES
        or type(symbol) is not str or symbol not in SYMBOLS
        or type(at_ms) is not int or not 0 <= at_ms <= MAX_TIME
        or type(rows) is not tuple or len(rows) != len(KEYS)
        or type(costs) is not Costs or costs not in (BASE, STRESS)
    ):
        raise ValueError("unknown synthetic strategy or scenario")
    for key, row in zip(KEYS, rows, strict=True):
        _check_row(row, key, symbol, at_ms)

    result: Row = dict(
        rule=rule, version=1, symbol=symbol, at_ms=at_ms, costs=asdict(costs),
        quantity=str(_LOT), spread_usdt=str(_TICK), adverse_per_leg_usdt=str(_ALLOWANCE),
        action="abstain", edge_aud=None, available=False,
    )
    for row in rows:
        if row["value"] is None:
            return dict(result, reason=row["reason"])
    trade, book, spread, change, average = (row["refs"] for row in rows)
    if trade != average[-1:] or change != average[-2:] or book != spread:
        raise ValueError("inconsistent strategy windows")

    with localcontext(Context(prec=160)):
        last, mid, width, move, vwap = (Decimal(row["value"]) for row in rows)
        if (
            trade[0]["event_ms"] != book[0]["event_ms"]
            or last % _TICK or last != mid + _TICK / 2
            or width != (_TICK * BPS / mid).quantize(Decimal("1e-12"))
        ):
            return dict(result, reason="inconsistent_market")
        result["available"] = True
        if rule == "momentum" and move > 0 and last > vwap:
            forecast = last * (1 + move / BPS)
        elif rule == "reversion" and move < 0 and last < vwap:
            forecast = vwap
        else:
            return dict(result, reason="no_setup")
        try:
            return {**result, **_estimate(last, forecast, trade[0]["event_ms"], costs)}
        except FeedError as exc:
            return dict(result, available=False, reason=exc.reason)
