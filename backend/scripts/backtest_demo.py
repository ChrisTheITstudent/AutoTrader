"""Rebuild the reviewed synthetic experiments. No file, feed or account inputs."""

import json
from typing import Any

from app.backtest import run, verify

PINS = {
    "walk_forward": "5c199ae92dea4de3e803079229bc9214ed5df0fe51e9cc3dc3c68d548e71a3db",
    "faults": "cca2cc66e62ef8a6cf6313253cfa4a35345702a79151b893af26d2177adc0090",
}


def summary(walk: dict[str, Any], faults: dict[str, Any]) -> dict[str, Any]:
    return dict(
        scope="synthetic_offline_only", initial_aud=walk["initial_aud"], pins=PINS,
        uncertainty=walk["uncertainty"], coverage=walk["coverage"], scored=walk["scored"],
        holdouts=walk["holdouts"],
        net_aud={
            window["design"]["name"]: {
                label: {arm: t["performance"]["net_aud"] for arm, t in scenario["trials"].items()}
                for label, scenario in window["scenarios"].items()
            } for window in walk["windows"]
        },
        diagnostics={
            name: dict(
                ledger=case["trial"]["status"], stop=case["trial"]["stop_reason"],
                counts=case["trial"]["accounting"]["counts"],
                withheld=sum(r["request"] is None for r in case["observations"]),
                measurement_errors=case["trial"]["performance"]["reasons"],
            ) for name, case in faults["cases"].items()
        },
    )


def main() -> None:
    reports = {}
    for suite, expected in PINS.items():
        raw = run(suite)
        verify(raw, expected, suite=suite)
        reports[suite] = json.loads(raw)
    print(json.dumps(summary(reports["walk_forward"], reports["faults"]), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
