"""Isolated horizon experiments. Only verified offline inputs reach the report."""

from decimal import Context, localcontext
from typing import Literal

from app.forward.accounts import Forward, Profile
from app.forward.inputs import Evidence, Row
from app.forward.store import require
from app.horizons.entry import Candidate, Entries
from app.horizons.lab import PROFILES
from app.horizons.learning import HORIZONS, Study
from app.horizons.strategies import NAMES, Strategy
from app.observer.prices import INTERVAL
from app.paper.replay import Costs
from app.watch_replay.comparison import ACCOUNTS, _costed
from app.watch_replay.research import MODELS, SYMBOLS


class _Cell:
    def __init__(self, key: str, costs: Costs):
        self.strategy = Strategy(key, costs)
        self.opportunities = self.requests = self.positions = 0

    def step(self, ev: Evidence, signal: Candidate | None, broken: bool) -> None:
        self.opportunities += int(signal is not None)
        was_flat = self.strategy.position is None
        prior = self.strategy.intent
        self.strategy.step(ev, signal, broken)
        self.requests += int(prior is None and self.strategy.intent is not None)
        self.positions += int(was_flat and self.strategy.position is not None)

    def summary(self) -> Row:
        view = self.strategy.view()
        row = {key: view[key] for key in (
            "id", "name", "budget_aud", "exit_floor_aud", "exit_reason",
            "triggers", "loss_breaches", "worst_overrun_aud",
        )}
        holding = self.strategy.position is not None
        require(self.positions == view["summary"]["closed"] + int(holding))
        return dict(**row, **view["summary"], opportunities=self.opportunities,
                    requests=self.requests, positions=self.positions, holding=holding,
                    stopped=self.strategy.account.paper.limits.stopped)


class _Profile:
    """Share frozen quotes and models. Never share settlement, cash or risk state."""

    def __init__(self, profile: Profile):
        self.study = Study()
        self.entries = Entries()
        self.cells = {s: {k: _Cell(k, profile.costs) for k in NAMES}
                      for s in (None, *HORIZONS)}

    def step(self, profile: Profile, ev: Evidence, broken: bool) -> None:
        quotes = _costed(ev.tick, ev.market, profile.costs) if ev.market and not broken else {}
        self.study.step(ev.tick.at_ms, quotes)
        for seconds, accounts in self.cells.items():
            candidates = self.entries.step(quotes, self.study, fixed_s=seconds)
            for key, cell in accounts.items():
                cell.step(ev, candidates.get(key), broken)

    def view(self, profile: Profile) -> Row:
        forecasts = {}
        for item in self.study.view()["rows"]:
            model = item["models"][MODELS.index("ensemble")]
            fields = ("symbol", "updates", "positive", "pending", "discarded")
            forecasts[item["seconds"], item["symbol"]] = {
                **{k: item[k] for k in fields},
                **{k: model[k] for k in ("scored", "mae_bps", "forecast_bps")},
            }
        benchmarks = []
        for key in ("cash", "btc", "eth"):
            summary = profile.accounts[key].view({})["summary"]
            benchmarks.append(dict(name=ACCOUNTS[key][0], net_aud=summary["net_aud"]))
        return dict(
            name=profile.name, benchmarks=benchmarks,
            controls=[c.summary() for c in self.cells[None].values()],
            horizons=[dict(seconds=s, forecasts=[forecasts[s, coin] for coin in SYMBOLS],
                           accounts=[c.summary() for c in self.cells[s].values()])
                      for s in HORIZONS],
        )


class Comparison:
    """One ordered stream per replay. A failed transition permanently retires it."""

    def __init__(self) -> None:
        self.profiles: dict[str, _Profile] = {}
        self.count = self.longest = 0
        self.last: int | None = None
        self.since: int | None = None
        self.run: Forward | None = None
        self.failed = False

    def step(self, run: Forward, ev: Evidence, result: Row) -> None:
        require(not self.failed)
        self.failed = True
        require(run.count == self.count+1 and not run.failed and run.last == ev.tick.slot)
        if self.run is None:
            require(tuple(p.name for p in run.profiles) == PROFILES)
            self.run = run
            self.profiles = {p.name: _Profile(p) for p in run.profiles}
        require(self.run is run)
        at = ev.tick.at_ms
        broken = result["broken"]
        if not ev.market or broken:
            self.since = None
        else:
            if self.since is None or self.last is None or at-self.last >= 2*INTERVAL:
                self.since = at
            self.longest = max(self.longest, at-self.since)
        with localcontext(Context(prec=160)):
            for p in run.profiles:
                self.profiles[p.name].step(p, ev, broken)
        self.last = at
        self.count += 1
        self.failed = False

    def report(self, source: Literal["synthetic", "paused_copy"]) -> Row:
        run = self.run
        if (self.failed or run is None or self.last is None or run.failed
                or run.count != self.count or source not in ("synthetic", "paused_copy")):
            raise ValueError("incomplete horizon experiment")
        with localcontext(Context(prec=160)):
            return dict(scope="m13_horizon_comparison", version=1, source=source, credit=0,
                        samples=run.count, eligible=run.eligible, missed=run.last+1-run.count,
                        elapsed_s=(self.last-run.start)//1000, longest_clean_s=self.longest//1000,
                        profiles=[self.profiles[p.name].view(p) for p in run.profiles])
