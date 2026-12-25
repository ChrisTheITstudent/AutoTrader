"""Independent offline purchase checks using an already validated, eligible snapshot."""

from collections.abc import Iterator
from dataclasses import dataclass, replace
from decimal import ROUND_CEILING, ROUND_FLOOR, Context, Decimal, localcontext
from math import lcm
from typing import Any

from app.market_data.aud_quote import AudQuote
from app.market_data.models import FeedError
from app.paper.history import LimitDecision, Portfolio, Position, Venue
from app.paper.replay import BPS, UNIT, ZERO, Costs, settlement
from app.paper.venue import Rules, positive

Capacity = dict[tuple[str, int, str], Decimal]
MAX_OUTCOMES = 4096
SHOCK = Decimal("0.99")
SLIPPAGE_FLOOR = Decimal("0.99")  # Existing M3 guard, independent of the extra stress.


@dataclass(frozen=True)
class Market:
    books: dict[str, dict[str, Any]]
    fx: AudQuote
    source: Venue
    fx_tick: Decimal

    def __post_init__(self) -> None:
        if self.source not in ("kraken_spot", "independent_reserve"):
            raise FeedError("unusable_fx")
        tick = self.fx_tick
        if (
            not isinstance(tick, Decimal)
            or not tick.is_finite()
            or not (Decimal("1e-18") <= tick <= Decimal("1e24"))
        ):
            raise FeedError("invalid_fx_tick")
        with localcontext(Context(prec=160)):
            if Decimal(self.fx.bid) % tick or Decimal(self.fx.ask) % tick:
                raise FeedError("invalid_fx_tick")


