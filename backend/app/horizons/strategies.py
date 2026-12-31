"""Independent hypothetical accounts driven only by verified Horizon Lab events.

Strategy state lives in the reader. It cannot select a target for a writer account.
"""

from collections import deque
from dataclasses import replace
from decimal import ROUND_CEILING
from decimal import Decimal as D

from app.backtest.design import BASE, STRESS
from app.forward.accounts import Account
from app.forward.inputs import Evidence, Row
from app.horizons.entry import BUFFER_BPS, Candidate, Entries
from app.horizons.learning import HORIZONS, Study
from app.paper.history import TTL
from app.paper.replay import BPS, UNIT, ZERO, Costs
from app.risk.engine import _mark
from app.risk.pricing import Market
from app.watch_replay.ledger import START, Ledger, money
from app.watch_replay.research import Quotes
from app.watch_replay.types import Frame

NAMES = {
    "bottom": "Bottom Reversal",
    "peak": "Peak Exit",
    "trailing": "Dynamic Trailing",
    "adaptive_exit": "Adaptive Entry and Exit",
}
LOSS = "Position loss limit"


class _TimedLedger(Ledger):
    """Place a cancellation on short entry forecasts before M4 reserves the order."""

    deadline: int | None = None

    def _submit(self, f: Frame, market: Market, symbol: str, why: str, value: D) -> None:
        super()._submit(f, market, symbol, why, value)
        if self.pending is None or self.pending.order.side != "buy":
            return
        if self.deadline is None:
            raise ValueError("missing entry expiry")
        order = self.pending.order
        # M4 permits a fill on a tie. Cancel one millisecond earlier than
        # the target, including the profile latency on the cancellation.
        cancel = self.deadline-self.costs.latency_ms-1
        if cancel <= order.decision_ms + TTL:
            limit = replace(order.limit, cancel_ms=cancel)
            self.pending = replace(self.pending, order=replace(order, limit=limit))


class _Position:
    """Freeze the accepted signal and M4 allowance. All levels are net AUD."""

    def __init__(self, key: str, signal: Candidate, issued: int, basis: D, allowance: D):
        if not (basis > ZERO and allowance > ZERO):
            raise ValueError("invalid fill or budget")
        self.key = key
        self.signal = signal
        self.deadline = issued + 1000*signal.horizon_s
        self.basis = basis
        self.budget = allowance
        self.floor = -allowance
        self.reason: str | None = None
        self.peak: D | None = None
        self.net: D | None = None
        self.moves: deque[D] = deque(maxlen=5)
        self.falls = 0

    def _trail(self, peak: D) -> None:
        # Allow a larger pullback when recent changes are larger, up to half
        # the best gain. Never move an existing protective level down.
        movement = sum(self.moves, ZERO)/len(self.moves) if self.moves else ZERO
        width = min(peak/2, max(D(".02"), peak*D(".30"), movement))
        level = (peak-width).quantize(UNIT, rounding=ROUND_CEILING)
        self.floor = max(self.floor, level)

    def observe(self, now: int, net: D | None, interrupted: bool) -> None:
        previous, self.net = self.net, net
        if interrupted or net is None:
            self.falls = 0
            self.moves.clear()
        if net is not None:
            if previous is not None and not interrupted:
                self.falls = self.falls+1 if net < previous else 0
                self.moves.append(abs(net-previous))
            self.peak = net if self.peak is None else max(net, self.peak)
            # A risk breach takes priority even during an outstanding exit.
            if net <= -self.budget:
                self.reason = LOSS
            if self.reason is not None:
                return
            if self.key in ("trailing", "adaptive_exit") and self.peak >= D(".05"):
                self._trail(self.peak)
                if net <= self.floor:
                    self.reason = "Trailing floor"
            if self.key in ("peak", "adaptive_exit") and self.peak > ZERO:
                if self.reason is None and self.falls >= 2:
                    self.reason = "Two declines after a gain"
            if self.key == "bottom" and net*BPS >= self.basis*D(str(self.signal.edge_bps)):
                self.reason = "Recovery target"
        if self.reason is None and now >= self.deadline:
            self.reason = "Holding deadline"


