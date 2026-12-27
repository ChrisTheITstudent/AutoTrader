"""Rebuild only the fixed, synthetic dashboard. No arbitrary models or data ingestion."""

from dataclasses import asdict, dataclass
from decimal import Context, localcontext
from typing import Any

from app.backtest.design import BASE, STRESS
from app.backtest.replay import sha
from app.paper.history import encode
from app.paper.replay import Costs

from .comparison import DESCRIPTIONS, compare
from .design import CALIBRATE, SPLIT, TEST, TRAIN, Example, examples, tape
from .forecasts import ADJUST, Fit, models, validate
from .ledger import Matrix, fingerprint, matrix
from .policy import Decision, Policy, fit_policy

Row = dict[str, Any]


@dataclass(frozen=True, slots=True)
class Study:
    costs: Costs
    fits: tuple[Fit, ...]
    q: Policy
    reference: tuple[Example, ...]
    practice: str

    def seal(self) -> str:
        # Frozen outputs at all reference features and action values must be
        # identical before and after scoring. No test labels are used to fit.
        predictions = [
            [asdict(f.predict(r.x, h)) for h in range(3) for r in self.reference]
            for f in self.fits
        ]
        return sha(encode([self.practice, predictions, asdict(self.q)]).encode())


def freeze(costs: Costs) -> Study:
    train = examples(0, TRAIN, costs)
    adjust = examples(TRAIN, ADJUST, costs)
    fits = models(train, adjust)
    q = fit_policy(train)
    reference = examples(TRAIN + ADJUST, CALIBRATE - ADJUST, costs)
    validate(reference, TRAIN + ADJUST, SPLIT)
    practice = sha(encode([asdict(r) for r in (*train, *adjust, *reference)]).encode())
    return Study(costs, fits, q, reference, practice)


def replay(costs: Costs) -> tuple[Matrix, ...]:
    return tuple(matrix(i, tape(i), costs) for i in range(SPLIT, SPLIT + TEST))


def _profile(
    study: Study, cases: tuple[Matrix, ...], locked: dict[str, tuple[Decision, ...]],
) -> Row:
    rows = []
    fits = {fit.name: fit for fit in study.fits}
    for name in DESCRIPTIONS:
        result, decisions = compare(
            name, fits.get(name), study.q, study.reference, cases, locked.get(name),
        )
        if study.costs == BASE:
            locked[name] = decisions
        rows.append(result)
    return dict(
        name="Baseline" if study.costs == BASE else "Stress", latency=study.costs.latency_ms,
        feeBps=study.costs.taker_bps, accounts=rows, evidence=fingerprint(cases),
        frozen=study.seal(), matched=120, unmatched=24,
    )


def run() -> str:
    with localcontext(Context(prec=160)):
        studies = (freeze(BASE), freeze(STRESS))
        seals = [s.seal() for s in studies]
        locked: dict[str, tuple[Decision, ...]] = {}
        profiles = []
        paired: tuple[str, ...] = ()
        for study in studies:
            cases = replay(study.costs)
            ids = tuple(c.tape_id for c in cases)
            if paired and paired != ids:
                raise ValueError("cost scenarios use different evidence")
            paired = ids
            profiles.append(_profile(study, cases, locked))
        if seals != [p["frozen"] for p in profiles]:
            raise ValueError("frozen forecasts changed during evaluation")
        return encode(dict(
            version=1, source="synthetic", initial="50.00", credit=0, train=TRAIN,
            calibration=CALIBRATE, profiles=profiles,
        )) + "\n"
