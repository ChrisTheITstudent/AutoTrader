"""Bounded visual history and research. Only verified decisions enter this module."""

from collections import Counter, deque
from collections.abc import Callable
from decimal import Context, localcontext
from pathlib import Path
from shutil import disk_usage

from app.forward.accounts import Forward, Profile
from app.forward.inputs import Evidence, Row
from app.forward.store import require
from app.horizons.costs import CostsStudy
from app.horizons.learning import HORIZONS, Study, pattern_seconds
from app.horizons.reader import Follower, Publishing
from app.horizons.strategies import Strategies
from app.watch_replay.comparison import ACCOUNTS, _costed
from app.watch_replay.research import SYMBOLS

PROFILES = ("Baseline", "Stress")
TIERS = ((1, 120), (5, 360), (15, 480), (60, 720))


class Trace:
    def __init__(self) -> None:
        self.reasons: Counter[tuple[str, str]] = Counter()
        self.series: dict[int, deque[Row]] = {n: deque(maxlen=size) for n, size in TIERS}
        self.segment = 0

    def add(self, point: Row, broken: bool) -> None:
        action = point["action"]
        if action in ("wait", "gap", "refused", "stopped"):
            why = point["reason"]
            if " estimated net " in why:
                why = why.split(" estimated net ")[0]+" estimated no net gain"
            if len(self.reasons) >= 96 and (action, why) not in self.reasons:
                why = "Other reasons"
            self.reasons[action, why] += 1
        missing = action == "gap" or point["equity"] is None or broken
        if missing:
            self.segment += 1
        value = dict(slot=point["slot"], at_ms=point["at_ms"], segment=self.segment,
                     equity=None if missing else point["equity"],
                     asset_aud=None if missing else point["asset_aud"],
                     available_aud=point["available_aud"])
        for cadence, series in self.series.items():
            if not series or value["slot"]//cadence > series[-1]["slot"]//cadence:
                series.append(value)
            else:
                series[-1] = value
        if missing:
            self.segment += 1

    def history(self) -> list[Row]:
        items: list[Row] = []
        last = self.series[1][-1]["slot"]
        limit = last+1
        for cadence, size in TIERS:
            first = last-cadence*size+1
            items.extend(p for p in self.series[cadence] if first <= p["slot"] < limit)
            limit = first
        return sorted(items, key=lambda p: p["slot"])

    def report(self) -> list[Row]:
        return [dict(action=a, reason=r, count=n) for (a, r), n in self.reasons.most_common(20)]


class Analysis:
    def __init__(self, name: str, *, fixed: bool = False):
        require(type(fixed) is bool)
        self.study = Study()
        self.strategies = Strategies(name)
        self.fixed = {s: Strategies(name, fixed_s=s) for s in HORIZONS} if fixed else {}
        self.costs = CostsStudy(name)
        self.traces = {k: Trace() for k in ACCOUNTS}

    def add(self, profile: Profile, ev: Evidence, result: Row) -> None:
        broken = result["broken"]
        prices = _costed(ev.tick, ev.market, profile.costs) if ev.market and not broken else {}
        self.study.step(ev.tick.at_ms, prices)
        self.strategies.step(ev, prices, self.study, broken)
        for group in self.fixed.values():
            group.step(ev, prices, self.study, broken)
        data = result["profiles"][profile.name]
        self.costs.step(ev, data, broken)
        for key, account in data["accounts"].items():
            self.traces[key].add(account["point"], broken)

    def report(self, profile: Profile, key: str) -> Row:
        rows = []
        for k, account in profile.accounts.items():
            view = account.view({})
            rows.append(dict(id=k, name=view["name"], point=view["points"][-1],
                             summary=view["summary"], reasons=self.traces[k].report()))
        report: Row = dict(accounts=rows, history=self.traces[key].history(),
                           costs=self.costs.view(), learning=self.study.view(),
                           strategies=self.strategies.view())
        if self.fixed:
            report["fixed_strategies"] = [
                dict(seconds=s, accounts=group.view(), pattern_s=pattern_seconds(s),
                     history_ready={symbol: self.study.pattern(symbol, s) is not None
                                    for symbol in SYMBOLS})
                for s, group in self.fixed.items()
            ]
        return report


class Lab:
    def __init__(self, root: Path, now: int, revision: str, *, fixed: bool = False):
        self.started = now
        self.studies = {name: Analysis(name, fixed=fixed) for name in PROFILES}
        self.reader = Follower(root, self._step, revision)
        self.ready = False

    def _step(self, run: Forward, ev: Evidence, result: Row) -> None:
        with localcontext(Context(prec=160)):
            for profile in run.profiles:
                self.studies[profile.name].add(profile, ev, result)

    def advance(self, now: int | Callable[[], int]) -> bool:
        self.ready = False
        self.ready = self.reader.poll(now)
        return self.ready

    def snapshot(self, name: str, key: str, now: int) -> Row:
        src = self.reader
        require(self.ready and name in PROFILES and key in ACCOUNTS
                and now >= max(src.at, self.started))
        if src.guard() != src.head:
            raise Publishing
        run = src.run
        profile = run.profiles[PROFILES.index(name)]
        status = "paused" if not src.active else "following" if now-src.at <= 6000 else "stale"
        return dict(scope="m13_horizons", credit=0, profile=name, id=key,
                    run_id=src.identity, start_ms=run.start, lab_start_ms=self.started,
                    at_ms=src.at, now_ms=now, status=status, samples=run.count,
                    eligible=run.eligible, slot=run.last, ledger_bytes=src.path.stat().st_size,
                    free_bytes=disk_usage(src.root).free,
                    **self.studies[name].report(profile, key))
