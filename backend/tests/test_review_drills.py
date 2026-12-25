"""Offline reconciliation of original and instrumented outage reports."""

import json
import sys
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest
from test_operational_checks import TS, status

from app.market_data.reference_models import PAIRS, SECONDARY, TERTIARY
from scripts import review_drills as audit
from scripts.reference_drill import Exercises

Row = dict[str, Any]


def report(seconds: int = 1800, *, loss: bool = True) -> Row:
    drills = Exercises(seconds, 15000, 100)
    for elapsed in range(0, seconds * 1000, 2000):
        rows = [status(elapsed, symbol) for symbol in PAIRS]
        if loss and elapsed in (302000, 304000):
            kraken, okx = rows[1]["backup_venues"]
            kraken.update(fresh=False, eligible=False, qualification="trade_stale",
                          trade_ms=TS + elapsed - 31000)
            okx.update(fresh=False, eligible=False, qualification="receipt_stale",
                       received_ms=TS + elapsed - 17000, trade_ms=TS + elapsed - 18000)
        drills.sample({"symbols": rows}, TS + elapsed, elapsed)
    n = seconds // 2
    health = dict.fromkeys(audit.HEALTH, n - (2 if loss else 0))
    return dict(
        requested_seconds=seconds, elapsed_seconds=float(seconds), polls=n, scheduled_polls=n,
        missed_slots=0, healthy_polls=health, drills_passed=not loss, operational_passed=not loss,
        healthy_poll_percent={k: round(v / n * 100, 2) for k, v in health.items()},
        reference_drills=drills.report(),
    )


@pytest.fixture(scope="module")
def sample() -> Row:
    return report()


def test_owner_summary_describes_actual_failure_without_altering_evidence(sample: Row) -> None:
    original = deepcopy(sample)
    summary = audit.review({"market": sample, "private": "do not export"})
    assert sample == original and "private" not in json.dumps(summary)
    assert summary["seconds"] == 1800 and summary["any_symbol_without_backup_polls"] == 2
    assert summary["symbols"]["BTCUSDT"]["no_backup_polls"] == 0
    assert summary["symbols"]["ETHUSDT"]["eligible_polls"] == {SECONDARY: 898, TERTIARY: 898}
    failure, = summary["failed_drills"]
    assert failure["period"] == 2 and failure["symbol"] == "ETHUSDT"
    assert failure["armed_ms"] == 300000 and failure["primary_recovery_ms"] == 6000
    first = failure["first_unavailable"]
    assert first["reason"] == "no_fresh_price" and first["since_loss_ms"] == 2000
    assert first["venues"][TERTIARY]["receipt_age_ms"] == 17000


def test_legacy_hour_never_infers_missing_snapshot_or_recovery_timestamps() -> None:
    market = report(3600)
    for period in market["reference_drills"]:
        for row in period.values():
            for key in audit.DETAILS:
                del row[key]
    result = audit.review(market)
    assert result["periods"] == 12 and not result["detailed"]
    failure, = result["failed_drills"]
    assert failure.keys().isdisjoint(audit.DETAILS)
    assert failure["unavailable_polls"] == {"no_fresh_price": 2}


@pytest.mark.parametrize("field,value", [
    ("polls", True), ("missed_slots", False), ("scheduled_polls", 899),
    ("requested_seconds", 1800.0), ("elapsed_seconds", False),
    ("drills_passed", True), ("drills_passed", 0), ("operational_passed", True),
    ("healthy_polls.secondary_ready", 899), ("healthy_polls.kraken_ready", True),
    ("healthy_poll_percent.okx_ready", 100.0), ("reference_drills", []),
    ("drill.passed", True), ("drill.polls", 149), ("drill.both_eligible_polls", 149),
    ("drill.no_backup_polls", 1), ("drill.eligible_polls.okx_spot", 149),
    ("drill.ineligible_reasons", {"okx_spot/invented": 2, "kraken_spot/trade_stale": 2}),
    ("drill.eligible_polls.bad_source", 1), ("drill.fallback_polls", {"okx_spot": 4}),
    ("drill.fallback_polls", {"okx_spot": False}), ("drill.fallback_polls", {"unknown": 2}),
    ("drill.unavailable_polls", {"no_fresh_price": 0}), ("drill.armed_ms", None),
    ("drill.armed_ms", 299999), ("drill.restore_ms", 309999),
    ("drill.primary_recovery_ms", 6001), ("drill.recovered_ms", None),
    ("drill.first_unavailable", None), ("first.since_loss_ms", 10000),
    ("first.since_loss_ms", 1000), ("first.since_loss_ms", 8000),
    ("drill.fallback_polls", {}), ("healthy_polls.reference", 901),
    ("first.reason", "secondary_not_qualified"), ("first.venues", {}),
    ("okx.trade_age_ms", None), ("okx.receipt_age_ms", 14000), ("okx.receipt_age_ms", True),
    ("okx.drill_before_decision", "receipt_stale"),
    ("okx.drill_before_decision", "qualified"), ("okx.service", "clock_skew"),
    ("okx.extra", "unsafe"),
])
def test_contradictions_are_not_drill_failures(sample: Row, field: str, value: Any) -> None:
    market = deepcopy(sample)
    drill = market["reference_drills"][1]["ETHUSDT"]
    first = drill["first_unavailable"]
    path = field.split(".")
    sections = {"drill": drill, "first": first, "okx": first["venues"][TERTIARY]}
    parent = sections[path.pop(0)] if path[0] in sections else market
    for key in path[:-1]:
        parent = parent[key]
    parent[path[-1]] = value
    with pytest.raises(ValueError):
        audit.review(market)


