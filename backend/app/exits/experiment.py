"""Generate matched exit trials. No file ingestion, live services or model promotion."""

from dataclasses import asdict
from decimal import Context, Decimal, localcontext
from typing import Any

from app.backtest.design import BASE, STRESS
from app.backtest.replay import sha
from app.paper.history import encode
from app.paper.replay import Costs

from .learner import Model, fit, score
from .paths import CUTOFF, HOLDOUT, PRACTICE, REVIEWS, window
from .replay import Episode, episode
from .rules import POLICIES, Reading, review

Row = dict[str, Any]


def decide(readings: tuple[Reading, ...], policy: str, model: Model) -> list[Row]:
    """The model and review stream cannot access the eventual exit outcomes."""
    if policy not in POLICIES or tuple(r.at for r in readings) != REVIEWS:
        raise ValueError("incomplete exit comparison")
    log: list[Row] = []
    if policy != "Hold":
        for reading in readings:
            entry = review(policy, reading, model)
            log.append(entry)
            if entry["action"] == "Sell":
                break
    return log


def project(case: Episode, model: Model) -> Row:
    if case.origin < model.cutoff:
        raise ValueError("training case in evaluation")
    runs = []
    for policy in POLICIES:
        reviews = decide(case.readings, policy, model)
        result = case.sales[len(reviews) - 1] if reviews else case.hold
        if reviews and (result.request != reviews[-1]["at"] or reviews[-1]["action"] != "Sell"):
            raise ValueError("unmatched exit")
        peak = max(value for _, value in case.points)
        status = "Held" if not reviews else "Unfilled" if result.fill is None else "Sold"
        capture = None
        if result.realised is not None and peak > 0:
            capture = format(100 * result.realised / peak, ".4f")
        runs.append(
            dict(
                policy=policy,
                request=result.request,
                fill=result.fill,
                status=status,
                net=format(result.net, "f"),
                realised=None if result.realised is None else format(result.realised, "f"),
                fees=format(result.fees, "f"),
                peak=format(peak, "f"),
                capture=capture,
                drawdown=format(result.drawdown, "f"),
                journal=result.journal,
                reviews=reviews,
            )
        )
    return dict(
        name=case.name,
        symbol=case.symbol,
        entry=case.entry,
        quantity="0.060",
        basis=format(case.basis, "f"),
        evidence=case.seal,
        origin=case.origin,
        points=[dict(at=t, net=format(n, "f")) for t, n in case.points],
        runs=runs,
    )


def summary(cases: list[Row]) -> list[Row]:
    if tuple(case["name"] for case in cases) != tuple(name for name, _ in HOLDOUT):
        raise ValueError("missing or reordered exit cases")
    if any(tuple(r["policy"] for r in case["runs"]) != POLICIES for case in cases):
        raise ValueError("incomplete policy matrix")
    n = len(cases)
    fixed = [Decimal(c["runs"][0]["net"]) for c in cases]
    result = []
    for i, policy in enumerate(POLICIES):
        group = [c["runs"][i] for c in cases]
        values = [Decimal(r["net"]) for r in group]
        differences = [a - b for a, b in zip(values, fixed, strict=True)]
        fees = sum(Decimal(r["fees"]) for r in group)
        drawdown = max(Decimal(r["drawdown"]) for r in group)
        result.append(
            dict(
                policy=policy,
                cases=n,
                sold=sum(r["status"] == "Sold" for r in group),
                wins=sum(net > 0 for net in values),
                ahead=sum(x > 0 for x in differences),
                behind=sum(x < 0 for x in differences),
                mean=format(sum(values) / n, ".10f"),
                delta=format(sum(differences) / n, ".10f"),
                fees=format(fees / n, ".11f"),
                drawdown=format(drawdown, ".8f"),
                worst=format(min(values), "f"),
            )
        )
    return result


def _profile(costs: Costs) -> Row:
    n = len(PRACTICE)
    training = tuple(episode(window(i), costs) for i in range(n))
    train = tuple(s for i, case in enumerate(training) for s in case.pairs(i))
    if len(train) != n * (len(REVIEWS) - 1):
        raise ValueError("unmatched practice labels")
    model = fit(train, CUTOFF)
    frozen = sha(encode(asdict(model)).encode("ascii"))
    # Freeze before constructing any held-out prices. Each alternative is an
    # independent M4 replay. Identical requests share the exact verified result.
    held = tuple(episode(window(i), costs) for i in range(n, n + len(HOLDOUT)))
    scenarios = [project(case, model) for case in held]
    test = tuple(s for i, case in enumerate(held, n) for s in case.pairs(i))
    metrics = score(model, test)
    metrics["unpaired"] = len(held) * (len(REVIEWS) - 1) - len(test)
    if frozen != sha(encode(asdict(model)).encode("ascii")):
        raise ValueError("model changed during evaluation")
    return dict(
        name="Baseline" if costs == BASE else "Stress",
        latency=costs.latency_ms,
        feeBps=costs.taker_bps,
        ml=metrics,
        model=frozen,
        labels=sha(encode([asdict(s) for s in (*train, *test)]).encode("ascii")),
        evidence=sha(encode([asdict(c) for c in (*training, *held)]).encode("ascii")),
        scenarios=scenarios,
        summary=summary(scenarios),
    )


def run() -> str:
    """Rebuild the versioned dashboard projection with deterministic decimal arithmetic."""
    with localcontext(Context(prec=160)):
        profiles = [_profile(costs) for costs in (BASE, STRESS)]
        for a, b in zip(profiles[0]["scenarios"], profiles[1]["scenarios"], strict=True):
            if a["evidence"] != b["evidence"]:
                raise ValueError("unmatched cost profiles")
        return (
            encode(
                dict(
                    version=1,
                    source="synthetic",
                    initial="50.00",
                    credit=0,
                    cutoff=CUTOFF,
                    profiles=profiles,
                )
            )
            + "\n"
        )
