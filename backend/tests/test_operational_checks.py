import asyncio
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest

from app.db import Base, make_engine
from app.market_data import reference_feed
from app.market_data.models import FeedError
from app.market_data.reference_feed import SecondaryWorker
from app.market_data.reference_models import PRIMARY, SECONDARY, TERTIARY, PriceObservation
from app.market_data.source import now_ms
from scripts import acceptance
from scripts.reference_drill import Drill, Exercises

TS = 1800000000000


def status(elapsed: int, symbol: str = "BTCUSDT") -> dict[str, Any]:
    stamp = TS + elapsed
    trade = {"trade_id": stamp, "trade_ms": stamp, "received_ms": stamp, "price": "100"}
    base = symbol[:3]
    return {
        "symbol": symbol,
        "primary_fresh": True,
        "selected": {
            **trade,
            "source": PRIMARY,
            "symbol": symbol,
            "venue_symbol": symbol,
            "base_asset": base,
            "quote_asset": "USDT",
            "kind": "aggregate_trade",
        },
        "backup_venues": [
            {
                **trade,
                "source": SECONDARY,
                "fresh": True,
                "eligible": True,
                "venue_symbol": "XBTUSDT" if base == "BTC" else "ETHUSDT",
            },
            {
                **trade,
                "source": TERTIARY,
                "fresh": True,
                "eligible": True,
                "venue_symbol": base + "-USDT",
            },
        ],
    }


def test_switch_and_recovery_never_mutate_live_selection() -> None:
    drill = Drill("BTCUSDT", 15000, 100)
    for t in range(0, 20000, 2000):
        row = status(t)
        if t >= 6000:
            row["backup_venues"][0].update(fresh=False, eligible=False, qualification="trade_stale")
        original = deepcopy(row)
        drill.sample(row, TS + t, t)
        assert original == row
    report = drill.report()
    assert report["passed"] and report["primary_recovery_ms"] == 6000
    assert report["fallback_polls"] == {SECONDARY: 2, TERTIARY: 2}
    assert report["both_eligible_polls"] == 3


@pytest.mark.parametrize("fault", ["disagreement", "offline", "short", "no_recovery"])
def test_drill_rejects_missing_evidence(fault: str) -> None:
    drill = Drill("BTCUSDT", 15000, 100)
    for t in range(0, 20000, 2000):
        row = status(t)
        if fault == "disagreement" and t == 4000:
            row["backup_venues"][0]["price"] = "110"
        if fault == "offline":
            for venue in row["backup_venues"]:
                venue.update(eligible=False, fresh=False, qualification="trade_stale")
        if fault == "short" and 2000 < t < 10000:
            continue
        if fault == "no_recovery" and t >= 10000:
            row["selected"] = None
        drill.sample(row, TS + t, t)
    assert not drill.report()["passed"]


def test_periods_cannot_reuse_earlier_agreements() -> None:
    exercises = Exercises(1800, 15000, 100)
    with pytest.raises(RuntimeError):
        exercises.sample({"symbols": [status(0)] * 2}, TS, 0)
    for t in range(0, 20000, 2000):
        exercises.sample({"symbols": [status(t), status(t, "ETHUSDT")]}, TS + t, t)
    periods = exercises.report()
    assert len(periods) == 6
    assert all(s["passed"] for s in periods[0].values())
    assert not periods[1]["BTCUSDT"]["passed"]


