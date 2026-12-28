"""Long-only forward paper ledgers. The only settlement path is M4's local simulator."""

from collections import deque
from dataclasses import asdict
from decimal import Context, localcontext
from decimal import Decimal as D

from app.backtest.design import BASE, STRESS
from app.forward.inputs import TICK, Evidence, Row, assess
from app.market_data.models import FeedError, integer
from app.observer.prices import SYMBOLS
from app.paper.history import History
from app.paper.replay import ZERO, Costs
from app.risk.engine import _Replay
from app.risk.limits import next_boundary_ms
from app.risk.recording import digest
from app.watch_replay.comparison import ACCOUNTS, _costed, _Signals
from app.watch_replay.ledger import RULES, START, Ledger, money
from app.watch_replay.research import MODELS

VERSION = "m13-forward-1"
PERIODS = {"minute": 30, "hour": 1800, "day": 43200, "week": 302400}


class _NoArchive(History):
    """The M4 transition receives its reconciled instant explicitly."""

    def __init__(self) -> None:
        self.times = {}
        self.books = {}
        self.quotes = {}
        self.digests = []


class Account:
    def __init__(self, key: str, costs: Costs):
        self.key = key
        self.paper = _Replay(_NoArchive(), RULES, costs, TICK, VERSION)
        self.plan = Ledger(costs)
        self.points: deque[Row] = deque(maxlen=120)
        self.trades: deque[Row] = deque(maxlen=40)
        self.losses = self.wins = self.closed = self.missing = 0
        self.gains = self.lost = ZERO
        self.worst = ZERO
        self.why = ""
        self.from_slot = 0

    def _record(self, ev: Evidence, result: Row, decision: Row) -> Row:
        paper, plan = self.paper, self.plan
        old, new = plan.port, paper.account
        sym = decision["symbol"]
        buy = decision["side"] == "buy"
        profit = new.realized_aud-old.realized_aud
        if buy:
            plan.asset, plan.entered = sym, ev.tick.slot
        else:
            plan.asset = None
            self.closed += 1
            self.wins += int(profit > 0)
            self.losses += int(profit < 0)
            self.gains += max(ZERO, profit)
            self.lost += max(ZERO, -profit)
        trade = dict(slot=ev.tick.slot, at_ms=ev.tick.at_ms, symbol=sym, side=decision["side"],
                     qty=money(result["filled_quantity"]), price_usdt=money(result["vwap_usdt"]),
                     fees_aud=money(new.fees_aud-old.fees_aud),
                     cash_change_aud=money(new.cash_aud-old.cash_aud),
                     realised_aud=None if buy else money(profit), reason=self.why,
                     order_id=decision["order_id"], decision_ms=decision["decision_ms"])
        self.trades.append(trade)
        return trade

    def step(self, ev: Evidence, target: str | None, why: str, broken: bool) -> Row:
        f, paper, plan = ev.tick, self.paper, self.plan
        now, market = f.at_ms, ev.market
        if ev.rules:
            paper.rules = ev.rules
        valuation = market or ev.held(plan.asset, paper.rules)
        prior, pending = paper.limits, paper.pending
        boundary = None
        crossing = prior.at_ms is not None and next_boundary_ms(prior.at_ms) <= now
        if (crossing and not broken and not pending and market and paper.previous
                and not prior.blocked and not plan.asset and prior.equity == paper.account.cash_aud
                and all(not pos.quantity for pos in paper.account.positions.values())):
            # No holding or order existed across the cut. The journal alone proves
            # the unchanged cash close. A price from today cannot value yesterday.
            boundary = paper.account.cash_aud
        reasons = list(ev.reasons)
        if broken or crossing:
            reasons.append("interrupted_window" if broken else "day_boundary")
        log: Row = {}
        if not prior.stopped:
            log = paper._apply(now, ev.check, None, False, market if not reasons else None,
                               reasons, valuation, boundary)
        outcome = log.get("outcome", {})
        action = "hold" if plan.asset else "wait"
        trade = None
        if paper.limits.stopped:
            action, why = "stopped", paper.limits.stop_reason or "stopped"
        elif pending:
            if outcome.get("status") == "filled":
                trade = self._record(ev, outcome, asdict(pending.order))
                action, why = pending.order.side, self.why
            elif paper.pending:
                action, why = "pending", "Waiting for an eligible depth event"
            else:
                action = "refused"
                why = ", ".join(outcome.get("reasons", [])) or outcome.get("status","cancelled")
        elif market is None or broken or crossing:
            action, why = "gap", ", ".join(reasons)
        elif target != plan.asset and paper.limits.equity is not None:
            symbol = plan.asset or target
            if symbol is None:
                raise ValueError("unidentified instrument")
            # Sizing uses the conservative replay cap. The independent worker then
            # checks the current venue rules at both reservation and settlement.
            plan.port, plan.limits = paper.account, paper.limits
            plan.used, plan.sold = paper.used, paper.sold
            plan.pending = None
            try:
                plan._submit(f, market, symbol, why, paper.limits.equity)
                if not plan.pending:
                    raise ValueError("missing simulated intent")
                order = plan.pending.order
                if next_boundary_ms(now)-now <= 16000:
                    raise FeedError("avoid_pending_at_midnight")
                if order.order_id in paper.seen:
                    raise ValueError("duplicate simulated request")
                log["request"] = asdict(order)
                log["decision"] = {}
                paper._reserve(order, market, [], log["decision"])
                if log["decision"]["status"] == "reserved":
                    self.why = why
                    action = "request_"+order.side
                else:
                    action, why = "refused", ", ".join(log["decision"]["reasons"])
            except FeedError as exc:
                action, why = "refused", exc.reason
            finally:
                plan.pending = None
        plan.port, plan.limits = paper.account, paper.limits
        value = None if prior.stopped else paper.limits.equity
        if value is None and not paper.limits.stopped:
            action, why = "gap", log.get("mark_error") or "missing valuation"
        if (value is None or not market or broken or (crossing and boundary is None)
                or paper.limits.stopped):
            self.missing += 1
            self.from_slot = f.slot+1
        drawdown = 100*(1-value/paper.limits.peak) if value is not None else None
        if drawdown is not None:
            self.worst = max(self.worst, drawdown)
        p = paper.account
        reserved = paper.pending.debit if paper.pending else ZERO
        assets = value-p.cash_aud if value is not None else None
        if p.cash_aud < reserved or (assets is not None and assets < 0):
            raise ValueError("invalid available funds")
        point = dict(
            slot=f.slot, at_ms=now, cash=money(p.cash_aud), equity=money(value),
            available_aud=money(p.cash_aud-reserved), reserved_aud=money(reserved),
            asset_aud=money(assets), realised=money(p.realized_aud), fees=money(p.fees_aud),
            asset=plan.asset, qty=money(p.positions[plan.asset].quantity if plan.asset else ZERO),
            drawdown_pct=money(drawdown.quantize(D(".0001"))) if drawdown is not None else None,
            action=action, reason=why, stop=plan.blocker(),
        )
        self.points.append(point)
        return dict(point=point, trade=trade, transition=log,
                    pending=asdict(paper.pending) if paper.pending else None)

    def view(self, lookback: dict[str, Row]) -> Row:
        name, description = ACCOUNTS[self.key]
        last = self.points[-1]
        total = D(last["equity"]) if last["equity"] is not None else None
        net = total-START if total is not None else None
        summary = dict(
            net_aud=money(net), realised_aud=last["realised"],
            unrealised_aud=money(net-D(last["realised"])) if net is not None else None,
            fees_aud=last["fees"], drawdown_pct=money(self.worst.quantize(D(".0001"))),
            closed=self.closed, wins=self.wins, missing=self.missing, losses=self.losses,
            average_aud=money((self.gains-self.lost)/self.closed) if self.closed else None,
            profit_factor=money(self.gains/self.lost) if self.lost else None,
            pending=self.paper.pending is not None,
        )
        for period, count in PERIODS.items():
            old = lookback.get(period, {}).get(self.key)
            result = None
            if (old is not None and total is not None and last["slot"]-count >= self.from_slot
                    and old["equity"] is not None):
                result = total-D(old["equity"])
            summary[period+"_aud"] = money(result)
        return dict(id=self.key, name=name, description=description, points=list(self.points),
                    trades=list(self.trades), summary=summary)