class Strategy:
    """One immutable policy, one M4 account, at most one position or entry request."""

    def __init__(self, key: str, costs: Costs):
        self.name = NAMES[key]
        self.account = Account(key, costs)
        self.plan = _TimedLedger(costs)
        self.account.plan = self.plan
        self.intent: tuple[Candidate, int] | None = None
        self.position: _Position | None = None
        self.triggers = self.breaches = 0
        self.worst_overrun = ZERO

    def _observe(self, ev: Evidence, broken: bool) -> None:
        pos = self.position
        if pos is None:
            raise ValueError("no position")
        paper = self.account.paper
        rules = ev.rules or paper.rules
        market = ev.market or ev.held(pos.signal.symbol, rules)
        value, _ = _mark(paper.account, market, rules, paper.costs, paper.used, paper.sold)
        net = None if value is None else value-paper.account.cash_aud-pos.basis
        was_loss = pos.reason == LOSS
        pos.observe(ev.tick.at_ms, net, broken or ev.market is None)
        if value is None and market is not None:
            # The venue may reject the entire quantity after a large drop.
            # Even an optimistic sale of every unit at the best bid can prove
            # a breach. Never report this bound as equity or a completed sale.
            symbol = pos.signal.symbol
            bid = D(market.books[symbol]["bids"][0][0])
            gross = paper.account.positions[symbol].quantity*bid*D(market.fx.bid)
            upper = (gross*(1-paper.costs.taker_bps/BPS)
                     *(1-paper.costs.fx_bps/BPS)-pos.basis)
            if upper <= -pos.budget:
                pos.reason = LOSS
            elif upper <= pos.floor and pos.reason is None:
                pos.reason = "Trailing floor"
        if pos.reason == LOSS and not was_loss:
            self.triggers += 1

    def step(self, ev: Evidence, signal: Candidate | None, broken: bool) -> None:
        account, pos = self.account, self.position
        if account.paper.limits.stopped:
            account.step(ev, account.plan.asset, "Stopped", broken)
            if pos is not None:
                pos.net = None
            return
        target, reason = None, "Waiting for a net opportunity"
        self.plan.deadline = None
        if pos is not None:
            self._observe(ev, broken)
            if pos.reason is None:
                target = pos.signal.symbol
                reason = "Monitoring net sale value"
            else:
                # Keep requesting an exit on eligible events until confirmed.
                # Account.step resolves any pending order before another intent.
                reason = pos.reason
        elif (signal is not None and not broken and ev.market is not None
              and signal.edge_bps > BUFFER_BPS and account.paper.pending is None):
            target, reason = signal.symbol, signal.reason
            self.plan.deadline = ev.tick.at_ms+1000*signal.horizon_s

        result = account.step(ev, target, reason, broken)
        point, trade = result["point"], result["trade"]
        if point["action"] == "request_buy":
            if signal is None or pos is not None:
                raise ValueError("unmatched research entry")
            self.intent = signal, ev.tick.at_ms
        elif trade and trade["side"] == "buy":
            if self.intent is None or self.intent[0].symbol != trade["symbol"] or pos is not None:
                raise ValueError("unmatched research purchase")
            accepted, issued = self.intent
            # The second assessment runs at the eligible depth event. Its
            # allowance is based on the lesser of reservation and current equity.
            check = result["transition"]["outcome"]["assessment"]
            if check["reasons"] or check["loss"] > check["allowance"]:
                raise ValueError("unapproved purchase")
            basis = account.paper.account.positions[accepted.symbol].basis_aud
            self.position = _Position(account.key, accepted, issued, basis, check["allowance"])
            self.intent = None
            self._observe(ev, broken)
        elif trade and trade["side"] == "sell":
            if pos is None or pos.signal.symbol != trade["symbol"] or not pos.reason:
                raise ValueError("unmatched research sale")
            excess = -D(trade["realised_aud"])-pos.budget
            if excess > ZERO:
                self.breaches += 1
                self.worst_overrun = max(self.worst_overrun, excess)
            self.position = None
        elif account.paper.pending is None:
            self.intent = None

    def view(self) -> Row:
        a, pos = self.account, self.position
        point = a.points[-1].copy()
        net = None if point["equity"] is None else D(point["equity"])-START
        open_net = None if net is None else net-D(point["realised"])
        summary = dict(net_aud=money(net), fees_aud=point["fees"], realised_aud=point["realised"],
                       unrealised_aud=money(open_net),
                       drawdown_pct=money(a.worst.quantize(D(".0001"))),
                       closed=a.closed, wins=a.wins, losses=a.losses, missing=a.missing,
                       pending=a.paper.pending is not None)
        return dict(id=a.key, name=self.name, point=point, summary=summary,
                    budget_aud=money(pos.budget if pos else None),
                    position_net_aud=money(pos.net if pos else None),
                    peak_aud=money(pos.peak if pos else None),
                    exit_floor_aud=money(pos.floor if pos else None),
                    exit_reason=pos.reason if pos else None,
                    horizon_s=pos.signal.horizon_s if pos else None,
                    loss_breaches=self.breaches, worst_overrun_aud=money(self.worst_overrun),
                    triggers=self.triggers)


class Strategies:
    """One independent group per profile and timing rule. Share only the study."""

    def __init__(self, profile: str, *, fixed_s: int | None = None):
        if fixed_s is not None and (type(fixed_s) is not int or fixed_s not in HORIZONS):
            raise ValueError("unknown strategy horizon")
        self.fixed_s = fixed_s
        costs = {"Baseline": BASE, "Stress": STRESS}[profile]
        self.entries = Entries()
        self.accounts = {key: Strategy(key, costs) for key in NAMES}
        if fixed_s is not None:
            # The extra 80 cards only need the latest position and cumulative totals.
            for strategy in self.accounts.values():
                strategy.account.points = deque(maxlen=1)
                strategy.account.trades = deque(maxlen=1)

    def step(self, ev: Evidence, prices: Quotes, study: Study, broken: bool) -> None:
        signals = self.entries.step(prices, study, fixed_s=self.fixed_s)
        for key, a in self.accounts.items():
            a.step(ev, signals.get(key), broken)

    def view(self) -> list[Row]:
        return [a.view() for a in self.accounts.values()]
