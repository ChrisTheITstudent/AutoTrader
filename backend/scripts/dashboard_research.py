"""Rebuild the dashboard's static M9 summary from the approved synthetic study."""

import hashlib
import json
from decimal import Context, Decimal, localcontext
from typing import Any

from app.optimisation import run
from scripts.optimisation_demo import PIN

Row = dict[str, Any]


def _weights(period: str, state: Row, scores: Row) -> Row:
    price, book = state["slopes"]
    return dict(period=period, seen=state["seen"], price=float(price), book=float(book),
                bias=float(state["bias"]), brier=float(scores["brier"]))


def _choices(data: Row, case: str) -> list[Decimal]:
    # Under "same", retain the baseline choices and reprice only the outcomes.
    method = "stress" if case == "refit" else "baseline"
    costs = "baseline" if case == "baseline" else "stress"
    values: list[Decimal] = []
    for period in data["final"][method]["full_all"]["periods"]:
        labels = data["evidence"][period["index"]][costs]
        by_key = {(y["at_ms"], y["symbol"]): Decimal(y["net_aud"]) for y in labels}
        values.extend(by_key[x["at_ms"], x["symbol"]] for x in period["quotes"]["instants"]
                      if x["symbol"] is not None)
    return values


def summary(raw: bytes) -> Row:
    if hashlib.sha256(raw).hexdigest() != PIN:
        raise ValueError("unexpected M9 study")
    data = json.loads(raw)
    validation = data["validation"]
    decision = validation["decision"]
    final = data["final"]
    weights = []
    for fold in validation["folds"]:
        if fold["case"] == "baseline":
            result = fold["results"]["full_all"]
            weights.append(_weights(str(fold["index"]), result["fit"]["state"], result["scores"]))
    frozen = next(r for r in validation["frozen"]
                  if r["case"] == "baseline" and r["trial"] == "full_all")
    scores = final["baseline"]["full_all"]["scores"]
    weights.append(_weights("6-7", frozen["state"], scores))
    # Display means only. Selection is already locked using exact sums in M9.
    with localcontext(Context(prec=80)):
        trials = []
        for name in validation["trials"]:
            errors = decision["trials"][name]
            trials.append(dict(
                id=name, baseline=float(Decimal(errors["baseline_sse"]) / 72),
                stress=float(Decimal(errors["stress_sse"]) / 72),
                worst=float(Decimal(errors["worst_fold_sse"]) / 24),
            ))
        choices = {k: _choices(data, k) for k in ("baseline", "same", "refit")}
        totals = {k: sum(values, Decimal(0)) for k, values in choices.items()}
        return dict(
            source=data["source"], sha256=PIN, lock=data["lock_sha256"],
            selected=decision["selected"], features=data["features"],
            samples=sum(len(b["features"]) for b in data["evidence"]),
            trained=frozen["state"]["seen"], heldOut=scores["n"],
            trials=trials, weights=weights, reversals=[4, 6],
            final={k: dict(prior=float(v["prior"]["scores"]["brier"]),
                           full=float(v["full_all"]["scores"]["brier"])) for k, v in final.items()},
            counts={k: len(v) for k, v in choices.items()},
            quotes={k: format(v, ".8f") for k, v in totals.items()},
            signReversal=totals["baseline"] * totals["same"] < 0,
        )


if __name__ == "__main__":
    print(json.dumps(summary(run()), indent=2))
