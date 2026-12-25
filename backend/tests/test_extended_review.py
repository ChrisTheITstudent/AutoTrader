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