@pytest.mark.parametrize("reject", [False, True])
def test_kraken_early_refresh_and_expiry(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    reject: bool,
) -> None:
    class Source:
        checks = 0
        initial = now_ms()

        async def discover(self, symbol: str) -> None:
            self.checks += 1
            if self.checks == 2:
                started.set()
                await resume.wait()
                if reject:
                    raise FeedError("suspended")

        async def fetch(self, symbol: str) -> PriceObservation:
            t = now_ms()
            return PriceObservation(
                SECONDARY,
                symbol,
                "XBTUSDT",
                "BTC",
                "USDT",
                "trade",
                self.checks,
                self.initial,
                t,
                "1",
            )

    async def test() -> None:
        engine = make_engine(f"sqlite:///{tmp_path / 'kraken.db'}")
        Base.metadata.create_all(engine)
        worker = SecondaryWorker(engine, Source(), "BTCUSDT")
        task = asyncio.create_task(worker.run())
        try:
            async with asyncio.timeout(4):
                while worker.observation is None:
                    await asyncio.sleep(0.01)
                clock.monotonic.return_value = worker.metadata_until - 15
                await started.wait()
                assert worker.available(now_ms(), 15000)
                clock.monotonic.return_value = worker.metadata_until
                assert worker.available(now_ms(), 15000) is None
                resume.set()
                while not worker.failures and (
                    worker.observation is None or worker.observation.trade_id != 2
                ):
                    await asyncio.sleep(0.01)
                assert bool(worker.available(now_ms(), 15000)) is not reject
                assert worker.failures == int(reject)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            engine.dispose()

    started, resume = asyncio.Event(), asyncio.Event()
    monkeypatch.setattr(reference_feed, "POLL_SECONDS", 0.05)
    from unittest.mock import Mock

    clock = Mock()
    clock.monotonic.return_value = 1000.0
    monkeypatch.setattr(reference_feed, "time", clock)
    asyncio.run(test())


def evidence() -> dict[str, Any]:
    return {
        "system": "Windows",
        "stale_seconds": 15,
        "deviation_bps": 100,
        "final_quality_counters": {"candle_gap_flag": False, "unrepaired_trade_gaps": 0},
        "python": "3.12.8",
        "requested_seconds": 1800,
        "elapsed_seconds": 1801,
        "polls": 900,
        "passed": True,
        "operational_passed": True,
        "aud_trade_source_polls": {"kraken_spot": 790, "independent_reserve": 65},
        "midpoint_selected_polls": 45,
        "aud_backup_fresh_polls": {"independent_reserve": 125},
        "aud_evidence": {
            "polls": 900,
            "outcomes": {"primary": 790, "backup": 65, "all_observing_none_fresh": 45},
            "backup_selected_polls": {"independent_reserve": 65},
            "fresh_polls": {"kraken_spot": 790, "independent_reserve": 125},
            "observing_polls": dict.fromkeys(acceptance.AUD_VENUES, 900),
        },
        "healthy_polls": dict.fromkeys(acceptance.REQUIRED, 855)
        | {
            "aud": 900,
            "aud_stream_connected": 895,
            "quote_primary": 840,
            "aud_quote": 840,
            "quote_backup": 16,
            "quote_usable": 856,
            "book_fresh": 880,
        },
        "quote_gate_passed": True,
        "aud_transport_polls": {"rest": 740, "stream": 50},
        "aud_five_minute_windows": [
            {"polls": 150, "trade": 142 + i % 2, "midpoint": 8 - i % 2, "unavailable": 0}
            for i in range(6)
        ],
        "live_execution_enabled": False,
        "paper_execution_enabled": False,
        "learning_enabled": False,
        "warmup_passed": True,
        "sampling_coverage_passed": True,
        "archive_quality_passed": True,
        "trade_only_aud_gate_passed": True,
        "drills_passed": True,
        "reference_drills": [
            {
                s: {
                    "polls": 150,
                    "passed": True,
                    "fallback_polls": {TERTIARY: 4},
                    "primary_recovery_ms": 6000,
                    "unavailable_polls": {},
                }
                for s in acceptance.SYMBOLS
            }
            for _ in range(6)
        ],
        "archive_replay": {
            s: {
                "verified": True,
                "streams_present": True,
                "full_minutes_complete": True,
                "counts": {
                    "kraken_spot/aud_quote": 4,
                    "independent_reserve/aud_quote": 4,
                    "btc_markets/aud_venue": 1,
                    "coinjar/aud_venue": 2,
                    "okx_spot/aud_venue": 1,
                    "independent_reserve/aud_venue": 2,
                },
                "expected_full_minutes": 30,
                "missing_open_ms": [],
                "missing_internal_minutes": 0,
                "missing_internal_trade_ids": 0,
                "start_ms": TS,
                "end_ms": TS + 1800000,
                "events": 600,
                "segments": [
                    {"start_ms": TS + i * 300000, "end_ms": TS + (i + 1) * 300000, "events": 100}
                    for i in range(6)
                ],
            }
            for s in acceptance.SYMBOLS
        },
    }