def test_one_missing_slot_can_shorten_both_exercises() -> None:
    market = report(loss=False)
    market.update(polls=899, missed_slots=1, healthy_polls=dict.fromkeys(audit.HEALTH, 899))
    for row in market["reference_drills"][0].values():
        row.update(polls=149, eligible_polls={SECONDARY: 149, TERTIARY: 149},
                   both_eligible_polls=149, fallback_polls={SECONDARY: 3})
    assert not audit.review(market)["failed_drills"]


def test_opposite_venues_can_cover_symbols_without_a_common_venue() -> None:
    market = report(loss=False)
    market.pop("healthy_poll_percent")
    for period in market["reference_drills"]:
        for symbol, active, idle in (("BTCUSDT", SECONDARY, TERTIARY),
                                     ("ETHUSDT", TERTIARY, SECONDARY)):
            period[symbol].update(
                both_eligible_polls=0, eligible_polls={active: 150},
                ineligible_reasons={idle + "/trade_stale": 150}, fallback_polls={active: 4},
            )
    market["healthy_polls"].update(kraken_ready=0, okx_ready=0)
    assert audit.review(market)["any_symbol_without_backup_polls"] == 0
    btc = market["reference_drills"][0]["BTCUSDT"]
    btc["fallback_polls"] = {TERTIARY: 4}
    with pytest.raises(ValueError):
        audit.review(market)
    # Independent agreement histories allow a fresh, locally unqualified venue.
    btc["ineligible_reasons"] = {TERTIARY + "/awaiting_agreement": 150}
    assert audit.review(market)["any_symbol_without_backup_polls"] == 0
    market["healthy_polls"]["okx_ready"] = 1
    with pytest.raises(ValueError):
        audit.review(market)


def test_cli_exits_and_duplicate_keys(
    tmp_path: Path, sample: Row, monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "market.out"
    monkeypatch.setattr(sys, "argv", ["review_drills", str(path)])
    path.write_text(json.dumps(report(loss=False)), encoding="utf-8")
    assert audit.main() == 0
    text = json.dumps(sample)
    path.write_text(text, encoding="utf-8")
    assert audit.main() == 1
    path.write_text('{"polls": 900, ' + text[1:], encoding="utf-8")
    assert audit.main() == 2


def test_shared_outage_clock_and_independent_recovery() -> None:
    market = report(loss=False)
    eth = market["reference_drills"][0]["ETHUSDT"]
    eth["recovered_ms"] += 2000
    eth["primary_recovery_ms"] += 2000
    assert not audit.check_market_drills(market)["failed_drills"]
    eth["fallback_polls"] = {SECONDARY: 3}
    with pytest.raises(ValueError):
        audit.check_market_drills(market)
    eth["fallback_polls"] = {SECONDARY: 4}
    eth["restore_ms"] += 1
    eth["recovered_ms"] += 1
    with pytest.raises(ValueError):
        audit.check_market_drills(market)


def test_age_can_expire_between_service_and_drill(sample: Row) -> None:
    market = deepcopy(sample)
    row = market["reference_drills"][1]["ETHUSDT"]
    first = row["first_unavailable"]
    venue = first["venues"][TERTIARY]
    row["eligible_polls"][TERTIARY] += 1
    row["ineligible_reasons"][TERTIARY + "/receipt_stale"] -= 1
    row["no_backup_polls"] -= 1
    venue.update(service="qualified", drill_before_decision="receipt_stale", receipt_age_ms=15001)
    for k in ("okx_ready", "secondary_ready"):
        market["healthy_polls"][k] += 1
        market["healthy_poll_percent"][k] = round(899 / 900 * 100, 2)
    assert len(audit.check_market_drills(market)["failed_drills"]) == 1


def test_nested_substitute_for_a_market_is_rejected(sample: Row) -> None:
    with pytest.raises(ValueError):
        audit.check_market_drills(dict(sample, market=report(loss=False)))
