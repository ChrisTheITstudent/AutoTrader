"""Offline interventions on a complete shadow journal. Never changes the source."""

import argparse
import json
from collections import Counter
from copy import deepcopy
from decimal import Decimal
from pathlib import Path

from scripts.liquidity_shadow import Comparison, Row, compare, records
from scripts.review_evidence import require

FAULTS = {
    "conflict": {"conflict_veto"},
    "primary_retry": {"missing_book"},
    "backup_retry": {"missing_book"},
    "thin": {"revision", "thin"},
    "stale": {"invalid", "missing_book"},
}


def inject(original: Row, fault: str) -> Row:
    aud = deepcopy(original)
    if fault == "conflict":
        aud["basis"] = "disagreement"
    elif fault == "primary_retry":
        aud["quote_state"] = "retry"
    elif fault == "backup_retry":
        aud["book"]["state"] = "retry"
    elif fault == "thin":
        quote = aud["book"]["quote"]
        quote["bid_qty"] = "0.001"
        require(Decimal(quote["bid"]) * Decimal(quote["bid_qty"]) < 25)
    elif fault == "stale":
        aud["quote"]["event_ms"] = aud["observed_ms"] - 15001
    else:
        raise ValueError("Unknown intervention")
    return aud


def audit(path: Path) -> Row:
    # Bound memory before materialising an untrusted journal.
    rows: list[Row] = []
    for row in records(path):
        require(len(rows) < 1802)
        rows.append(row)
    report = compare(iter(rows))
    require(report["complete"] and report["polls"] == report["scheduled"])
    polls = [row["evidence"] for row in rows[1:-1]]
    observed = Comparison()
    gap_outcomes: Counter[str] = Counter()
    gap_followups: Counter[str] = Counter()
    pending_gap = False
    targets = 0
    reasons: dict[str, Counter[str]] = {fault: Counter() for fault in FAULTS}
    recovery = 0
    violations = 0
    full_windows = 0
    for index, data in enumerate(polls):
        before = deepcopy(observed)
        outcome = observed.sample(data["aud"], data["trade"])
        if pending_gap:
            change = observed.persistence - before.persistence
            require(change.total() == 1)
            gap_followups.update(change)
        if not data["trade"]:
            gap_outcomes[outcome] += 1
        pending_gap = not data["trade"] and outcome == "supported"
        if outcome != "supported":
            continue
        targets += 1
        full_windows += int(index + 2 < len(polls))
        for fault in FAULTS:
            trial = deepcopy(before)
            outcome = trial.sample(inject(data["aud"], fault), data["trade"])
            reasons[fault][outcome] += 1
            violations += int(trial.streak != 0 or outcome not in FAULTS[fault])
            for following in polls[index + 1 : index + 3]:
                recovery += 1
                violations += int(trial.sample(following["aud"], following["trade"]) == "supported")
    require(targets == report["supported_with_trade"] + report["supported_without_trade"])
    require(gap_outcomes.total() == len(polls) - report["baseline_trade"])
    require(gap_followups.total() + int(pending_gap) == report["supported_without_trade"])
    return {
        "gap_outcomes": dict(gap_outcomes),
        "supported_gap_next_poll": dict(gap_followups) | {"pending": int(pending_gap)},
        "observation_only": True,
        "market_passed": report["market_passed"],
        "polls": len(polls),
        "targets": targets,
        "injections": targets * len(FAULTS),
        "rejection_reasons": reasons,
        "recovery_checks": recovery,
        "missing_followups": targets * len(FAULTS) * 2 - recovery,
        "complete_recovery_windows": full_windows,
        "violations": violations,
        "fault_checks_passed": full_windows > 0 and violations == 0,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("journal", type=Path)
    result = audit(parser.parse_args().journal)
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["fault_checks_passed"] else 1)
