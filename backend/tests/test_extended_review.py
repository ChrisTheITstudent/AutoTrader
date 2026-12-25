"""One entirely synthetic hour. No collector, market connection or owner data."""

import json
from copy import deepcopy

import pytest
from test_operational_checks import TS, evidence
from test_review_drills import report as drill_report
from test_review_quote_gaps import poll

from scripts import extended_review as audit
from scripts.aud_evidence import AudEvidence
from scripts.quote_evidence import QuoteEvidence
from scripts.review_evidence import FIELDS
from scripts.review_saved_hour import ORIGINAL_HOUR, recheck
from scripts.sampling_evidence import REQUIRED, WRITES

PRIMARY = "kraken_spot"


def record(stage, elapsed, data):
    return dict(stage=stage, recorded_ns=(TS + elapsed) * 1_000_000, evidence=data)


def lines(rows):
    return "".join(json.dumps(row) + "\n" for row in rows).encode()


@pytest.fixture(scope="module")
def hour():
    market = evidence() | drill_report(3600, loss=False)
    market.update(
        system="Linux",
        capture_start_ms=TS,
        archive_sampling_end_ms=TS + 3_600_000,
        archive_drain_ms=0,
        aud_disagreement_polls=0,
        aud_conflict_counts={},
        aud_trade_source_polls={PRIMARY: 1800},
        aud_transport_polls={"stream": 1800},
        aud_backup_fresh_polls={},
        midpoint_selected_polls=0,
        aud_five_minute_windows=[
            dict(polls=150, trade=150, midpoint=0, unavailable=0) for _ in range(12)
        ],
        cpu_process_seconds=50,
        peak_temporary_sqlite_bytes=9_000_000,
        max_poll_interval_seconds=2.01,
        max_collection_seconds=0.02,
        poll_timing=dict(
            max_ms=dict.fromkeys(REQUIRED | WRITES, 1) | {"collection": 20, "post_collection": 5},
            skipped_after_work=0,
            skipped_at_wake=0,
            gaps=[],
            omitted_missed_slots=0,
        ),
    )
    for symbol, archive in market["archive_replay"].items():
        archive.update(
            symbol=symbol,
            events=1200,
            bytes=480000,
            complete_tick_history=False,
            end_ms=TS + 3_600_000,
            expected_full_minutes=60,
            segments=[
                dict(
                    start_ms=TS + i * 300000,
                    end_ms=TS + (i + 1) * 300000,
                    events=100,
                    sha256=f"{i:064x}",
                )
                for i in range(12)
            ],
        )
        counts = archive["counts"]
        counts.update(
            {
                "binance_spot/depth": 50,
                "binance_spot/quote": 30,
                "binance_spot/candle": 60,
                "okx_spot/reference": 5,
            }
        )
        counts["binance_spot/trade"] = archive["events"] - sum(counts.values())

    rows = [record("start", 0, dict(system="Linux", requested_seconds=3600))]
    shadow = [record("start", 0, {"seconds": 3600})]
    quotes, trades = QuoteEvidence(), AudEvidence()
    for slot in range(1800):
        data = poll(slot, published=slot + 1)["evidence"]
        data["trade"] = True
        aud = data["aud"]
        now = aud["observed_ms"]
        aud.update(
            trade_fresh=True,
            selected_source=PRIMARY,
            basis="last_trade",
            trade_transport="stream",
            trade_state="observing",
            stream_state="observing",
            conflict_key=None,
            rate=dict(trade_ms=now, received_ms=now, aud_per_usdt="1.50"),
            symbols=[
                dict(symbol=s, indicative_aud="1.50", price_event_ms=now)
                for s in ("BTCUSDT", "ETHUSDT")
            ],
        )
        for venue in aud["venues"]:
            venue.update(state="observing", trade=None)
        aud["quote_diagnostics"]["retry_causes"] = {}
        # Enough large quotes for fault injection and recovery, then thin books.
        if slot < 6:
            for side in (aud["quote"], aud["book"]["quote"]):
                side.update(bid_qty="50", ask_qty="50")
        elapsed = slot * 2000
        shadow.append(record("poll", elapsed + 2, data))
        quotes.sample(aud, slot)
        trades.sample(aud, True, elapsed)
        if slot and slot % 30 == 0:
            n = slot + 1
            rows.append(
                record(
                    "partial",
                    elapsed + 5,
                    dict(
                        elapsed_ms=elapsed + 3,
                        missed_slots=0,
                        detection={"updates": slot // 30},
                        healthy_polls=dict.fromkeys(FIELDS, n)
                        | {"quote_backup": 0, "aud_stream_connected": n},
                        kraken_quote_evidence=quotes.report(),
                        aud_evidence=trades.report(),
                        quote_diagnostics=aud["quote_diagnostics"],
                        quote_recovery=aud["quote_recovery"],
                        trade_sources={PRIMARY: n},
                    ),
                )
            )
    health = market["healthy_polls"]
    health.update(dict.fromkeys(FIELDS, 1800), quote_backup=0, aud_stream_connected=1800)
    market.update(
        healthy_poll_percent={k: round(n / 18, 2) for k, n in health.items()},
        kraken_quote_evidence=quotes.report(),
        aud_evidence=trades.report(),
        kraken_detection={"updates": 60},
    )
    market["final_quality_counters"].update(
        quote_diagnostics=aud["quote_diagnostics"], quote_recovery=aud["quote_recovery"]
    )
    rows.append(record("final", 3_600_000, market))
    shadow.append(record("final", 3_600_000, dict(polls=1800, trade=1800, market_passed=True)))
    return rows, lines(shadow)


@pytest.fixture
def run(tmp_path, hour):
    rows, shadow = hour
    (tmp_path / "shadow").mkdir()
    (tmp_path / "market.err").write_bytes(b"private warning\n")

    def write(edit=None, *, loss=False):
        evidence_rows = deepcopy(rows)
        market = evidence_rows[-1]["evidence"]
        raw_shadow = shadow
        if loss:
            # A real failed drill must be reported separately from corrupted evidence.
            failure = drill_report(3600, loss=True)
            market.update(
                drills_passed=False,
                operational_passed=False,
                reference_drills=failure["reference_drills"],
            )
            market["healthy_polls"].update(failure["healthy_polls"])
            market["healthy_poll_percent"].update(failure["healthy_poll_percent"])
            for row in evidence_rows[6:-1]:
                row["evidence"]["healthy_polls"]["secondary_ready"] -= 2
            raw_shadow = shadow.replace(b'"market_passed": true', b'"market_passed": false')
        (tmp_path / "shadow/soak-2.jsonl").write_bytes(raw_shadow)
        if edit:
            edit(market)
        (tmp_path / "soak-1.jsonl").write_bytes(lines(evidence_rows))
        (tmp_path / "market.out").write_text(json.dumps(market))
        return tmp_path

    return write


def test_complete_hour_is_reconciled_and_private(run):
    result = audit.review(run(), 0)
    assert result["passed"] is True
    assert result["polls"] == result["scheduled"] == 1800
    assert result["missed_slots"] == result["failed_drills"] == 0
    assert result["drills"] == 24
    assert result["quote_usable"] == result["aud_trade"] == 1800
    assert "private" not in json.dumps(result)
    aud = result["exposure"]["aud"]
    assert aud["usable_both_fresh"] == 1800 and aud["quote_margin_polls"] == 89
    assert sum(aud["usable_only_fresh"].values()) == 0
    assert aud["five_minute_windows"] == [
        {"period": i, "usable_quotes": 150, "aligned_trades": 150} for i in range(1, 13)
    ]


@pytest.mark.parametrize("name", ["soak-1.jsonl", "shadow/soak-2.jsonl"])
def test_interrupted_journal_invalidates_apparent_success(run, name):
    folder = run()
    path = folder / name
    path.write_bytes(b"".join(path.read_bytes().splitlines(keepends=True)[:-1]))
    with pytest.raises(ValueError):
        audit.review(folder, 0)


@pytest.mark.parametrize(
    "edit",
    [
        lambda m: m.update(live_execution_enabled=True),
        lambda m: m.update(stale_seconds=16),
        lambda m: m.update(missed_slots=1),
        lambda m: m.update(quote_gate_passed=False),
        lambda m: m["archive_replay"]["BTCUSDT"]["segments"][3].update(start_ms=TS),
        lambda m: m["archive_replay"]["ETHUSDT"]["segments"][0].update(sha256="invalid"),
        lambda m: m["reference_drills"][2]["BTCUSDT"].update(passed=False),
        lambda m: m["healthy_poll_percent"].update(aud_trade=90),
    ],
)
def test_matching_journal_and_output_cannot_legitimise_invalid_claims(run, edit):
    with pytest.raises(ValueError):
        audit.review(run(edit), 0)


def test_process_exit_must_agree_with_the_result(run):
    with pytest.raises(ValueError):
        audit.review(run(), 1)


def test_fatal_diagnostic_blocks_pass_without_copying_stderr(run):
    folder = run()
    (folder / "market.err").write_text("Exception in callback private details\n")
    result = audit.review(folder, 0)
    assert result["passed"] is False and "async_errors" in result["failures"]
    assert result["async_error_lines"] == 1 and "private" not in json.dumps(result)


def test_market_output_must_equal_the_final_record(run):
    folder = run()
    path = folder / "market.out"
    market = json.loads(path.read_bytes())
    market["cpu_process_seconds"] += 1
    path.write_text(json.dumps(market))
    with pytest.raises(ValueError):
        audit.review(folder, 0)


def test_duplicate_shadow_slot_cannot_replace_a_missing_sample(run):
    folder = run()
    path = folder / "shadow/soak-2.jsonl"
    rows = path.read_bytes().splitlines(keepends=True)
    rows[501] = rows[500]
    path.write_bytes(b"".join(rows))
    with pytest.raises(ValueError):
        audit.review(folder, 0)


@pytest.mark.parametrize("directory", ["", "shadow"])
def test_reject_ambiguous_journal_selection(run, directory):
    folder = run()
    (folder / directory / "soak-3.jsonl").write_bytes(b"{}\n")
    with pytest.raises(ValueError):
        audit.review(folder, 0)


def test_honest_failed_drill_is_reported_as_a_completed_failure(run):
    result = audit.review(run(loss=True), 1)
    assert result["passed"] is False and result["failures"]
    assert result["exit_code"] == result["failed_drills"] == 1
    ref = result["exposure"]["reference"]
    btc, eth = ref["symbols"]["BTCUSDT"], ref["symbols"]["ETHUSDT"]
    assert btc["failed_periods"] == [] and eth["failed_periods"] == [2]
    assert ref["any_symbol_without_backup_polls"] == eth["no_backup_polls"] == 2
    assert eth["drill_unavailable_polls"] == 2
    # Exactly four hidden samples per synthetic ten-second outage.
    assert eth["drill_fallback_polls"] == {PRIMARY: 12 * 4 - 2, "okx_spot": 0}
    assert eth["both_eligible_polls"] == 1798 and not any(eth["only_eligible_polls"].values())


def test_missing_archived_venue_is_named_without_changing_the_failure(run):
    def edit(market):
        counts = market["archive_replay"]["ETHUSDT"]["counts"]
        counts["binance_spot/trade"] += counts.pop("okx_spot/aud_venue")
        market["private"] = "do not copy this"

    result = audit.review(run(edit), 0)
    assert result["passed"] is False and result["failures"] == ["ETHUSDT_archive"]
    assert result["exposure"]["missing_aud_venue_events"] == {
        "BTCUSDT": [], "ETHUSDT": ["okx_spot"]
    }
    assert "do not copy this" not in json.dumps(result)


def test_slot_boundaries_disagreement_and_open_joint_gap(hour, tmp_path):
    checkpoints, raw = hour
    market = deepcopy(checkpoints[-1]["evidence"])
    rows = [json.loads(line) for line in raw.splitlines()]
    trades, quotes = AudEvidence(), QuoteEvidence()
    for slot, row in enumerate(rows[1:-1]):
        data = row["evidence"]
        aud = data["aud"]
        if slot == 149:
            data["trade"] = False
            aud.update(basis="disagreement", fresh=False, quote_source=None, quote_usable=False)
        if slot in (150, 1799):
            aud.update(quote=None, quote_fresh=False, quote_state="retry",
                       quote_source=None, quote_usable=False)
            aud["book"].update(fresh=False, quote=None, state="retry")
        quotes.sample(aud, slot)
        trades.sample(aud, data["trade"], aud["observed_ms"])
    rows[-1]["evidence"]["trade"] = 1799
    market["aud_five_minute_windows"][0].update(trade=149, unavailable=1)
    market.update(kraken_quote_evidence=quotes.report(), aud_evidence=trades.report(),
                  aud_transport_polls={"stream": 1799})
    shadow = tmp_path / "shadow.jsonl"
    shadow.write_bytes(lines(rows))
    _, aud = audit._shadow(shadow, market, checkpoints[:1])
    assert aud["neither_fresh"] == aud["aligned_trade_during_absence"] == 2
    assert aud["trailing_joint_gap_polls"] == aud["longest_joint_gap_polls"] == 1
    assert aud["fresh_quote_vetoes"] == 1 and not aud["trade_gap_open"]
    windows = aud["five_minute_windows"]
    assert windows[0] == {"period": 1, "usable_quotes": 149, "aligned_trades": 149}
    assert windows[1] == {"period": 2, "usable_quotes": 149, "aligned_trades": 150}
    assert windows[-1]["usable_quotes"] == 149


@pytest.mark.parametrize("commit", [ORIGINAL_HOUR, "a" * 40])
def test_recheck_completed_hour_keeps_files_intact_and_rejects_alteration(run, commit):
    folder = run()
    result = audit.review(folder, 0)
    original = dict(result)
    if commit == ORIGINAL_HOUR:
        del original["exposure"]
    summary = dict(commit=commit, stage="complete", passed=True, exit_code=0, evidence=original)
    (folder / "started.json").write_text(json.dumps(
        dict(commit=commit, stage="preflight", passed=False)
    ))
    (folder / "market.exit").write_text("0")
    path = folder / "hour-summary.json"
    path.write_text(json.dumps(summary))
    before = {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}
    assert recheck(folder, commit)["evidence"] == result
    assert before == {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}
    with pytest.raises(ValueError):
        recheck(folder, "b" * 40)
    summary["exit_code"] = False
    path.write_text(json.dumps(summary))
    with pytest.raises(ValueError):
        recheck(folder, commit)


def test_saved_summary_cannot_replace_missing_journals(tmp_path):
    (tmp_path / "started.json").write_text(json.dumps(
        dict(commit=ORIGINAL_HOUR, stage="preflight", passed=False)
    ))
    (tmp_path / "market.exit").write_text("0")
    (tmp_path / "hour-summary.json").write_text('{"passed":true}')
    with pytest.raises(ValueError):
        recheck(tmp_path, ORIGINAL_HOUR)
