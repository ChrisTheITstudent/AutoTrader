"""Research-only quote estimates. There is no execution adapter or broker here."""

from dataclasses import dataclass, replace
from decimal import ROUND_CEILING
from decimal import Decimal as D
from typing import Any, Literal

from app.market_data.micro_models import BookQuote
from app.market_data.models import FeedError
from app.observer.prices import SYMBOLS
from app.paper.history import LimitDecision, Portfolio, Position
from app.paper.replay import BPS, ZERO, Balance, Costs, settlement
from app.paper.venue import Limit, Rules, positive
from app.risk.limits import Limits, observe
from app.risk.pricing import Capacity, Market, assess_buy, equity
from app.watch_replay.types import Frame

Row = dict[str, Any]
Side = Literal["buy", "sell"]
START = D("50.00")
STEPS = dict(zip(SYMBOLS, (D("0.00001"), D("0.0001")), strict=True))
# Illustrative filters only. The observation contains no exchange filter snapshot.
RULES = {
    s: Rules(s, D(".01"), D("1000000"), D(".01"), step, D("2"), step, D("5"), D("200"))
    for s, step in STEPS.items()
}


def money(n: D | None) -> str | None:
    return format(n, "f") if n is not None else None


def book(frame: Frame, symbol: str) -> BookQuote:
    q = frame.btc if symbol == SYMBOLS[0] else frame.eth
    if not q or symbol != q.symbol:
        raise ValueError("missing book")
    return q


def quotes(frame: Frame) -> Market:
    if frame.fx is None or frame.source is None:
        raise ValueError("missing quotes")
    levels = {}
    for symbol in SYMBOLS:
        if (frame.btc if symbol == SYMBOLS[0] else frame.eth) is None:
            continue
        q = book(frame, symbol)
        if D(q.bid) % RULES[symbol].tick or D(q.ask) % RULES[symbol].tick:
            continue
        levels[symbol] = dict(update_id=q.update_id, bids=[(q.bid, q.bid_quantity)],
                              asks=[(q.ask, q.ask_quantity)])
    return Market(levels, frame.fx, frame.source, D(".00001"))


@dataclass(frozen=True)
class Request:
    order: LimitDecision
    update: int
    why: str
    slot: int
    equity: D
    reserved: D = ZERO


