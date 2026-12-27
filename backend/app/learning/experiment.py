"""One explicitly requested, finite study. Models never leave the offline replay."""

import json
from dataclasses import asdict, dataclass
from decimal import Context, localcontext
from typing import Any

from app.backtest.replay import sha
from app.influences import DEFAULT
from app.influences.registry import encode
from app.learning import metrics
from app.learning.data import (
    BLOCKS,
    COSTS,
    FEATURES,
    HORIZON,
    LOT,
    Block,
    Features,
    Outcome,
    dataset,
)
from app.learning.model import Model, restore
from app.paper.history import START

DATA_PIN = "6a27771b2b659ee2a5fca75fa0178ac5046123641ab9625f5afe40ce59e6790d"
REFERENCE_PINS = {
    "baseline": "bf8165ec248496affb007d15555e7a56fa6045e538d458d9788b431087e81acc",
    "stress": "46ba69df5f537d24cb2c67be3a1aabafc30942cc1ea75eb40fdf30fee2608b5f",
}
MAX_BYTES = 2 * 1024 * 1024
ZERO = "0.000000000000"
ARMS = ("chance", "prior", "frozen", "challenger", "without_return", "without_book")
PHASES = ("reference", "validation", "validation", "test", "test")
Row = dict[str, Any]


def _labels(block: Block, case: str) -> tuple[Outcome, ...]:
    if case == "baseline":
        return block.baseline
    if case == "stress":
        return block.stress
    raise ValueError("unrecognised cost case")


@dataclass(frozen=True, slots=True)
class Fit:
    case: str
    history_sha256: str
    last_maturity_ms: int
    full: Model
    without_return: Model
    without_book: Model

    def record(self) -> Row:
        result: Row = dict(
            case=self.case, history_sha256=self.history_sha256,
            last_maturity_ms=self.last_maturity_ms,
        )
        for name, model in (
            ("full", self.full), ("without_return", self.without_return),
            ("without_book", self.without_book),
        ):
            raw = model.snapshot()
            result[name] = dict(state=json.loads(raw), sha256=sha(raw))
        return result


def _fit(history: tuple[Block, ...], case: str, before: int) -> Fit:
    # Each fold starts from the same cold model and trains in time order.
    if not 3 <= len(history) <= 6 or type(before) is not int:
        raise ValueError("invalid training prefix")
    full = no_return = no_book = Model()
    records = []
    for index, block in enumerate(history):
        if block.index != index:
            raise ValueError("missing or reordered training block")
        block.check()
        labels = _labels(block, case)
        for obs, y in zip(block.features, labels, strict=True):
            if y.mature_ms >= before:
                raise ValueError("label has not matured before the cutoff")
            first, second = obs.x
            full = full.update(obs.x, y.won)
            no_return = no_return.update((ZERO, second), y.won)
            no_book = no_book.update((first, ZERO), y.won)
            records.append((asdict(obs), asdict(y)))
    return Fit(case, sha(encode(records)), labels[-1].mature_ms, full, no_return, no_book)


def _predict(rows: tuple[Features, ...], reference: Fit, current: Fit) -> tuple[Row, ...]:
    # The interface contains no label, future market, full-run digest or performance field.
    if reference.case != current.case or not rows:
        raise ValueError("incompatible models or missing inputs")
    pin = sha(encode((reference.record(), current.record())))
    predictions = []
    for obs in rows:
        if (
            max(reference.last_maturity_ms, current.last_maturity_ms) >= obs.at_ms
            or not obs.available_ms or max(obs.available_ms) >= obs.at_ms
        ):
            raise ValueError("unavailable prediction inputs")
        first, second = obs.x
        probabilities = dict(
            chance="0.500000000000", prior=current.full.prior(),
            frozen=reference.full.predict(obs.x), challenger=current.full.predict(obs.x),
            without_return=current.without_return.predict((ZERO, second)),
            without_book=current.without_book.predict((first, ZERO)),
        )
        predictions.append(dict(
            at_ms=obs.at_ms, symbol=obs.symbol, case=current.case,
            input_sha256=sha(encode(asdict(obs))), fit_sha256=pin, probabilities=probabilities,
        ))
    return tuple(predictions)


