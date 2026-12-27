"""Print only a fully reproduced synthetic search summary."""

import json
from typing import Any

from app.optimisation import run, verify

PIN = "157e6abaa87ae78129a0740731d96d9a20c10019605fccadb29f5cd9733bb51b"


def summary(report: dict[str, Any]) -> dict[str, Any]:
    return dict(
        scope="synthetic_offline_optimisation_only", initial_aud=report["initial_aud"],
        report_sha256=PIN, lock_sha256=report["lock_sha256"],
        decision=report["validation"]["decision"], promotion=report["promotion"],
        execution=report["execution"], autonomous_learning=report["autonomous_learning"],
        credited_learning_days=report["credited_learning_days"],
        credited_paper_days=report["credited_paper_days"],
        credited_trades=report["credited_trades"],
        final={
            case: {
                trial: dict(
                    scores=result["scores"],
                    hypothetical_quotes=[dict(
                        index=p["index"], selected=p["quotes"]["selected"],
                        net_aud=p["quotes"]["net_aud"], abstained=p["quotes"]["abstained"],
                    ) for p in result["periods"]],
                )
                for trial, result in trials.items()
            }
            for case, trials in report["final"].items()
        },
    )


def main() -> None:
    raw = run()
    verify(raw, PIN)
    print(json.dumps(summary(json.loads(raw)), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
