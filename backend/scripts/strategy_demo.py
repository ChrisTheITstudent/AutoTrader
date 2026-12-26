"""Rebuild the approved synthetic inputs without accepting a feed or a parameter."""

import json
from typing import Any

from app.strategies import run, verify

PIN = "153684bf5b7f0b38da59cab0718385fdb4c58c88bf243ec1bddbfcd94adcf43c"


def summary(data: dict[str, Any]) -> dict[str, Any]:
    return dict(
        scope="synthetic_offline_only", initial_aud=data["initial_aud"], report_sha256=PIN,
        scored=data["scored"], holdouts=data["holdouts"], uncertainty=data["uncertainty"],
        net_aud={
            w["design"]["name"]: {
                label: {name: trial["performance"]["net_aud"]
                        for name, trial in case["trials"].items()}
                for label, case in w["scenarios"].items()
            } for w in data["windows"]
        },
        selections={
            w["design"]["name"]: {
                label: {rule: [d["selected"] or d["reason"] for d in choices]
                        for rule, choices in case["decisions"].items()}
                for label, case in w["scenarios"].items()
            } for w in data["windows"]
        },
    )


def main() -> None:
    report = run()
    verify(report, PIN)
    print(json.dumps(summary(json.loads(report)), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
