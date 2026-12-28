"""Cost sensitivity on verified M13 fills. No signal, funds transfer or order interface."""

from collections import deque
from dataclasses import dataclass, field, replace
from decimal import ROUND_CEILING, ROUND_FLOOR, Context, localcontext
from decimal import Decimal as D

from app.backtest.design import BASE, STRESS
from app.forward.inputs import Evidence, Row
from app.forward.markets import _step
from app.market_data.models import FeedError
from app.observer.prices import SYMBOLS
from app.paper.history import Position
from app.paper.replay import BPS, UNIT, ZERO, Costs, settlement
from app.paper.venue import Rules, positive
from app.risk.pricing import SHOCK, Capacity, Market, _liquidation
from app.watch_replay.comparison import ACCOUNTS
from app.watch_replay.ledger import START

# Illustrative fee sensitivities only. A passive order cannot assume a taker fill.
MAKER = 5
ALTERNATE = 8
HOUR = 3_600_000


def _number(value: D | None) -> float | None:
    return float(value) if value is not None else None


def _screen(ev: Evidence, symbol: str, market: Market | None, prices: tuple[Costs, ...]) -> Row:
    """Fresh AUD 50 sizing illustration using common depth and the original stress limits."""
    row: Row = dict(symbol=symbol, minimum_aud=None, taker_bps=None, maker_bps=None,
                    alternate_bps=None, retained_bps=None)
    if market is None:
        return row
    try:
        book, rule = market.books[symbol], ev.rules[symbol]
        ask, size = map(positive, book["asks"][0])
        bid, depth = map(positive, book["bids"][0])
        tick = rule.tick
        low = (bid*SHOCK // tick)*tick
        if low <= 0:
            return row
        step = _step(rule.step)
        minimum = max(rule.minimum, D(prices[0].minimum_usdt))
        lots = max(rule.min_qty, minimum/low)/step
        qty = lots.to_integral_value(rounding=ROUND_CEILING)*step
        if qty > min(depth, size):
            return row
        for price in (ask, bid, low):
            rule.check(qty, price)
        for name, costs in zip(("taker", "maker", "alternate"), prices, strict=True):
            debit, _, bought = settlement(qty*ask, True, market.fx, market.source, costs, {}, {})
            if name == "taker":
                stressed = _liquidation({symbol: Position(qty)}, market, ev.rules, costs,
                                        {}, {}, True)
                if debit > min(START/5, D(10)) or debit-stressed > START/200:
                    return row
                row["minimum_aud"] = float(debit)
            value, _, sold = settlement(qty*bid, False, market.fx, market.source, costs, {}, {})
            row[name+"_bps"] = float((debit-value)*BPS/debit)
            if name == "taker":
                # One interior cycle already funded in USDT. Wallet entry and terminal
                # conversion are charged separately in the matched history below.
                row["retained_bps"] = float((bought-sold)*BPS/bought)
    except FeedError:
        # For instance a larger post-fee sale can exhaust the bid conversion capacity.
        pass
    return row


def _convert(amount: D, buy: bool, market: Market, costs: Costs) -> tuple[D, D]:
    """Conversion only. The exchange component has already been deducted once."""
    fx = market.fx
    if amount > D(fx.ask_qty if buy else fx.bid_qty):
        raise FeedError("insufficient_fx_depth")
    value = amount*D(fx.ask if buy else fx.bid)
    fee = (value*costs.fx_bps/BPS).quantize(UNIT, rounding=ROUND_CEILING)
    net = ((value+fee).quantize(UNIT, rounding=ROUND_CEILING) if buy
           else (value-fee).quantize(UNIT, rounding=ROUND_FLOOR))
    if amount and net <= 0:
        raise FeedError("nonpositive_settlement")
    return net, fee


@dataclass
class _Scenario:
    costs: Costs
    retain: bool = False
    available: bool = True
    cash: D = START
    wallet: D = ZERO
    fees: D = ZERO
    reused: D = ZERO
    used: Capacity = field(default_factory=dict)
    sold: dict[str, int] = field(default_factory=dict)

    def accept(self, market: Market, symbol: str, buy: bool, gross: D) -> None:
        """Price only a matched M4 fill. An infeasible branch cannot skip a fill and resume."""
        if not self.available:
            return
        fx, source = market.fx, market.source
        self.used = {k: v for k, v in self.used.items() if k[0] != source or k[1] == fx.event_ms}
        key = (source, fx.event_ms, "buy" if buy else "sell")
        try:
            if self.retain:
                fee = (gross*self.costs.taker_bps/BPS).quantize(UNIT, rounding=ROUND_CEILING)
                self.fees += fee*D(fx.ask if buy else fx.bid)
                if buy:
                    funded = min(self.wallet, gross+fee)
                    self.wallet -= funded
                    self.reused += funded
                    conversion = gross+fee-funded
                    if conversion+self.used.get(key, ZERO) > D(fx.ask_qty):
                        raise FeedError("insufficient_fx_depth")
                    debit, charge = _convert(conversion, True, market, self.costs)
                    self.cash -= debit
                    self.fees += charge
                else:
                    self.wallet += gross-fee
                    conversion = ZERO
            else:
                amount, fees, conversion = settlement(
                    gross, buy, fx, source, self.costs, self.used, {}
                )
                self.cash += -amount if buy else amount
                self.fees += fees
            if self.cash < ZERO:
                raise FeedError("insufficient_cash")
            self.used[key] = self.used.get(key, ZERO)+conversion
            if not buy:
                self.sold[symbol] = market.books[symbol]["update_id"]
        except FeedError:
            self.available = False

    def mark(self, point: Row, market: Market | None,
             rules: dict[str, Rules]) -> tuple[float | None, float | None]:
        if not self.available or point["equity"] is None:
            return None, None
        asset = point["asset"]
        if not asset and not self.wallet:
            return float(self.cash-START), 0.0
        if market is None:
            return None, None
        audit: Row = {}
        try:
            exit_aud = ZERO
            if asset:
                exit_aud = _liquidation(
                    {asset: Position(D(point["qty"]))}, market, rules, self.costs,
                    self.used, self.sold, False, audit,
                )
            wallet_aud = ZERO
            if self.wallet:
                wallet_aud, _ = _convert(self.wallet, False, market, self.costs)
                # Count shared FX depth once and round a single combined exit.
                amount = self.wallet
                if asset:
                    amount += audit[asset]["gross_usdt"]-audit[asset]["exchange_fee_usdt"]
                exit_aud, _ = _convert(amount, False, market, self.costs)
            return float(self.cash+exit_aud-START), float(wallet_aud)
        except FeedError:
            return None, None


class CostsStudy:
    """Hold fill quantity, timing and execution price fixed across the fee illustrations."""

    def __init__(self, profile: str):
        costs = {"Baseline": BASE, "Stress": STRESS}[profile]
        self.prices = (costs, replace(costs, taker_bps=MAKER), replace(costs, taker_bps=ALTERNATE))
        self.paths = {k: (_Scenario(self.prices[1]), _Scenario(self.prices[2]),
                          _Scenario(costs, retain=True)) for k in ACCOUNTS}
        self.counts = dict.fromkeys(ACCOUNTS, 0)
        self._last = -1
        self._start: int | None = None
        self._recent: dict[str, deque[int]] = {k: deque() for k in ACCOUNTS}
        self._failed = False
        self._market: Market | None = None
        self._ev: Evidence | None = None
        self._points: dict[str, Row] = {}

    def step(self, ev: Evidence, result: Row, broken: bool) -> None:
        """Receive the original verified profile exactly once per journal tick."""
        if self._failed:
            raise ValueError("retired cost study")
        self._failed = True
        records = result["accounts"]
        if set(records) != set(ACCOUNTS) or ev.tick.slot <= self._last:
            raise ValueError("unexpected comparison history")
        now = ev.tick.at_ms
        if self._ev and self._ev.tick.at_ms >= now:
            raise ValueError("non-increasing comparison time")
        if broken or ev.market is None or self._last+1 != ev.tick.slot:
            self._start = None
        elif self._start is None:
            self._start = now
        self._last = ev.tick.slot
        self._ev = ev
        self._market = None if broken else ev.market
        with localcontext(Context(prec=160)):
            for key, record in records.items():
                point, trade = record["point"], record["trade"]
                if point["slot"] != self._last or point["at_ms"] != ev.tick.at_ms:
                    raise ValueError("unmatched account tick")
                self._points[key] = point.copy()
                recent = self._recent[key]
                while recent and recent[0] <= now-HOUR:
                    recent.popleft()
                if trade is None:
                    continue
                outcome = record["transition"]["outcome"]
                buy = trade["side"] == "buy"
                if (self._market is None or trade["slot"] != self._last
                        or trade["at_ms"] != now or trade["symbol"] not in SYMBOLS
                        or trade["side"] not in ("buy", "sell")
                        or buy != (self.counts[key] % 2 == 0)
                        or outcome["status"] != "filled" or trade["order_id"] != outcome["order_id"]
                        or D(trade["qty"]) != D(outcome["filled_quantity"])):
                    raise ValueError("unmatched cost comparison fill")
                gross = D(outcome["gross_usdt"])
                if (not gross.is_finite() or gross <= ZERO
                        or D(trade["cash_change_aud"]) != D(outcome["candidate_cash_delta_aud"])):
                    raise ValueError("invalid original settlement")
                recent.append(now)
                self.counts[key] += 1
                for path in self.paths[key]:
                    path.accept(self._market, trade["symbol"], buy, gross)
        self._failed = False

    def view(self) -> Row:
        if self._failed or self._ev is None:
            raise ValueError("no verified comparison")
        with localcontext(Context(prec=160)):
            rows = [_screen(self._ev, s, self._market, self.prices) for s in SYMBOLS]
            complete = self._start is not None and self._ev.tick.at_ms-self._start >= HOUR
            accounts = []
            for key, (maker, alt, wallet) in self.paths.items():
                p = self._points[key]
                net = D(p["equity"])-START if p["equity"] is not None else None
                marked = wallet.mark(p, self._market, self._ev.rules)
                accounts.append(dict(
                    id=key, fills=self.counts[key], closed=self.counts[key]//2,
                    fees_aud=float(p["fees"]), net_aud=_number(net),
                    fills_hour=len(self._recent[key]) if complete else None,
                    fees_per_fill_aud=(float(D(p["fees"])/self.counts[key])
                                       if self.counts[key] else None),
                    maker_fees_aud=float(maker.fees) if maker.available else None,
                    alternate_fees_aud=float(alt.fees) if alt.available else None,
                    maker_aud=maker.mark(p, self._market, self._ev.rules)[0],
                    alternate_aud=alt.mark(p, self._market, self._ev.rules)[0],
                    retained_aud=marked[0], exposure_aud=marked[1],
                    usdt=float(wallet.wallet) if wallet.available else None,
                    reused_usdt=float(wallet.reused) if wallet.available else None,
                    retained_fees_aud=float(wallet.fees) if wallet.available else None,
                ))
            return dict(taker_bps=self.prices[0].taker_bps, fx_bps=self.prices[0].fx_bps,
                        alternate_bps=ALTERNATE, maker_bps=MAKER, screen=rows, accounts=accounts)