class Profile:
    def __init__(self, name: str, costs: Costs) -> None:
        self.name, self.costs = name, costs
        self.signals = _Signals()
        self.accounts = {k: Account(k, costs) for k in ACCOUNTS}

    def step(self, ev: Evidence, broken: bool) -> Row:
        # Invalidate unresolved forecasts on restart, even in adjacent wall-clock slots.
        prices = _costed(ev.tick, ev.market, self.costs) if ev.market and not broken else {}
        scores = self.signals.step(ev.tick.slot, prices, broken)
        results = {}
        for key, a in self.accounts.items():
            target, why = self.signals.target(key, a.plan, scores, ev.tick.slot)
            results[key] = a.step(ev, target, why, broken)
        return dict(accounts=results, forecasts={m: scores[m] for m in MODELS},
                    leader=self.signals.leader, models=self.signals.study.summary())

    def view(self, past: dict[str, Row]) -> Row:
        return dict(name=self.name, fee_bps=self.costs.taker_bps, latency_ms=self.costs.latency_ms,
                    accounts=[a.view(past) for a in self.accounts.values()],
                    models=self.signals.study.summary(), leader=self.signals.leader)


class Forward:
    """One versioned run, one writer. A failed transition must be discarded and rebuilt."""

    def __init__(self, start: int):
        self.start = integer(start)
        self.count = self.eligible = 0
        self.last = -1
        self.profiles = (Profile("Baseline", BASE), Profile("Stress", STRESS))
        self.books: dict[str, tuple[int, int, int, str]] = {}
        self.conversions: dict[str, tuple[int, Row]] = {}
        self.failed = False

    def _sequence(self, raw: Row) -> None:
        for s in SYMBOLS:
            b = raw["depth"][s]
            if b:
                current = (b["update_id"], b["event_ms"], b["received_ms"], digest(b))
                prev = self.books.get(s)
                if prev and (current[0] < prev[0] or current[1] < prev[1]
                             or current[2] < prev[2] or current[0] == prev[0] and current != prev):
                    raise ValueError("regressing depth")
                self.books[s] = current
        aud = raw["frame"]["aud"]
        if aud["quote_usable"] and aud["quote"]:
            quote, venue = aud["quote"], aud["quote_source"]
            stamp = integer(quote["event_ms"])
            prior = self.conversions.get(venue)
            if prior and (stamp < prior[0] or stamp == prior[0] and quote != prior[1]):
                raise ValueError("regressing conversion")
            self.conversions[venue] = stamp, quote

    def step(self, raw: Row, restart: bool) -> tuple[Evidence, Row]:
        if self.failed:
            raise ValueError("retired writer")
        self.failed = True
        with localcontext(Context(prec=160)):
            ev = assess(raw, self.start)
            if ev.tick.slot <= self.last:
                raise ValueError("invalid slot")
            self._sequence(raw)
            broken = restart or ev.tick.slot != self.last+1
            results = {p.name: p.step(ev, broken) for p in self.profiles}
            self.count += 1
            self.eligible += int(ev.market is not None and not broken)
            self.last = ev.tick.slot
            self.failed = False
            return ev, dict(profiles=results, broken=broken)
