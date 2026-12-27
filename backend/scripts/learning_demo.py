"""Reproduce and check the fixed M8 study before displaying any results."""

import json
from typing import Any

from app.learning import run, verify

PIN = "54202340d495bf37b9f94c28d9ade0748fc7701a8862d4722b0f567f9dcf77e1"


def summary(report: dict[str, Any]) -> dict[str, Any]:
    return dict(
        scope="synthetic_offline_forecasts_only", initial_aud=report["initial_aud"],
        report_sha256=PIN, target=report["target"], activation=report["activation"],
        autonomous_learning=report["autonomous_learning"], execution=report["execution"],
        studies={
            case: dict(
                final_scores=study["test"], rollback_verified=study["rollback_verified"],
                drift_alert_blocks=[f["index"] for f in study["folds"]
                                    if f["drift"] and f["drift"]["status"] == "alert"],
            )
            for case, study in report["studies"].items()
        },
    )


def main() -> None:
    raw = run()
    verify(raw, PIN)
    print(json.dumps(summary(json.loads(raw)), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