def _pair(
    predictions: tuple[Row, ...], labels: tuple[Outcome, ...], as_of_ms: int,
) -> dict[str, metrics.Rows]:
    for prediction, label in zip(predictions, labels, strict=True):
        if (
            (prediction["at_ms"], prediction["symbol"], prediction["case"])
            != (label.at_ms, label.symbol, label.cost_case)
            or label.mature_ms != label.at_ms + HORIZON or label.mature_ms > as_of_ms
            or set(prediction["probabilities"]) != set(ARMS)
        ):
            raise ValueError("unavailable or mismatched score")
    return {
        arm: tuple((p["probabilities"][arm], y.won)
                   for p, y in zip(predictions, labels, strict=True))
        for arm in ARMS
    }


def _study(blocks: tuple[Block, ...], case: str) -> Row:
    # Block 3 supplies the reference error. Blocks 4 and 5 test expanding prefixes.
    # Both final blocks use exactly the same locked fit, excluding every final outcome.
    fits = {n: _fit(blocks[:n], case, blocks[n].features[0].at_ms) for n in (3, 4, 5, 6)}
    reference = fits[3]
    forecasts = [
        _predict(block.features, reference, fits[min(block.index, 6)]) for block in blocks[3:]
    ]
    checkpoints = {str(n): f.record() for n, f in fits.items()}
    # Drill only. Restore the earlier fit and check predictions on the same observations.
    saved = checkpoints["3"]["full"]
    restored = restore(encode(saved["state"]), REFERENCE_PINS[case])
    for forecast, block in zip(forecasts, blocks[3:], strict=True):
        for pred, obs in zip(forecast, block.features, strict=True):
            if pred["probabilities"]["frozen"] != restored.predict(obs.x):
                raise ValueError("rollback prediction mismatch")

    folds: list[Row] = []
    final: dict[str, metrics.Rows] = {arm: () for arm in ARMS}
    anchor: metrics.Rows = ()
    for phase, block, forecast in zip(PHASES, blocks[3:], forecasts, strict=True):
        labels = _labels(block, case)
        close = block.features[-1].at_ms + HORIZON
        paired = _pair(forecast, labels, close)
        if phase == "reference":
            anchor = paired["frozen"]
        if phase == "test":
            for arm in ARMS:
                final[arm] += paired[arm]
        folds.append(dict(
            phase=phase, index=block.index, train_blocks=min(block.index, 6),
            predictions=forecast, scored_at_ms=close,
            scores={arm: metrics.score(rows) for arm, rows in paired.items()},
            drift=None if phase == "reference" else metrics.drift(anchor, paired["frozen"]),
        ))
    return dict(
        checkpoints=checkpoints, rollback_verified=True, folds=folds,
        test={arm: metrics.score(rows) for arm, rows in final.items()},
    )


def run() -> bytes:
    """No parameters, external files, service registration or persistent state."""
    with localcontext(Context(prec=80)):
        blocks = dataset()
        if tuple(b.index for b in blocks) != tuple(range(BLOCKS)):
            raise ValueError("missing or reordered blocks")
        seen: set[tuple[str, str]] = set()
        for block in blocks:
            block.check()
            vectors = {obs.x for obs in block.features}
            if seen.intersection(vectors):
                raise ValueError("repeated inputs across blocks")
            seen.update(vectors)
        evidence = [asdict(b) for b in blocks]
        if sha(encode(evidence)) != DATA_PIN:
            raise ValueError("unexpected experiment data")
        report = encode(dict(
            format="autotrader.learning.study.v1", source="synthetic",
            initial_aud=str(START), registry_sha256=sha(DEFAULT.export()),
            features=FEATURES, return_divisor=100, quantity=str(LOT),
            target="positive_hypothetical_net_aud", horizon_ms=HORIZON,
            costs={k: asdict(costs) for k, costs in COSTS},
            data_sha256=DATA_PIN, evidence=evidence,
            studies={case: _study(blocks, case) for case, _ in COSTS},
            activation=False, execution=False, autonomous_learning=False, promotion=False,
        ))
        if len(report) > MAX_BYTES:
            raise ValueError("oversized study")
        return report


def verify(report: bytes, expected_sha256: str) -> None:
    """Rebuild every block and forecast. Never load candidate model state from the report."""
    if (
        type(report) is not bytes or not 0 < len(report) <= MAX_BYTES
        or type(expected_sha256) is not str or sha(report) != expected_sha256
    ):
        raise ValueError("study digest mismatch")
    if run() != report:
        raise ValueError("study reproduction failed")