def _stress(price: Decimal, tick: Decimal) -> Decimal:
    return (price * SHOCK // tick) * tick


def _liquidation(
    positions: dict[str, Position],
    market: Market,
    rules: dict[str, Rules],
    costs: Costs,
    used: Capacity,
    sold: dict[str, int],
    stressed: bool,
    audit: dict[str, Any] | None = None,
) -> Decimal:
    """Walk the bids once per asset with one common, temporary FX allowance."""
    remaining = used.copy()
    proceeds = ZERO
    for symbol, position in positions.items():
        qty = position.quantity
        if not qty:
            continue
        if symbol not in market.books or symbol not in rules or rules[symbol].symbol != symbol:
            raise FeedError("missing_exit_evidence")
        book, venue = market.books[symbol], rules[symbol]
        if sold.get(symbol) == book["update_id"]:
            raise FeedError("awaiting_new_bid_depth")
        left, gross = qty, ZERO
        levels = book["bids"]
        best = positive(levels[0][0])
        if stressed:
            best = _stress(best, venue.tick)
        price = best
        for bid, available in levels:
            price = positive(bid)
            if stressed:
                price = _stress(price, venue.tick)
            take = min(left, positive(available))
            left -= take
            gross += take * price
            if not left:
                break
        if left:
            raise FeedError("insufficient_depth")
        venue.check(qty, price)
        if gross < max(venue.minimum, Decimal(costs.minimum_usdt)):
            raise FeedError("minimum_notional")
        if venue.maximum is not None and gross > venue.maximum:
            raise FeedError("venue_notional")
        if gross < qty * best * SLIPPAGE_FLOOR:
            raise FeedError("excessive_slippage")
        fx = market.fx
        detail: dict[str, Any] = {}
        amount, _, conversion = settlement(
            gross, False, fx, market.source, costs, remaining, detail
        )
        key = (market.source, fx.event_ms, "sell")
        remaining[key] = remaining.get(key, ZERO) + conversion
        if stressed:
            # Reprice the post-exchange USDT amount. Never haircut net AUD
            # or charge a second conversion fee on top of the first one.
            rate = _stress(Decimal(fx.bid), market.fx_tick)
            value = conversion * rate
            fee = (value * costs.fx_bps / BPS).quantize(UNIT, rounding=ROUND_CEILING)
            amount = (value - fee).quantize(UNIT, rounding=ROUND_FLOOR)
            if amount <= ZERO:
                raise FeedError("nonpositive_settlement")
            detail.update(fx_aud=rate, fx_fee_aud=fee, candidate_cash_delta_aud=amount)
        if audit is not None:
            audit[symbol] = dict(detail, gross_usdt=gross, update_id=book["update_id"])
        proceeds += amount
    return proceeds


def equity(
    portfolio: Portfolio,
    market: Market,
    rules: dict[str, Rules],
    costs: Costs,
    used: Capacity,
    sold: dict[str, int],
    *,
    stressed: bool = False,
) -> Decimal:
    with localcontext(Context(prec=160)):
        return portfolio.cash_aud + _liquidation(
            portfolio.positions, market, rules, costs, used, sold, stressed
        )


def _outcomes(order: LimitDecision, venue: Rules, costs: Costs) -> Iterator[Decimal]:
    """Full reservation first, then every smaller possible M3 IOC fill."""
    quantity, limit = positive(order.quantity), positive(order.limit.price)
    venue.check(quantity, limit)
    if quantity % Decimal(costs.quantity_step):
        raise FeedError("quantity_step")
    minimum = max(venue.minimum, Decimal(costs.minimum_usdt))
    if quantity * limit < minimum:
        raise FeedError("minimum_notional")
    yield quantity
    if order.limit.policy == "IOC":
        # Both steps come from the fixed-point parser (at most 18 decimals).
        scale = 10**18
        step = Decimal(lcm(int(venue.step * scale), int(Decimal(costs.quantity_step) * scale)))
        step /= scale
        first = max(venue.min_qty / step, minimum / (step * limit))
        first_lot = int(first.to_integral_value(rounding=ROUND_CEILING))
        lots = int(quantity // step)
        if lots - first_lot + 1 > MAX_OUTCOMES:
            raise FeedError("unbounded_partial_risk")
        for lot in range(first_lot, lots):
            yield step * lot


def assess_buy(
    portfolio: Portfolio,
    market: Market,
    rules: dict[str, Rules],
    costs: Costs,
    used: Capacity,
    sold: dict[str, int],
    order: LimitDecision,
    initial_equity: Decimal,
    opening: Decimal,
    peak: Decimal,
) -> dict[str, Any]:
    """Price the full request and bound every possible fill without posting anything."""
    symbol = order.symbol
    if order.side != "buy" or symbol not in portfolio.positions or symbol not in market.books:
        raise FeedError("invalid_instrument_or_side")
    if symbol not in rules or rules[symbol].symbol != symbol:
        raise FeedError("missing_venue_rules")
    if any(
        not isinstance(x, Decimal) or not x.is_finite() or x <= 0
        for x in (initial_equity, opening, peak)
    ):
        raise FeedError("missing_equity")
    with localcontext(Context(prec=160)):
        current = equity(portfolio, market, rules, costs, used, sold)
        allowance = (min(initial_equity, current) / 200).quantize(UNIT, rounding=ROUND_FLOOR)
        prior_exits: dict[str, Any] = {}
        before = _liquidation(
            portfolio.positions, market, rules, costs, used, sold, True, prior_exits
        )
        result: dict[str, Any] = dict(
            equity=current,
            allowance=allowance,
            stressed_before=before,
            prior_exits=prior_exits,
        )
        reasons: set[str] = set()
        limit, fx_ask = positive(order.limit.price), Decimal(market.fx.ask)
        prior = portfolio.positions[symbol]
        for n, qty in enumerate(_outcomes(order, rules[symbol], costs), 1):
            entry: dict[str, Any] = {}
            debit, _, _ = settlement(
                qty * limit, True, market.fx, market.source, costs, used, entry
            )
            cash = portfolio.cash_aud - debit
            positions = dict(portfolio.positions)
            positions[symbol] = replace(
                prior, quantity=prior.quantity + qty, basis_aud=prior.basis_aud + debit
            )
            exposure = ZERO
            for name, pos in positions.items():
                if pos.quantity:
                    ask = positive(market.books[name]["asks"][0][0])
                    if name == symbol:
                        ask = max(limit, ask)
                    exposure += max(pos.basis_aud, pos.quantity * ask * fx_ask)
            projected = cash + _liquidation(positions, market, rules, costs, used, sold, False)
            cap = min(Decimal(25), cash, min(projected, current) / 2)
            cap = cap.quantize(UNIT, rounding=ROUND_FLOOR)
            exits: dict[str, Any] = {}
            after = _liquidation(positions, market, rules, costs, used, sold, True, exits)
            stressed = cash + after
            if n == 1:
                result.update(
                    debit=debit,
                    exposure=exposure,
                    cap=cap,
                    projected_equity=projected,
                    exchange_fee_usdt=entry["exchange_fee_usdt"],
                    fx_fee_aud=entry["fx_fee_aud"],
                )
            if n == 1 or stressed < result["stressed_equity"]:
                result.update(
                    worst_quantity=qty,
                    worst_debit=debit,
                    stressed_after=after,
                    stressed_equity=stressed,
                    loss=max(ZERO, debit + before - after),
                    worst_entry=entry,
                    worst_exits=exits,
                )
            if n == 1 or cap - exposure < result["exposure_headroom"]:
                result.update(
                    exposure_headroom=cap - exposure,
                    limiting_quantity=qty,
                    limiting_exposure=exposure,
                    limiting_cap=cap,
                )
            result["outcomes"] = n
            if cash < ZERO:
                reasons.add("insufficient_cash")
            if exposure > cap:
                reasons.add("exposure_limit")
            if debit + before - after > allowance:
                reasons.add("loss_limit")
            if stressed <= opening * Decimal("0.98"):
                reasons.add("projected_daily_loss")
            if stressed <= peak * Decimal("0.90"):
                reasons.add("projected_drawdown")
        result["reasons"] = sorted(reasons)
        return result
