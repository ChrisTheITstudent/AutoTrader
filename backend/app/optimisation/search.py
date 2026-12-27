"""Fixed validation budget. No test outcomes or economic results enter the optimiser."""

import json
from dataclasses import asdict, dataclass
from decimal import Context, Decimal, localcontext
from typing import Any

from app.backtest.replay import sha
from app.influences.registry import encode
from app.learning import metrics
from app.learning.data import COSTS, Block, Features, Outcome
from app.learning.model import Model, Vector, restore
from app.optimisation.ranking import TRIALS, rank

OFFSET = 8
VALIDATION = (3, 4, 5)
ZERO = "0.000000000000"
Row = dict[str, Any]


def labels(block: Block, case: str) -> tuple[Outcome, ...]:
    if case == "baseline":
        return block.baseline
    if case == "stress":
        return block.stress
    raise ValueError("unknown cost case")


def check_prefix(blocks: tuple[Block, ...], length: int) -> None:
    if tuple(b.index for b in blocks) != tuple(range(OFFSET, OFFSET + length)):
        raise ValueError("incomplete or reordered optimisation blocks")
    seen: set[Vector] = set()
    for block in blocks:
        block.check()
        here = {obs.x for obs in block.features}
        if len(here) < 12 or seen.intersection(here):
            raise ValueError("insufficient distinct inputs or repeated pair across periods")
        seen.update(here)


def _mask(trial: str, x: Vector) -> Vector:
    if trial.startswith("return_"):
        return x[0], ZERO
    if trial.startswith("book_"):
        return ZERO, x[1]
    return x


@dataclass(frozen=True, slots=True)
class Fit:
    trial: str
    case: str
    blocks: tuple[int, ...]
    mature_ms: int
    model: Model

    def record(self) -> Row:
        raw = self.model.snapshot()
        return dict(
            trial=self.trial, case=self.case, blocks=self.blocks, mature_ms=self.mature_ms,
            state=json.loads(raw), sha256=sha(raw),
        )

    def forecast(self, features: tuple[Features, ...]) -> tuple[str, ...]:
        if not features or any(
            not f.available_ms or max(self.mature_ms, *f.available_ms) >= f.at_ms
            for f in features
        ):
            raise ValueError("forecast before evidence available")
        if self.trial == "prior":
            return (self.model.prior(),) * len(features)
        return tuple(self.model.predict(_mask(self.trial, f.x)) for f in features)


def fit(prefix: tuple[Block, ...], case: str, trial: str, before: int) -> Fit:
    if trial not in TRIALS or not 3 <= len(prefix) <= 6 or type(before) is not int:
        raise ValueError("outside search plan")
    check_prefix(prefix, len(prefix))
    history = prefix[-2:] if trial.endswith("_recent") else prefix
    model = Model()
    for block in history:
        outcomes = labels(block, case)
        for row, y in zip(block.features, outcomes, strict=True):
            if y.mature_ms >= before:
                raise ValueError("immature training example")
            if trial == "prior":
                model = Model(seen=model.seen + 1, wins=model.wins + int(y.won))
            else:
                model = model.update(_mask(trial, row.x), y.won)
    return Fit(trial, case, tuple(b.index - OFFSET for b in history), outcomes[-1].mature_ms, model)


def search(development: tuple[Block, ...]) -> Row:
    """Three successive validation folds. Keep all 42 results, including losses."""
    with localcontext(Context(prec=80)):
        check_prefix(development, 6)
        folds = []
        errors: dict[str, list[Decimal]] = {t: [] for t in TRIALS}
        for i in VALIDATION:
            block = development[i]
            for case, _ in COSTS:
                results = {}
                for trial in TRIALS:
                    trained = fit(development[:i], case, trial, block.features[0].at_ms)
                    forecasts = trained.forecast(block.features)
                    pairs = tuple(
                        (p, y.won) for p, y in zip(forecasts, labels(block, case), strict=True)
                    )
                    errors[trial].append(sum(
                        ((Decimal(p) - int(won)) ** 2 for p, won in pairs), Decimal(0),
                    ))
                    results[trial] = dict(
                        fit=trained.record(), forecasts=forecasts, scores=metrics.score(pairs),
                    )
                folds.append(dict(index=i, case=case, results=results))
        decision = rank({k: tuple(v) for k, v in errors.items()})
        # Always audit the reference method and M8's full method, even on abstention.
        audit = tuple(t for t in TRIALS if t in ("prior", "full_all", decision["selected"]))
        cutoff = development[-1].baseline[-1].mature_ms + 1
        frozen = tuple(
            fit(development, case, trial, cutoff).record()
            for case, _ in COSTS for trial in audit
        )
        return dict(
            trials=TRIALS, folds=folds, decision=decision, frozen=frozen,
            cutoff_ms=cutoff, history_sha256=sha(encode([asdict(b) for b in development])),
        )


def recover(lock: bytes, pin: str) -> tuple[Fit, ...]:
    """Recover only the reviewed experiment plan, with no mutable active model."""
    if type(lock) is not bytes or sha(lock) != pin:
        raise ValueError("selection lock mismatch")
    return tuple(
        Fit(r["trial"], r["case"], tuple(r["blocks"]), r["mature_ms"],
            restore(encode(r["state"]), r["sha256"]))
        for r in json.loads(lock)["frozen"]
    )
