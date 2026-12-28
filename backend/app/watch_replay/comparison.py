"""Incremental, causal comparison kernel for private replay and synthetic development only."""

from collections import deque
from copy import deepcopy
from decimal import Context, localcontext
from decimal import Decimal as D

from app.backtest.design import BASE, STRESS
from app.market_data.micro_models import BookQuote, identifier
from app.market_data.models import FeedError, integer
from app.observer.prices import INTERVAL, SYMBOLS
from app.observer.session import SLOTS
from app.paper.replay import BPS, Costs
from app.paper.venue import positive
from app.risk.pricing import Market
from app.watch_replay.ledger import START, Ledger, Row, book, money, quotes
from app.watch_replay.research import HORIZON, MODELS, Quotes, Research
from app.watch_replay.types import Frame

BTC, ETH = SYMBOLS
ACCOUNTS = {
    "cash": ("Cash", "Leave the full AUD 50 untouched."),
    "btc": ("Hold BTC", "Buy one risk-sized BTC lot when possible and keep it."),
    "eth": ("Hold ETH", "Buy one risk-sized ETH lot when possible and keep it."),
    "momentum": ("Momentum", "Test whether the last four intervals can repeat after costs."),
    "mean": ("Mean reversion", "Test a return to the average of four earlier sale quotes."),
    "reversal": ("Reversal", "Test a rebound after a dip and an uptick."),
    "logistic": ("Logistic", "Estimate the probability and size of a net gain."),
    "ridge": ("Ridge", "Estimate net return with regularised regression."),
    "forest": ("Forest", "Use the average of five small decision trees."),
    "ensemble": ("Ensemble", "Average the three individual model estimates."),
    "consensus": ("Consensus", "Require all three individual models to predict a gain."),
    "adaptive": ("Adaptive", "Use the model with the lowest earlier mean absolute error."),
}
Scores = dict[str, dict[str, float]]


def _costed(f: Frame, market: Market, costs: Costs) -> Quotes:
    buy = D(market.fx.ask)*(1+costs.fx_bps/BPS)*(1+costs.taker_bps/BPS)
    sell = D(market.fx.bid)*(1-costs.fx_bps/BPS)*(1-costs.taker_bps/BPS)
    return {s: (float(D(book(f, s).ask)*buy), float(D(book(f, s).bid)*sell))
            for s in SYMBOLS}


class _Signals:
    def __init__(self) -> None:
        self.history: deque[Quotes] = deque(maxlen=5)
        self.study = Research()
        self.leader: str | None = None

    def step(self, slot: int, prices: Quotes, skipped: bool) -> Scores:
        if skipped or not prices:
            self.history.clear()
        # Choose a research forecaster before scoring the next observation.
        ranked = [m for m in self.study.summary() if m["scored"] >= 10]
        self.leader = min(ranked, key=lambda m: m["mae_bps"])["id"] if ranked else None
        scores = self.study.step(slot, prices)
        for key in ("momentum", "mean", "reversal", "consensus"):
            scores[key] = {}
        scores["adaptive"] = scores[self.leader] if self.leader else {}
        if prices:
            self.history.append(prices)
        if len(self.history) == 5:
            for s, (buy, sell) in prices.items():
                history = [p[s][1] for p in self.history]
                scores["momentum"][s] = (sell/history[0])*sell/buy-1
                scores["mean"][s] = sum(history[:-1])/(4*buy)-1
                if history[0] > history[-2] < sell:
                    scores["reversal"][s] = history[0]/buy-1
                if scores["ensemble"]:
                    scores["consensus"][s] = min(scores[m][s] for m in MODELS[:-1])
        return scores

    def target(self, key: str, ledger: Ledger, scores: Scores, slot: int) -> tuple[str | None, str]:
        if key == "cash":
            return None, "Cash benchmark"
        if key in ("btc", "eth"):
            return (BTC if key == "btc" else ETH), "Single-lot benchmark"
        if ledger.asset:
            if slot-ledger.entered >= HORIZON-1:
                return None, "Target exit at the fifth interval"
            return ledger.asset, "Within five-interval holding period"
        if not scores[key]:
            return None, "No reversal" if key == "reversal" else "Waiting for enough history"
        best = max(scores[key], key=scores[key].__getitem__)
        model = self.leader if key == "adaptive" else key
        edge = scores[key][best]
        return (best if edge > 0 else None), f"{model} {best} estimated net {edge*100:+.4f}%"


