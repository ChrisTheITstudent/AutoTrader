import json
import sys
from copy import deepcopy

import pytest
from test_operational_checks import TS, evidence
from test_review_drills import report as drill_report

from scripts import review_owner_m3 as audit
from scripts.acceptance import AUD_VENUES
from scripts.quote_evidence import QuoteEvidence
from scripts.review_evidence import FIELDS

REVISION = "a" * 40


@pytest.fixture(scope="module")
def generated_drills():
    return drill_report(loss=False)


@pytest.fixture
def summary(generated_drills):
    market = evidence()
    drills = deepcopy(generated_drills)
    market["reference_drills"] = drills["reference_drills"]
    market["healthy_polls"].update(drills["healthy_polls"])
    market.update(
        capture_start_ms=TS,
        archive_sampling_end_ms=TS + 1_800_000,
        archive_drain_ms=0,
        scheduled_polls=900,
        missed_slots=0,
        max_collection_seconds=0.025,
        max_poll_interval_seconds=2.019,
        cpu_process_seconds=200,
        peak_temporary_sqlite_bytes=10,
        poll_timing=dict(
            max_ms=dict(
                wake_lag=1,
                safety=1,
                candles=2,
                micro=2,
                depth=4,
                aud=4,
                reference=3,
                drills=1,
                collection=25,
                db_file_scan=1,
                post_collection=3,
                journal_write=1,
            ),
            skipped_after_work=0,
            skipped_at_wake=0,
            omitted_missed_slots=0,
            gaps=[],
        ),
        kraken_detection={"updates": 45},
        aud_disagreement_polls=0,
        aud_conflict_counts={},
    )
    market["final_quality_counters"].update(
        quote_diagnostics={"retry_causes": {}}, quote_recovery={"retries": 0}
    )
    for symbol, item in market["archive_replay"].items():
        item["symbol"] = symbol
        item["counts"].update(
            {
                "binance_spot/depth": 45,
                "binance_spot/quote": 20,
                "binance_spot/candle": 30,
                "okx_spot/reference": 3,
            }
        )
        item["counts"]["binance_spot/trade"] = item["events"] - sum(item["counts"].values())
    market["aud_evidence"].update(
        gap_open=False, trade_gap_count=6, gap_age_counts={v: {"event_old": 45} for v in AUD_VENUES}
    )
    quotes = QuoteEvidence()
    for slot in range(900):
        fresh = slot % 15 != 0
        quotes.sample(
            dict(
                quote_fresh=fresh,
                quote_state="observing",
                quote={},
                quote_usable=True,
                quote_source="kraken_spot" if fresh else "independent_reserve",
                quote_diagnostics={"skipped_fresh": False},
                book={"fresh": True},
                basis="last_trade",
            ),
            slot,
        )
    market["kraken_quote_evidence"] = quotes.report()
    health = market["healthy_polls"]
    health.update(dict.fromkeys(FIELDS, 900))
    health.update(aud_quote=840, quote_primary=840, quote_backup=60, aud_trade=855)
    windows = []
    for i, bucket in enumerate(market["aud_five_minute_windows"]):
        polls = 150 + int(i == 0) - int(i == 5)
        trades = bucket["trade"] + polls - 150
        row = dict.fromkeys(FIELDS, polls)
        row.update(
            ending_minute=(i + 1) * 5,
            polls=polls,
            aud_trade=trades,
            quote_primary=polls - 10,
            aud_quote=polls - 10,
            quote_backup=10,
            quote_above_95=True,
            trade_at_least_95=100 * trades >= 95 * polls,
            updates=4 if i else None,
        )
        windows.append(row)
    return dict(
        commit=REVISION,
        passed=True,
        failures=[],
        review_flags=["aud_trade_at_minimum"],
        exits=dict(paper=0, market=0),
        async_error_lines=dict(paper=0, market=0),
        peak_working_set_bytes=dict(paper=500, market=2000),
        owner_runner_exit=0,
        paper_controls_exit=0,
        paper=dict(
            elapsed_s=1801,
            cpu_s=2,
            ledger_bytes=100,
            max_start_lag_s=1,
            pause_after=61,
            rollback_at=121,
            result=dict(
                decisions=180,
                filled=180,
                rejected=0,
                balance=dict(
                    cash_aud="46.14029420",
                    fees_aud="3.23875895400",
                    realized_aud="-3.85970580",
                    positions={"BTCUSDT": {"quantity": "0", "basis_aud": "0"}},
                ),
            ),
        ),
        market=market,
        journal_review=dict(
            system="Windows",
            seconds=1800,
            polls=900,
            reported_operational_pass=True,
            windows=windows,
        ),
    )


def test_weak_bins_and_honest_flags_are_evidence_not_new_gates(summary):
    result = audit.review(summary, REVISION)
    assert result["review_flags"] == ["aud_trade_at_minimum"]
    assert result["raw_files_replayed"] is False
    assert result["detailed_drills"] is True
    assert [b["ending_minute"] for b in result["weak_trade_bins"]] == [5, 15, 25]
    assert result["weak_quote_checkpoints"] == []
    assert result["kraken_selected"] == 840
    assert result["backup_selected"] == 60


