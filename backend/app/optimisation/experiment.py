"""Run a closed search, lock the decision and only then generate the final blocks."""

import json
from dataclasses import asdict
from decimal import Context, localcontext

from app.backtest.replay import sha
from app.influences import DEFAULT
from app.influences.registry import encode
from app.learning import metrics
from app.learning.data import COSTS, FEATURES, HORIZON, LOT, Block, _block
from app.optimisation.diagnostic import describe
from app.optimisation.schedule import tape
from app.optimisation.search import OFFSET, Row, check_prefix, labels, recover, search
from app.paper.history import START

TAPE_PIN = "c4012b5894a0fc696208a7573373be97f33406da13f28f6f511575594c2441c0"
LOCK_PIN = "265af806807cdb71f566ae65480b952d20970367213575f6e5789cdd41c971b9"
MAX_BYTES = 1024 * 1024


def _audit(lock: bytes, final: tuple[Block, ...]) -> dict[str, Row]:
    if tuple(b.index - OFFSET for b in final) != (6, 7):
        raise ValueError("expected both reserved blocks")
    for block in final:
        block.check()
    evidence: dict[str, Row] = {case: {} for case, _ in COSTS}
    for model in recover(lock, LOCK_PIN):
        predictions = [model.forecast(b.features) for b in final]
        rows: metrics.Rows = ()
        periods = []
        for block, forecasts in zip(final, predictions, strict=True):
            paired = tuple(
                (p, y.won) for p, y in zip(forecasts, labels(block, model.case), strict=True)
            )
            rows += paired
            periods.append(dict(
                index=block.index - OFFSET, forecasts=forecasts, scores=metrics.score(paired),
                quotes=describe(block, model.case, forecasts),
            ))
        evidence[model.case][model.trial] = dict(
            fit_sha256=sha(model.model.snapshot()), periods=periods, scores=metrics.score(rows),
        )
    return evidence


def run() -> bytes:
    """Explicit, parameter-free replay. Only a report leaves the experiment."""
    with localcontext(Context(prec=80)):
        development = tuple(_block(OFFSET + i, tape(i)) for i in range(6))
        lock = encode(search(development))
        if sha(lock) != LOCK_PIN:
            raise ValueError("unexpected development evidence or selection")
        final = tuple(_block(OFFSET + i, tape(i)) for i in (6, 7))
        blocks = development + final
        check_prefix(blocks, 8)
        if sha(encode([b.tape_sha256 for b in blocks])) != TAPE_PIN:
            raise ValueError("unexpected synthetic schedule")
        result = encode(dict(
            format="autotrader.optimisation.v1", source="synthetic", initial_aud=str(START),
            target="positive_hypothetical_net_aud", horizon_ms=HORIZON, quantity=str(LOT),
            registry_sha256=sha(DEFAULT.export()), features=FEATURES, return_divisor=100,
            costs={name: asdict(costs) for name, costs in COSTS},
            tape_sha256=TAPE_PIN, evidence=[asdict(b) for b in blocks],
            distinct_pairs=[len({row.x for row in b.features}) for b in blocks],
            lock_sha256=LOCK_PIN, validation=json.loads(lock), final=_audit(lock, final),
            promotion=False, activation=False, execution=False, autonomous_learning=False,
            credited_learning_days=0, credited_paper_days=0, credited_trades=0,
        ))
        if len(result) > MAX_BYTES:
            raise ValueError("oversized report")
        return result


def verify(report: bytes, expected_sha256: str) -> None:
    """Regenerate the entire study. Never load models or settings from supplied bytes."""
    if (
        type(report) is not bytes or not 0 < len(report) <= MAX_BYTES
        or type(expected_sha256) is not str or sha(report) != expected_sha256
    ):
        raise ValueError("report digest mismatch")
    if run() != report:
        raise ValueError("optimisation reproduction failed")