def test_independent_thresholds_and_continuity() -> None:
    report = evidence()
    assert acceptance.assess(report) == []
    report["healthy_polls"]["aud_trade"] -= 1
    report["reference_drills"][2]["ETHUSDT"]["primary_recovery_ms"] = 1
    report["archive_replay"]["BTCUSDT"]["segments"][0]["end_ms"] -= 1
    report["live_execution_enabled"] = True
    report["system"] = "Linux"
    assert set(acceptance.assess(report)) == {
        "host",
        "execution_safeguards",
        "aud_trade",
        "aud_provenance",
        "BTCUSDT_segments",
        "ETHUSDT_recovery",
    }


def test_historical_owner_report_cannot_substitute_for_current_timing():
    report = evidence()
    assert acceptance.assess(report) == []
    report.update(scheduled_polls=900, missed_slots=0)
    assert acceptance.assess(report) == []
    assert acceptance.assess(report, require_timing=True) == ["sampling_evidence"]
    report.update(
        max_collection_seconds=0.021,
        max_poll_interval_seconds=2.015,
        poll_timing={
            "max_ms": {
                "wake_lag": 1, "safety": 1, "candles": 3, "micro": 3, "depth": 1,
                "aud": 4, "reference": 2, "drills": 2, "collection": 20.999,
                "db_file_scan": 2, "post_collection": 4, "journal_write": 2,
            },
            "skipped_after_work": 0, "skipped_at_wake": 0, "omitted_missed_slots": 0,
            "gaps": [],
        },
    )
    assert acceptance.assess(report, require_timing=True) == []
    report["poll_timing"]["skipped_at_wake"] = 1
    assert acceptance.assess(report) == ["sampling_evidence"]


@pytest.mark.parametrize(
    "change",
    [
        {"scheduled_polls": 900}, {"missed_slots": 0}, {"poll_timing": None},
        {"scheduled_polls": 899, "missed_slots": 0},
        {"scheduled_polls": 900, "missed_slots": False},
        {"scheduled_polls": 900, "missed_slots": 1},
        {"max_poll_interval_seconds": float("inf")}, {"max_collection_seconds": -0.1},
    ],
)
def test_reject_inconsistent_owner_sampling(change):
    assert acceptance.assess(evidence() | change) == ["sampling_evidence"]


@pytest.mark.parametrize("elapsed", [1799.999, 1860, 2000, float("nan"), float("inf"), True])
def test_owner_duration_matches_journal_bound(elapsed):
    assert acceptance.assess(evidence() | {"elapsed_seconds": elapsed}) == ["duration"]


@pytest.mark.parametrize(
    "dirty,branch,remote", [("M app/main.py", "main", "a"), ("", "feature", "a"), ("", "main", "b")]
)
def test_checkout_must_match(monkeypatch: pytest.MonkeyPatch, dirty: str, branch: str, remote: str):
    def fake_git(*args: str) -> str:
        return {
            "HEAD": "a",
            "--show-current": branch,
            "--porcelain": dirty,
            "refs/remotes/origin/main": remote,
        }[args[-1]]

    monkeypatch.setattr(acceptance, "git", fake_git)
    with pytest.raises(ValueError):
        acceptance.revision()


