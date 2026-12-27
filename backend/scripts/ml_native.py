"""Optional CPU-only library comparison. Run only in the separate audited environment."""

import json
import sys
from decimal import Context, localcontext
from importlib import import_module
from importlib.metadata import version

from app.backtest.design import BASE, STRESS
from app.ml_lab.comparison import compare
from app.ml_lab.design import CALIBRATE, TRAIN, Vector, examples
from app.ml_lab.experiment import replay
from app.ml_lab.forecasts import ADJUST, Scalar, fit_one, validate
from app.ml_lab.ledger import fingerprint
from app.ml_lab.policy import Decision, fit_policy
from scripts.ml_comparison import PIN

PACKAGES = {
    "xgboost-cpu": "3.3.0", "numpy": "2.5.5",
    "scipy": "1.18.1", "narwhals": "2.31.0",
}
ENGINES = ("XGBoost", "XGBoost leaf-wise")


def _fit(name: str, x: tuple[Vector, ...], y: Vector) -> Scalar:
    np = import_module("numpy")
    if name in ENGINES:
        xgb = import_module("xgboost")
        data = xgb.DMatrix(np.asarray(x), label=np.asarray(y), nthread=1)
        tree = ({"max_depth": 2} if name == "XGBoost" else
                {"grow_policy": "lossguide", "max_depth": 0, "max_leaves": 5, "max_bin": 12})
        model = xgb.train({
            "device": "cpu", "tree_method": "hist", **tree, "eta": 0.3,
            "objective": "reg:squarederror", "nthread": 1, "seed": 1212,
            "min_child_weight": 2, "reg_lambda": 1, "base_score": float(np.mean(y)),
        }, data, num_boost_round=8)
        return lambda row: float(model.inplace_predict(np.asarray([row]))[0])
    raise ValueError("unknown library experiment")


def main() -> None:
    if (len(sys.argv) != 1 or sys.platform != "linux" or sys.version_info[:2] != (3, 12)
            or any(version(k) != v for k, v in PACKAGES.items())):
        raise SystemExit("Use the reviewed Linux experiment environment with no arguments.")
    from hashlib import sha256
    from pathlib import Path

    report = Path(__file__).resolve().parents[2] / "frontend" / "src" / "ml.json"
    raw = report.read_bytes().replace(b"\r\n", b"\n")
    if sha256(raw).hexdigest() != PIN:
        raise ValueError("unexpected comparison")
    output = []
    prior: dict[str, tuple[Decision, ...]] = {}
    with localcontext(Context(prec=160)):
        for costs, paired in zip((BASE, STRESS), json.loads(raw)["profiles"], strict=True):
            train = examples(0, TRAIN, costs)
            fits = tuple(fit_one(name, train, _fit) for name in ENGINES)
            q = fit_policy(train)
            ref = examples(TRAIN + ADJUST, CALIBRATE - ADJUST, costs)
            validate(ref, TRAIN + ADJUST, TRAIN + CALIBRATE)
            cases = replay(costs)
            if fingerprint(cases) != paired["evidence"]:
                raise ValueError("evidence mismatch")
            for fitted in fits:
                name = fitted.name
                row, choices = compare(name, fitted, q, ref, cases, prior.get(name), name)
                prior[name] = choices
                output.append({
                    "costs": paired["name"],
                    **{k: row[k] for k in ("name", "sold", "open", "wins", "worst",
                                           "mean", "fixed", "mae", "brier", "drawdown")},
                })
    for item in output:
        print("Synthetic CPU comparison", json.dumps(item, sort_keys=True))


if __name__ == "__main__":
    main()