@pytest.mark.parametrize(
    ("path", "value"),
    [
        ("commit", "b" * 40),
        ("passed", 1),
        ("failures", ["revision_changed"]),
        ("review_flags", []),
        ("owner_runner_exit", False),
        ("paper_controls_exit", 1),
        ("exits.paper", 1),
        ("async_error_lines.market", 1),
        ("peak_working_set_bytes.paper", 0),
        ("paper.result.balance.cash_aud", "50"),
        ("paper.rollback_at", 120),
        ("paper.result.balance.positions.BTCUSDT.quantity", False),
        ("paper.result.rejected", False),
        ("market.poll_timing.skipped_at_wake", 1),
        ("market.live_execution_enabled", True),
        ("market.reference_drills.0.ETHUSDT.recovered_ms", 1),
        ("market.reference_drills.0.ETHUSDT.primary_recovery_ms", 7777),
        ("market.reference_drills.0.ETHUSDT.fallback_polls", {"other": 4}),
        ("market.reference_drills.0.ETHUSDT.first_unavailable", {"reason": "no_fresh_price"}),
        ("market.reference_drills.1.BTCUSDT.eligible_polls.kraken_spot", 149),
        ("market.healthy_polls.okx_ready", 899),
        ("market.stale_seconds", 16),
        ("market.capture_start_ms", TS + 1),
        ("market.archive_drain_ms", 10),
        ("market.cpu_process_seconds", True),
        ("market.aud_disagreement_polls", 1),
        ("market.aud_evidence.gap_age_counts", {}),
        ("market.archive_replay.ETHUSDT.events", 599),
        ("market.kraken_quote_evidence.fresh", 841),
        ("journal_review.reported_operational_pass", 1),
        ("journal_review.windows", []),
        ("journal_review.windows.0.updates", 0),
        ("journal_review.windows.3.updates", 45),
        ("journal_review.windows.1.ending_minute", 5),
        ("journal_review.windows.2.aud_trade", 143),
        ("journal_review.windows.0.quote_above_95", 1),
        ("journal_review.windows.1.trade_at_least_95", False),
        ("journal_review.windows.4.quote_backup", True),
        ("journal_review.windows.5.candles", 148),
    ],
)
def test_claimed_success_is_not_enough(summary, path, value):
    *parents, leaf = path.split(".")
    row = summary
    for key in parents:
        row = row[int(key)] if isinstance(row, list) else row[key]
    row[leaf] = value
    with pytest.raises(ValueError):
        audit.review(summary, REVISION)


def test_reject_misplaced_checkpoint_even_if_final_totals_agree(summary):
    a, b = summary["journal_review"]["windows"][:2]
    a["aud_trade"] += 1
    b["aud_trade"] -= 1
    a["trade_at_least_95"] = True
    b["trade_at_least_95"] = False
    with pytest.raises(ValueError):
        audit.review(summary, REVISION)


def test_cli_suppresses_private_data_and_rejects_duplicates(tmp_path, monkeypatch, capsys, summary):
    path = tmp_path / "private.json"
    monkeypatch.setattr(sys, "argv", ["review", str(path), "--commit", REVISION])
    contents = json.dumps({**summary, "note": "private message"})
    path.write_text(contents)
    assert audit.main() == 0
    assert "private" not in capsys.readouterr().out
    for invalid in (contents[:-1] + ', "passed": true}', "{}", '{"note":NaN}', " " * 2_000_001):
        path.write_text(invalid)
        assert audit.main() == 1
        assert "private" not in capsys.readouterr().out


@pytest.mark.parametrize(
    "source", ["binance_spot/depth", "binance_spot/candle", "okx_spot/reference"]
)
def test_stream_evidence_cannot_be_replaced_by_extra_trades(summary, source):
    sources = summary["market"]["archive_replay"]["ETHUSDT"]["counts"]
    sources["binance_spot/trade"] += sources.pop(source)
    with pytest.raises(ValueError):
        audit.review(summary, REVISION)


def test_disagreement_cannot_leave_every_quote_usable(summary):
    market = summary["market"]
    market["aud_disagreement_polls"] = 1
    market["aud_conflict_counts"] = {"test": 1}
    market["aud_evidence"]["outcomes"]["all_observing_none_fresh"] -= 1
    market["aud_evidence"]["outcomes"]["disagreement"] = 1
    summary["review_flags"].insert(0, "aud_provider_disagreement")
    with pytest.raises(ValueError):
        audit.review(summary, REVISION)


def test_only_recorded_legacy_revision_accepts_missing_instrumentation(summary):
    for period in summary["market"]["reference_drills"]:
        for row in period.values():
            for key in ("restore_ms", "recovered_ms", "first_unavailable"):
                del row[key]
    with pytest.raises(ValueError):
        audit.review(summary, REVISION)
    legacy = audit.LEGACY_OWNER_REVISION
    summary["commit"] = legacy
    assert audit.review(summary, legacy)["detailed_drills"] is False
    summary["market"]["reference_drills"][0]["ETHUSDT"]["fallback_polls"] = {"other": 4}
    with pytest.raises(ValueError):
        audit.review(summary, legacy)