@pytest.mark.parametrize("code", [0, 1])
def test_windows_runner_isolation_and_evidence(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    code: int,
) -> None:
    import json
    import subprocess
    from types import SimpleNamespace

    monkeypatch.setattr(acceptance, "BACKEND", tmp_path)
    monkeypatch.setattr(acceptance, "revision", lambda: "a" * 40)
    monkeypatch.setattr(acceptance.platform, "system", lambda: "Windows")
    monkeypatch.setattr(
        acceptance,
        "sys",
        SimpleNamespace(
            version_info=(3, 12),
            executable="python",
            stderr=acceptance.sys.stderr,
        ),
    )
    monkeypatch.setenv("AUTOTRADER_DATABASE_URL", "ignore")
    monkeypatch.setenv("PYTHONPATH", "ignore")
    commands = []

    def fake(args: list[str], **options: Any) -> Any:
        assert "AUTOTRADER_DATABASE_URL" not in options["env"]
        assert "PYTHONPATH" not in options["env"]
        commands.append(args)
        return subprocess.CompletedProcess(args, code, stdout=json.dumps(evidence()))

    monkeypatch.setattr(acceptance.subprocess, "run", fake)
    assert acceptance.main() == code
    assert "--require-hashes" in commands[1] and "--isolated" in commands[1]
    assert "1800" in commands[2] and "--journal" in commands[2]
    assert not Path(commands[0][-1]).exists()
    (report,) = (tmp_path / "logs").glob("m2-*.json")
    assert json.loads(report.read_text())["owner_check_passed"] is (code == 0)


def test_acceptance_reconciles_kraken_transports_and_windows():
    report = evidence()
    report["aud_transport_polls"]["stream"] += 1
    report["aud_five_minute_windows"][1]["trade"] += 1
    assert set(acceptance.assess(report)) == {"aud_transport", "aud_windows"}
    report = evidence()
    report["healthy_polls"]["aud_stream_connected"] = 0
    assert acceptance.assess(report) == ["aud_transport"]


@pytest.mark.parametrize(
    "field,key,value",
    [
        ("outcomes", "primary", 791),
        ("outcomes", "unknown", 0),
        ("backup_selected_polls", "independent_reserve", 64),
        ("observing_polls", "kraken_spot", 789),
        ("fresh_polls", "independent_reserve", 126),
        ("fresh_polls", "coinjar", False),
        ("observing_polls", "okx_spot", -1),
    ],
)
def test_reject_inconsistent_evidence(field, key, value):
    report = evidence()
    report["aud_evidence"][field][key] = value
    assert acceptance.assess(report) == ["aud_evidence"]


@pytest.mark.parametrize(
    "changes",
    [
        {"quote_usable": 855, "quote_backup": 15},
        {"quote_backup": 17},
        {"quote_primary": 841, "quote_backup": 15},
        {"book_fresh": 0},
        {"book_fresh": False},
        {"aud_quote": 890},
    ],
)
def test_strict_quote_threshold_and_attribution(changes):
    report = evidence()
    report["healthy_polls"].update(changes)
    assert acceptance.assess(report) == ["quote_coverage"]


def test_offline_owner_review_rechecks_evidence_and_commit():
    from scripts.review_evidence import owner_failures

    report = evidence()
    owner = dict(commit="a" * 40, evidence=report, owner_check_passed=True, failures=[])
    assert owner_failures(owner, report, "a" * 40) == []
    with pytest.raises(ValueError):
        owner_failures(owner, report, "b" * 40)
    with pytest.raises(ValueError):
        owner_failures(owner, report | {"polls": 899}, "a" * 40)
    report["system"] = "Linux"
    assert "host" in owner_failures(owner, report, "a" * 40)
    owner["owner_check_passed"] = False
    assert "owner_runner" in owner_failures(owner, report, "a" * 40)