class _Profile:
    def __init__(self, name: str, costs: Costs) -> None:
        self.name, self.costs = name, costs
        self.signals = _Signals()
        self.accounts = {key: Ledger(costs) for key in ACCOUNTS}

    def step(self, f: Frame, market: Market | None, skipped: bool, emergency: bool) -> Row:
        paired = f.complete and market and len(market.books) == len(SYMBOLS)
        prices = _costed(f, market, self.costs) if paired and market and not emergency else {}
        scores = self.signals.step(f.slot, prices, skipped)
        points = {}
        for key, ledger in self.accounts.items():
            target, why = self.signals.target(key, ledger, scores, f.slot)
            point = ledger.step(f, market, target, why, emergency)
            points[key] = point.copy()
        return dict(name=self.name, accounts=points, forecasts=scores,
                    models=self.signals.study.summary())

    def report(self, full: bool, any_price: bool) -> Row:
        rows = []
        for key, ledger in self.accounts.items():
            name, description = ACCOUNTS[key]
            rows.append(dict(id=key, name=name, description=description, points=ledger.points,
                             trades=ledger.trades, summary=ledger.summary(full, any_price)))
        return dict(name=self.name, fee_bps=self.costs.taker_bps, fx_bps=self.costs.fx_bps,
                    latency_ms=self.costs.latency_ms, accounts=rows,
                    models=self.signals.study.summary())


class Comparison:
    """One prevalidated observation per call. No polling, training service or resume file."""

    def __init__(self, start_ms: int) -> None:
        self.start = integer(start_ms)
        self.last = -1
        self.count = self.eligible = 0
        self._closed = False
        self._previous: dict[str, BookQuote] = {}
        self._finished = self._failed = False
        self._profiles = (_Profile("Baseline", BASE), _Profile("Stress", STRESS))

    def _validate(self, f: Frame) -> None:
        if (not self.last < identifier(f.slot) < SLOTS
                or (integer(f.at_ms)-self.start)//INTERVAL != f.slot):
            raise ValueError("unexpected sample time")
        if f.fx and (f.fx.event_ms > f.at_ms or not f.fx.fresh(f.at_ms)
                     or f.source not in ("kraken_spot", "independent_reserve")):
            raise ValueError("unusable conversion")
        for s in SYMBOLS:
            if (f.btc if s == BTC else f.eth) is None:
                continue
            q = book(f, s)
            state = (identifier(q.update_id), integer(q.received_ms))
            previous = self._previous.get(s)
            if (previous and q != previous and
                    (state[0] <= previous.update_id or state[1] <= previous.received_ms)):
                raise ValueError("inconsistent quotes")
            if not 0 < f.at_ms-state[1] <= INTERVAL or positive(q.bid) >= positive(q.ask):
                raise ValueError("unusable price")
            positive(q.ask_quantity)
            positive(q.bid_quantity)
            self._previous[s] = q

    def step(self, frame: Frame, *, emergency: bool = False) -> Row:
        if self._closed or type(emergency) is not bool:
            raise ValueError("comparison closed or invalid stop")
        # An unexpected failure retires the entire comparison, never a subset of accounts.
        self._closed = self._failed = True
        with localcontext(Context(prec=160)):
            self._validate(frame)
            market = None
            if frame.fx and frame.source:
                try:
                    market = quotes(frame)
                except FeedError as exc:
                    if exc.reason != "invalid_fx_tick":
                        raise
            skipped = frame.slot != self.last+1
            results = [p.step(frame, market, skipped, emergency) for p in self._profiles]
            self.eligible += int(frame.complete and market is not None
                                 and len(market.books) == len(SYMBOLS))
            self.count += 1
            self.last = frame.slot
            self._closed = emergency
            self._failed = False
            return dict(slot=frame.slot, at_ms=frame.at_ms, profiles=results, credit=0)

    def finish(self, evidence: Row) -> Row:
        if self._failed or self._finished:
            raise ValueError("invalid or finalised comparison")
        if (evidence["start_ms"] != self.start or evidence["samples"] != self.count
                or evidence["scheduled"] != SLOTS
                or evidence["status"] not in ("complete","stopped")
                or not self.eligible <= evidence["eligible"] <= self.count):
            raise ValueError("wrong recording")
        full = (evidence["status"] == "complete" and self.eligible == SLOTS and not self._closed)
        self._closed = self._finished = True
        with localcontext(Context(prec=160)):
            results = [p.report(full, self.eligible > 0) for p in self._profiles]
        return deepcopy(dict(scope="private-quote-study-v1", initial_aud=money(START), credit=0,
                             evidence={**evidence, "eligible": self.eligible}, profiles=results))
