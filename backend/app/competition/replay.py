"""Append matched synthetic outcomes only after all accounts have decided."""

import re
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from decimal import Context, Decimal, localcontext
from typing import Any

from app.backtest.design import BASE, DAY, STRESS
from app.backtest.replay import sha
from app.ml_lab.design import ASSETS, BUY, FIRST, HORIZONS, label, observe
from app.ml_lab.experiment import Study, freeze
from app.ml_lab.ledger import Matrix, Result, matrix
from app.ml_lab.policy import Decision
from app.paper.history import encode

from .decisions import Past, alert, describe, plan, regime
from .paths import BLOCKS, COUNT, START, WINDOW, tape
from .registry import Registry, Spec

Row = dict[str, Any]


def _result(case: Matrix, d: Decision) -> Result:
    if not d.enter:
        return case.cash
    if d.asset is None:
        raise ValueError("missing instrument")
    if d.h is None:
        return case.holds[d.asset]
    return case.sales[d.asset][d.h]


@dataclass(frozen=True, slots=True)
class Event:
    spec: Spec
    source: str
    decision: Decision
    outcome: Past
    fees: Decimal
    drawdown: Decimal
    warning: bool

    def report(self, i: int) -> Row:
        d, result = self.decision, self.outcome
        return dict(
            id=i + 1, condition=BLOCKS[i // WINDOW], regime=result.regime,
            source=self.source, reason=d.reason, status=result.status, alert=self.warning,
            symbol=None if d.asset is None else ASSETS[d.asset][:3],
            seconds=None if d.h is None else HORIZONS[d.h],
            predicted=None if d.estimate is None else format(d.estimate.net, ".8f"),
            probability=None if d.estimate is None else format(d.estimate.probability, ".8f"),
            net=format(result.net, ".8f"), fees=format(self.fees, ".11f"),
            drawdown=format(self.drawdown, ".8f"),
        )


@dataclass(frozen=True, slots=True)
class Frame:
    index: int
    events: tuple[Event, ...]
    digest: str


def _advance(
    study: Study, registry: Registry, prior: tuple[Frame, ...], case: Matrix, seal: str,
) -> Frame:
    i = len(prior)
    ticks = tape(i)
    start = FIRST + (START + i) * DAY
    specs = registry.active
    if any(
        f.index != ix or tuple(e.spec for e in f.events) != specs
        for ix, f in enumerate(prior)
    ):
        raise ValueError("missing or mixed model histories")
    if case.rows != tuple(label(START + i, ticks, asset, study.costs) for asset in ASSETS):
        raise ValueError("wrong time, asset or cost scenario")
    history = {
        s.uid: tuple(f.events[j].outcome for f in prior[-WINDOW:])
        for j, s in enumerate(specs)
    }
    # No future fields, condition names or current settlements cross this boundary.
    x = tuple(observe(ticks[:5], asset, start + BUY) for asset in ASSETS)
    proposals = plan(specs, history, x, {fit.name: fit for fit in study.fits})
    current = regime(x)
    events = []
    for spec in specs:
        source, d = proposals[spec.uid]
        result = _result(case, d)
        status = "Skipped" if not d.enter and spec.rule != "cash" else result.status
        p = Past(current, result.net, status)
        events.append(Event(
            spec, source, d, p, result.fees, result.drawdown, alert((*history[spec.uid], p)),
        ))
    previous = prior[-1].digest if prior else seal
    content = [previous, i, asdict(case), [asdict(e) for e in events]]
    return Frame(i, tuple(events), sha(encode(content).encode("ascii")))


@dataclass(frozen=True, slots=True)
class Checkpoint:
    length: int
    baseline: str
    stress: str


def checkpoint(pair: tuple[Frame, Frame]) -> Checkpoint:
    a, b = pair
    if a.index != b.index:
        raise ValueError("unmatched cost profiles")
    return Checkpoint(a.index + 1, a.digest, b.digest)


def stream(
    resume: Checkpoint | None = None, registry: Registry | None = None,
) -> Iterator[tuple[Frame, Frame]]:
    """Rebuild and match a trusted prefix before yielding any subsequent frame."""
    if resume is not None and (
        type(resume) is not Checkpoint or type(resume.length) is not int
        or not 1 <= resume.length <= COUNT
        or any(type(v) is not str or not re.fullmatch("[0-9a-f]{64}", v)
               for v in (resume.baseline, resume.stress))
    ):
        raise ValueError("invalid checkpoint")
    if registry is None:
        registry = Registry()
    if type(registry) is not Registry:
        raise ValueError("invalid registry")
    with localcontext(Context(prec=160)):
        studies = (freeze(BASE), freeze(STRESS))
        before = tuple(s.seal() for s in studies)
        roots = tuple(sha(encode([k, seal, asdict(registry)]).encode())
                      for k, seal in enumerate(before))
    histories: list[tuple[Frame, ...]] = [(), ()]
    for i in range(COUNT):
        with localcontext(Context(prec=160)):
            ticks = tape(i)
            a, b = (matrix(START + i, ticks, study.costs) for study in studies)
            if a.tape_id != b.tape_id:
                raise ValueError("costs require identical evidence")
            pair = (
                _advance(studies[0], registry, histories[0], a, roots[0]),
                _advance(studies[1], registry, histories[1], b, roots[1]),
            )
            for k, frame in enumerate(pair):
                histories[k] += (frame,)
            if resume is not None and i + 1 <= resume.length:
                if i + 1 == resume.length and checkpoint(pair) != resume:
                    raise ValueError("checkpoint mismatch")
                continue
        yield pair
    with localcontext(Context(prec=160)):
        if tuple(s.seal() for s in studies) != before:
            raise ValueError("models changed during replay")


def _profile(name: str, frames: tuple[Frame, ...]) -> Row:
    if tuple(f.index for f in frames) != tuple(range(COUNT)):
        raise ValueError("missing, duplicated or out-of-order evidence")
    accounts = []
    for j, first in enumerate(frames[0].events):
        s = first.spec
        cases = [f.events[j].report(f.index) for f in frames]
        accounts.append(dict(uid=s.uid, role=s.role, name=s.name, rule=s.rule,
                             description=describe(s), cases=cases))
    return dict(name=name, evidence=frames[-1].digest, accounts=accounts)


def run() -> str:
    results = tuple(stream())
    profiles = [_profile(name, tuple(pair[i] for pair in results))
                for i, name in enumerate(("Baseline", "Stress"))]
    return encode(dict(version=1, source="synthetic", initial="50.00", credit=0,
                       window=WINDOW, profiles=profiles)) + "\n"
