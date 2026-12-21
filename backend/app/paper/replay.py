"""Single-instrument offline replay with marketable fill-or-kill orders."""

import json
import math
import re
from dataclasses import asdict, dataclass
from decimal import ROUND_CEILING, ROUND_FLOOR, Context, Decimal, localcontext
from typing import Any, Literal

from app.market_data.aud_quote import AudQuote
from app.market_data.depth_models import TOP_LEVELS, levels
from app.market_data.micro_models import identifier
from app.market_data.models import FeedError, decimal_text
from app.market_data.reference_models import PAIRS
from app.paper.venue import Limit, Rules, positive

ZERO = Decimal(0)
UNIT = Decimal("0.00000001")
BPS = Decimal(10000)


@dataclass(frozen=True)
class Costs:
    """Scenario inputs, never exchange specifications."""

    latency_ms: int = 250
    taker_bps: int = 10
    fx_bps: int = 10
    minimum_usdt: str = "5"
    quantity_step: str = "0.00001"

    def __post_init__(self) -> None:
        for n in (self.latency_ms, self.taker_bps, self.fx_bps):
            if type(n) is not int or not 1 <= n <= 5000:
                raise ValueError("invalid scenario cost or latency")
        for value in (self.minimum_usdt, self.quantity_step):
            decimal_text(value, positive=True)


@dataclass(frozen=True)
class Intent:
    order_id: str
    side: Literal["buy", "sell"]
    quantity: str
    decision_ms: int
    decision_price_usdt: str


@dataclass(frozen=True)
class Balance:
    cash_aud: Decimal = Decimal("50.00")
    quantity: Decimal = ZERO
    basis_aud: Decimal = ZERO
    fees_aud: Decimal = ZERO
    realized_aud: Decimal = ZERO


@dataclass(frozen=True)
class Sample:
    intent: Intent
    book: dict[str, Any]
    fx: AudQuote
    fx_source: Literal["kraken_spot", "independent_reserve"]


@dataclass(frozen=True)
class Result:
    balance: Balance
    journal: tuple[str, ...]