class Ledger:
    """One isolated long-only ledger. Process at most one request per sample."""

    def __init__(self, costs: Costs) -> None:
        self.costs = costs
        self.port = Portfolio({s: Position() for s in SYMBOLS})
        self.limits = Limits()
        self.used: Capacity = {}
        self.sold: dict[str, int] = {}
        self.asset: str | None = None
        self.pending: Request | None = None
        self.entered = -1
        self.trades: list[Row] = []
        self.points: list[Row] = []
        self.worst = ZERO
        self.missing = 0

    def blocker(self) -> str | None:
        state = self.limits
        if state.stopped:
            return state.stop_reason
        if state.boundary_missing:
            return "missing midnight evidence"
        if state.suspended:
            return "daily loss suspension"
        return None

    def _mark(self, f: Frame, market: Market | None, emergency: bool) -> D | None:
        value = None
        if market is not None and not self.limits.stopped:
            try:
                value = equity(self.port, market, RULES, self.costs, self.used, self.sold)
            except FeedError:
                pass  # Never substitute basis, last price or a partial exit.
        self.limits = observe(self.limits, f.at_ms, value, emergency=emergency)
        if value is not None:
            self.worst = max(self.worst, 100 * (1 - value / self.limits.peak))
        return value

    def _approve(self, req: Request, market: Market) -> D:
        if self.limits.stopped or self.limits.blocked or self.limits.suspended:
            raise FeedError("purchase_blocked")
        test = assess_buy(self.port, market, RULES, self.costs, self.used, self.sold,
                          req.order, req.equity, self.limits.opening, self.limits.peak)
        if test["reasons"]:
            raise FeedError(", ".join(test["reasons"]))
        return D(test["debit"])

    def _submit(self, f: Frame, market: Market, symbol: str, why: str, value: D) -> None:
        q = book(f, symbol)
        buy = self.asset is None
        side: Side = "buy" if buy else "sell"
        # Five basis points of adverse movement, rounded inward to a valid tick.
        tick = RULES[symbol].tick
        limit = (D(q.ask)*D("1.0005") // tick)*tick if buy else (
            (D(q.bid)*D("0.9995") / tick).to_integral_value(rounding=ROUND_CEILING)
        )*tick

        def request(size: D) -> Request:
            order = LimitDecision(f"estimate-{f.slot}", symbol, side, format(size, 'f'),
                                  f.at_ms+1, Limit(format(limit, "f"), "FOK"))
            return Request(order, q.update_id, why, f.slot, value)

        if not buy:
            size = self.port.positions[symbol].quantity
            RULES[symbol].check(size, limit)
            self.pending = request(size)
            return

        unit = (limit * D(market.fx.ask) * (1+self.costs.taker_bps/BPS)
                * (1+self.costs.fx_bps/BPS))
        # Shrink the candidate only. Never change a risk threshold or round up to minimum.
        cap = min(D(10), value/5, self.port.cash_aud)
        step = STEPS[symbol]
        previous = ZERO
        cause = "below minimum size"
        for i in range(20, 0, -1):
            size = min(D(q.ask_quantity), D(q.bid_quantity), cap*i/20/unit) // step * step
            if not size or size*limit < RULES[symbol].minimum:
                break
            if size == previous:
                continue
            previous = size
            candidate = request(size)
            try:
                reserved = self._approve(candidate, market)
                if reserved > cap:  # Fees round up even when the nominal lot fits.
                    raise FeedError("purchase_budget")
            except FeedError as exc:
                cause = exc.reason
                continue
            self.pending = replace(candidate, reserved=reserved)
            return
        raise FeedError(cause)

    def _fill(self, req: Request, f: Frame, market: Market) -> None:
        order, costs, old = req.order, self.costs, self.port
        symbol = order.symbol
        q = book(f, symbol)
        arrival = order.decision_ms + costs.latency_ms
        if (f.slot != req.slot+1 or not arrival <= q.received_ms < f.at_ms <= arrival + 15000
                or q.update_id <= req.update):
            raise FeedError("no new quote after latency")
        buy = order.side == "buy"
        qty, limit = positive(order.quantity), positive(order.limit.price)
        price = positive(q.ask if buy else q.bid)
        if (price > limit if buy else price < limit):
            raise FeedError("outside limit")
        if qty > positive(q.ask_quantity if buy else q.bid_quantity):
            raise FeedError("insufficient quoted size")
        RULES[symbol].check(qty, price)
        if buy:
            self._approve(req, market)
        elif self.asset != symbol or qty != old.positions[symbol].quantity:
            raise ValueError("position mismatch")
        detail: Row = {}
        amount, fees, converted = settlement(
            qty*price, buy, market.fx, market.source, costs, self.used, detail
        )
        if buy and amount > req.reserved:
            raise FeedError("reservation_exceeded")
        change = -amount if buy else amount
        gain = ZERO if buy else amount-old.positions[symbol].basis_aud
        fill = Balance(old.cash_aud+change, qty if buy else ZERO, amount if buy else ZERO,
                       old.fees_aud+fees, old.realized_aud+gain)
        self.port = old.post(symbol, fill)
        key = (market.source, market.fx.event_ms, order.side)
        self.used[key] = self.used.get(key, ZERO)+converted
        if buy:
            self.entered = f.slot
        else:
            self.sold[symbol] = q.update_id
        self.asset = symbol if buy else None
        self.trades.append(dict(
            slot=f.slot, at_ms=f.at_ms, side=order.side, symbol=symbol, qty=order.quantity,
            price_usdt=money(price), fees_aud=money(fees), cash_change_aud=money(change),
            realised_aud=money(gain) if not buy else None, reason=req.why,
            reservation_aud=money(req.reserved),
            decision_slot=req.slot, limit_usdt=order.limit.price, fx_source=market.source,
            fx_aud=money(detail["fx_aud"]), fx_fee_aud=money(detail["fx_fee_aud"]),
            exchange_fee_usdt=money(detail["exchange_fee_usdt"]),
        ))

    def step(self, f: Frame, market: Market | None, target: str | None, why: str,
             emergency: bool) -> Row:
        req, self.pending = self.pending, None
        # An unrelated outage must not hide a loss or a new peak in a held asset.
        paired = f.complete and market is not None and len(market.books) == len(SYMBOLS)
        held = self.asset and market and self.asset in market.books
        valuation = market if paired or held else None
        value = self._mark(f, valuation, emergency)
        action = "hold" if self.asset else "wait"
        if self.limits.stopped:
            action, why = "stopped", self.limits.stop_reason or "stopped"
        elif not paired or market is None or value is None:
            reason = "unusable paired quotes" if not paired else "no verified liquidation quote"
            action, why = "gap", ", ".join(f.reasons) or reason
            if req:
                why += " - estimate expired"
        else:
            try:
                if req:
                    self._fill(req, f, market)
                    action, why = req.order.side, req.why
                    value = self._mark(f, market, False)
                elif target != self.asset:
                    symbol = self.asset or target
                    if symbol is None:
                        raise ValueError("missing target")
                    self._submit(f, market, symbol, why, value)
                    action = "request_sell" if self.asset else "request_buy"
            except FeedError as exc:
                action, why = "refused", exc.reason
        if value is None or not paired:
            self.missing += 1
        p = self.port
        reserved = self.pending.reserved if self.pending else ZERO
        assets: D | None = ZERO
        if self.asset:
            assets = value-p.cash_aud if value is not None else None
        row = dict(slot=f.slot, at_ms=f.at_ms, cash=money(p.cash_aud), equity=money(value),
                   available_aud=money(p.cash_aud-reserved), reserved_aud=money(reserved),
                   asset_aud=money(assets),
                   realised=money(p.realized_aud), fees=money(p.fees_aud), asset=self.asset,
                   qty=money(p.positions[self.asset].quantity if self.asset else ZERO),
                   action=action, reason=why, stop=self.blocker())
        self.points.append(row)
        return row

    def summary(self, full: bool, has_data: bool) -> Row:
        last = self.points[-1]["equity"] if self.points and has_data else None
        net = D(last)-START if last is not None and not self.pending else None
        sales = [t for t in self.trades if t["side"] == "sell"]
        return dict(
            net_aud=money(net), realised_aud=money(self.port.realized_aud),
            unrealised_aud=money(net-self.port.realized_aud if net is not None else None),
            fees_aud=money(self.port.fees_aud), closed=len(sales),
            wins=sum(D(t["realised_aud"]) > 0 for t in sales),
            drawdown_pct=money(self.worst.quantize(D(".0001"))) if has_data else None,
            comparable=full and net is not None and not self.missing and not self.blocker(),
            missing=self.missing, pending=self.pending is not None,
        )