def test_owner_age_review():
    from scripts.review_aud_gaps import diagnose

    market = evidence()
    market.update(
        scheduled_polls=900, missed_slots=0, aud_disagreement_polls=0, aud_conflict_counts={}
    )
    ages = {venue: {"event_old": 45} for venue in acceptance.AUD_VENUES}
    market["aud_evidence"]["gap_age_counts"] = ages
    windows = [
        dict(polls=150, aud_trade=142 + i % 2, quote_usable=143 - int(i < 2)) for i in range(6)
    ]
    owner = dict(commit="a" * 40, market=market, journal_review=dict(windows=windows))
    report = diagnose(owner, "a" * 40)
    assert report["trade_shortfall"] == report["quote_shortfall"] == 0
    assert report["every_miss_all_observing_event_old"]
    with pytest.raises(ValueError):
        diagnose(owner, "b" * 40)
    windows[0]["aud_trade"] += 1
    with pytest.raises(ValueError):
        diagnose(owner, "a" * 40)
    windows[0]["aud_trade"] -= 1
    market["healthy_polls"].update(quote_usable=855, quote_primary=839)
    windows[0]["quote_usable"] -= 1
    assert diagnose(owner, "a" * 40)["quote_shortfall"] == 1
    ages["coinjar"] = {"receipt_old": 45}
    assert not diagnose(owner, "a" * 40)["every_miss_all_observing_event_old"]
    for invalid in ({"event_old": 44}, {"unknown": 45}, {"event_old": True, "both_old": 44}):
        ages["coinjar"] = invalid
        with pytest.raises(ValueError):
            diagnose(owner, "a" * 40)


def test_outage_keeps_first_loss_evidence_without_prices_or_identifiers():
    drill = Drill("ETHUSDT", 15000, 100)
    for t in range(0, 20000, 2000):
        row = status(t, "ETHUSDT")
        if t in (2000, 4000):
            kraken, okx = row["backup_venues"]
            kraken.update(
                eligible=False, fresh=False, qualification="trade_stale",
                trade_ms=TS - 31000, error="private failure detail",
            )
            okx.update(
                eligible=False, fresh=False, qualification="receipt_stale",
                received_ms=TS - 14000, trade_ms=TS - 14500,
            )
        original = deepcopy(row)
        drill.sample(row, TS + t, t)
        assert row == original
    result = drill.report()
    assert result["passed"] is False
    assert result["unavailable_polls"] == {"no_fresh_price": 2}
    assert result["first_unavailable"] == {
        "since_loss_ms": 2000,
        "reason": "no_fresh_price",
        "venues": {
            SECONDARY: {
                "service": "trade_stale", "drill_before_decision": "no_observation",
                "trade_age_ms": 33000, "receipt_age_ms": 0,
            },
            TERTIARY: {
                "service": "receipt_stale", "drill_before_decision": "no_observation",
                "trade_age_ms": 16500, "receipt_age_ms": 16000,
            },
        },
    }
    assert result["armed_ms"] == 0
    assert result["restore_ms"] == 10000
    assert result["recovered_ms"] == 16000
    assert result["primary_recovery_ms"] == 6000
    result["first_unavailable"]["venues"].clear()
    assert len(drill.report()["first_unavailable"]["venues"]) == 2


def test_disagreement_shows_qualifications_before_agreements_clear():
    drill = Drill("BTCUSDT", 15000, 100)
    drill.sample(status(0), TS, 0)
    row = status(2000)
    row["backup_venues"][0]["price"] = "110"
    drill.sample(row, TS + 2000, 2000)
    failure = drill.report()["first_unavailable"]
    assert failure["reason"] == "cross_venue_deviation_limit"
    assert failure["venues"][SECONDARY]["drill_before_decision"] == "deviation_limit"
    assert failure["venues"][TERTIARY]["drill_before_decision"] == "qualified"
    assert not drill.policy.agreements