def aligned(qty: Decimal, step: Decimal, other: Decimal) -> Decimal:
    scale = 10**18
    unit = math.lcm(int(step * scale), int(other * scale))
    return Decimal(int(qty * scale) // unit * unit) / scale


def settlement(
    gross: Decimal,
    buy: bool,
    fx: AudQuote,
    source: str,
    costs: Costs,
    used: dict[tuple[str, int, str], Decimal],
    log: dict[str, Any],
) -> tuple[Decimal, Decimal, Decimal]:
    sign = 1 if buy else -1
    rate = Decimal(fx.ask if buy else fx.bid)
    exchange_fee = (gross * costs.taker_bps / BPS).quantize(UNIT, rounding=ROUND_CEILING)
    conversion = gross + sign * exchange_fee
    key = (source, fx.event_ms, "buy" if buy else "sell")
    previously_used = used.get(key, ZERO)
    log["prior_fx_consumption_usdt"] = previously_used
    if conversion + previously_used > Decimal(fx.ask_qty if buy else fx.bid_qty):
        raise FeedError("insufficient_fx_depth")
    fx_fee = (conversion * rate * costs.fx_bps / BPS).quantize(UNIT, rounding=ROUND_CEILING)
    amount = (conversion * rate + sign * fx_fee).quantize(
        UNIT, rounding=ROUND_CEILING if buy else ROUND_FLOOR
    )
    fees = exchange_fee * rate + fx_fee
    log.update(
        fx_aud=rate,
        exchange_fee_usdt=exchange_fee,
        fx_fee_aud=fx_fee,
        candidate_cash_delta_aud=-sign * amount,
    )
    if amount <= 0 or conversion <= 0:
        raise FeedError("nonpositive_settlement")
    return amount, fees, conversion


def _settle(
    sample: Sample,
    symbol: str,
    costs: Costs,
    before: Balance,
    log: dict[str, Any],
    used: dict[tuple[str, int, str], Decimal],
    *,
    other_exposure: Decimal = ZERO,
    available_ms: int | None = None,
    limit: Limit | None = None,
    rules: Rules | None = None,
) -> Balance:
    order, book, fx = sample.intent, sample.book, sample.fx
    received = identifier(book["received_ms"])
    now = received if available_ms is None else identifier(available_ms)
    event = identifier(book["event_ms"])
    arrival = identifier(order.decision_ms) + costs.latency_ms
    log.update(arrival_ms=arrival, observed_delay_ms=now - order.decision_ms)
    if book["symbol"] != symbol or order.side not in ("buy", "sell"):
        raise FeedError("invalid_instrument_or_side")
    if not arrival <= event <= received <= now <= arrival + 15000:
        raise FeedError("outside_execution_window")
    if (
        sample.fx_source not in ("kraken_spot", "independent_reserve")
        or fx.event_ms > now
        or not fx.fresh(now)
    ):
        raise FeedError("unusable_fx")
    bids, asks = (
        [(Decimal(p), Decimal(q)) for p, q in levels(book[k], TOP_LEVELS, positive=True)]
        for k in ("bids", "asks")
    )
    if (
        len(bids) != TOP_LEVELS
        or len(asks) != TOP_LEVELS
        or bids != sorted(bids, reverse=True)
        or asks != sorted(asks)
        or bids[0][0] >= asks[0][0]
    ):
        raise FeedError("invalid_book")
    buy = order.side == "buy"
    qty = Decimal(decimal_text(order.quantity, positive=True))
    reference = Decimal(decimal_text(order.decision_price_usdt, positive=True))
    if qty % Decimal(costs.quantity_step):
        raise FeedError("quantity_step")
    if not buy and qty > before.quantity:
        raise FeedError("short_sale")
    ladder = asks if buy else bids
    if limit is not None:
        if rules is None or rules.symbol != symbol:
            raise FeedError("missing_venue_rules")
        cap = positive(limit.price)
        rules.check(qty, cap)
        if qty * cap < Decimal(costs.minimum_usdt):
            raise FeedError("minimum_notional")
        # An IOC must not turn an oversized or unfunded request into a valid order.
        if buy:
            reserve = (
                qty * cap * Decimal(fx.ask) * (1 + costs.taker_bps / BPS) * (1 + costs.fx_bps / BPS)
            )
            if max(
                before.basis_aud + reserve, (before.quantity + qty) * cap * Decimal(fx.ask)
            ) + other_exposure > min(before.cash_aud - reserve, Decimal("25")):
                raise FeedError("exposure_limit")
        eligible = ZERO
        for p, q in ladder:
            if (buy and p > cap) or (not buy and p < cap):
                break
            eligible += q
        if eligible < qty:
            if limit.policy in ("FOK", "REST"):
                raise FeedError("fok_unfilled")
            # Largest common multiple of both step sizes within available depth.
            executable = aligned(eligible, rules.step, Decimal(costs.quantity_step))
            if not executable:
                raise FeedError("ioc_unfilled")
            rules.check(executable, cap)
            qty = executable
        log["candidate_quantity"] = qty
    remaining, gross = qty, ZERO
    consumed = []
    for price, available in ladder:
        take = min(remaining, available)
        consumed.append((price, take))
        if limit is not None and limit.policy == "REST":
            price = positive(limit.price)
        gross += take * price
        remaining -= take
        if not remaining:
            break
    log["candidate_levels"] = consumed
    if remaining:
        raise FeedError("insufficient_depth")
    if rules is not None and (
        gross < rules.minimum or (rules.maximum is not None and gross > rules.maximum)
    ):
        raise FeedError("venue_notional")
    if gross < Decimal(costs.minimum_usdt):
        raise FeedError("minimum_notional")
    sign = 1 if buy else -1
    adverse = sign * (gross - qty * reference)
    log.update(
        gross_usdt=gross,
        vwap_usdt=gross / qty,
        spread_usdt=asks[0][0] - bids[0][0],
        impact_usdt=sign * (gross - ladder[0][0] * qty),
        shortfall_usdt=adverse,
    )
    if adverse * BPS > 100 * qty * reference:
        raise FeedError("excessive_slippage")
    amount, fees, conversion = settlement(gross, buy, fx, sample.fx_source, costs, used, log)
    key = (sample.fx_source, fx.event_ms, order.side)
    previously_used = used.get(key, ZERO)
    rate = Decimal(fx.ask if buy else fx.bid)
    cash = before.cash_aud - sign * amount
    position = before.quantity + sign * qty
    if cash < 0:
        raise FeedError("insufficient_cash")
    if buy:
        realized = before.realized_aud
        basis = before.basis_aud + amount
        exposure = max(basis, position * asks[0][0] * rate) + other_exposure
        log["candidate_exposure_aud"] = exposure
        if exposure > min(cash, Decimal("25")):
            raise FeedError("exposure_limit")
    else:
        released = (before.basis_aud * qty / before.quantity).quantize(UNIT, rounding=ROUND_FLOOR)
        realized = before.realized_aud + amount - released
        basis = before.basis_aud - released
    used[key] = previously_used + conversion
    return Balance(cash, position, basis, before.fees_aud + fees, realized)


def replay(symbol: str, samples: list[Sample], costs: Costs = Costs()) -> Result:
    """Replay sequential decisions. Each run starts a new isolated AUD 50 account."""
    if symbol not in PAIRS:
        raise ValueError("unsupported instrument")
    balance = Balance()
    journal: list[str] = []
    seen: set[str] = set()
    last_update = last_time = -1
    used: dict[tuple[str, int, str], Decimal] = {}
    with localcontext(Context(prec=160)):
        for sequence, sample in enumerate(samples, 1):
            order = sample.intent
            log: dict[str, Any] = dict(
                sequence=sequence,
                symbol=symbol,
                source="binance_spot",
                costs=asdict(costs),
                sample=asdict(sample),
                before=asdict(balance),
            )
            try:
                if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", order.order_id):
                    raise FeedError("invalid_id")
                if order.order_id in seen:
                    raise FeedError("duplicate_order")
                seen.add(order.order_id)
                update = identifier(sample.book["update_id"])
                now = identifier(sample.book["received_ms"])
                if update <= last_update or identifier(order.decision_ms) < last_time:
                    raise FeedError("out_of_order")
                last_time, last_update = max(now, order.decision_ms), update
                balance = _settle(sample, symbol, costs, balance, log, used)
                log["status"] = "filled"
            except FeedError as exc:
                log.update(status="rejected", reason=str(exc))
            except (KeyError, TypeError, ValueError):
                log.update(status="rejected", reason="malformed_sample")
            log["after"] = asdict(balance)
            journal.append(json.dumps(log, default=str, sort_keys=True, allow_nan=False))
    return Result(balance, tuple(journal))
