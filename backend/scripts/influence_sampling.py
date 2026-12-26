"""Reproduce the fixed offline M5 experiment and show the BTC three-trade example."""

import hashlib
import json
from typing import Any

from app.influences.fixture import Scenario
from app.influences.sampling import compare

# Reviewed inputs and receipts are part of the experiment. Do not silently repin a change.
_EXPECTED = {
    0: "de50b3707dfe89ffb99991e0404cb755c9fe98752d561412026d424dc4067045",
    30: "8f82c30fb41d8e49fd6da5bfb574581353a661cb094f82659395d20af3593b75",
}


def _summary(seconds: int) -> dict[str, Any]:
    raw = compare(Scenario(seconds))
    digest = hashlib.sha256(raw).hexdigest()
    if digest != _EXPECTED[seconds]:
        raise ValueError("unexpected synthetic sampling result")
    comparison = json.loads(raw)
    source = next(
        s for s in comparison["inventory"]
        if s["symbol"] == "BTCUSDT" and s["stream"] == "trade"
    )
    schedules = []
    for run in comparison["runs"]:
        result = next(
            r for r in run["results"] if r["symbol"] == "BTCUSDT" and r["key"] == "vwap_3"
        )
        schedules.append({
            "interval_seconds": run["interval_seconds"],
            "samples": len(run["times_ms"]), "usable": result["available"],
            "withheld": result["withheld"], "trades_used": len(result["used_ids"]),
            "withheld_only": len(result["withheld_only_ids"]),
            "unselected": len(result["unselected_ids"]),
            "recovery": result["recovery"],
        })
    return {
        "gap_seconds": seconds, "comparison_sha256": digest,
        "received": len(source["received_ids"]), "missing": len(source["missing_ids"]),
        "schedules": schedules,
    }


def main() -> None:
    cases = [_summary(seconds) for seconds in (0, 30)]
    print(json.dumps({
        "scope": "m5_synthetic_sampling", "verified": True,
        "example": "BTCUSDT vwap_3", "cases": cases,
    }, sort_keys=True))


if __name__ == "__main__":
    main()