def test_service_eligibility_cannot_be_used_as_a_drill_agreement():
    drill = Drill("ETHUSDT", 15000, 100)
    row = status(0, "ETHUSDT")
    row["backup_venues"][1].update(eligible=False, fresh=False, qualification="starting")
    drill.sample(row, TS, 0)
    row = status(2000, "ETHUSDT")
    row["backup_venues"][0].update(
        eligible=False, fresh=False, qualification="reconnecting", trade_ms=None, received_ms=None
    )
    row["backup_venues"][1]["trade_ms"] += 100
    drill.sample(row, TS + 2000, 2000)
    failure = drill.report()["first_unavailable"]
    assert failure["reason"] == "secondary_not_qualified"
    assert failure["venues"][SECONDARY]["trade_age_ms"] is None
    assert failure["venues"][SECONDARY]["receipt_age_ms"] is None
    assert failure["venues"][TERTIARY]["service"] == "qualified"
    assert failure["venues"][TERTIARY]["drill_before_decision"] == "awaiting_agreement"
    assert failure["venues"][TERTIARY]["trade_age_ms"] == -100


def test_checkpoint_identifies_failed_symbol_and_preserves_history():
    exercises = Exercises(1800, 15000, 100)
    assert exercises.checkpoint(0) == {"drills": [], "failed_drills_this_period": {}}
    for start in (0, 300000):
        for t in range(start, start + 20000, 2000):
            eth = status(t, "ETHUSDT")
            if t == 2000:
                for backup in eth["backup_venues"]:
                    backup.update(fresh=False, eligible=False, qualification="receipt_stale")
            exercises.sample({"symbols": [status(t), eth]}, TS + t, t)
    first = exercises.checkpoint(300)
    assert first["drills"] == [True, False]
    assert list(first["failed_drills_this_period"]) == ["ETHUSDT"]
    assert first["failed_drills_this_period"]["ETHUSDT"]["first_unavailable"]["reason"] == (
        "no_fresh_price"
    )
    assert exercises.checkpoint(600) == {
        "drills": [True, False, True, True], "failed_drills_this_period": {}
    }


def test_eth_reference_loss_cannot_pass_on_primary_recovery_alone():
    """Synthetic failure shape from the hour on #46, without inferring exact event times."""
    from app.market_data.reference_models import fresh

    drill = Drill("ETHUSDT", 15000, 100)
    # One standby has an old trade. The other's receipt expires during the loss.
    kraken = PriceObservation(
        SECONDARY, "ETHUSDT", "ETHUSDT", "ETH", "USDT", "trade", 1, TS - 31000, TS, "100"
    )
    okx = PriceObservation(
        TERTIARY, "ETHUSDT", "ETH-USDT", "ETH", "USDT", "aggregate_trade", 2,
        TS - 14000, TS - 13500, "100",
    )
    for elapsed in range(0, 20000, 2000):
        row = status(elapsed, "ETHUSDT")
        for venue, sample in zip(row["backup_venues"], (kraken, okx), strict=True):
            if sample.source == TERTIARY and elapsed >= 10000:
                continue
            available = fresh(sample, TS + elapsed, 15000)
            reason = "trade_stale" if sample.source == SECONDARY else "receipt_stale"
            venue.update(
                trade_id=sample.trade_id, trade_ms=sample.trade_ms, received_ms=sample.received_ms,
                eligible=available, fresh=available,
                qualification="qualified" if available else reason,
            )
        drill.sample(row, TS + elapsed, elapsed)
    result = drill.report()
    assert result["armed_ms"] == 0 and result["primary_recovery_ms"] == 6000
    assert result["no_backup_polls"] == 4 and not result["fallback_polls"]
    assert result["unavailable_polls"] == {"no_fresh_price": 4}
    assert result["first_unavailable"]["venues"][TERTIARY]["receipt_age_ms"] == 15500
    assert result["passed"] is False
