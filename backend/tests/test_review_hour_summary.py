"""Exercise the shared aggregate format without network calls or private records."""

import json
import sys
from copy import deepcopy

import pytest
from test_extended_review import hour as hour
from test_extended_review import run as run

from scripts import extended_review
from scripts import review_hour_summary as audit

SHA = "00f22b079aaf80feaa132c6dd96468a8271919e1"


@pytest.fixture
def summary(run):
    evidence = extended_review.review(run(), 0)
    return dict(commit=SHA, passed=True, stage="complete", exit_code=0, evidence=evidence)


def test_reconciles_original_format_without_claiming_acceptance(summary):
    original = deepcopy(summary)
    result = audit.review(summary, SHA)
    assert original == summary
    assert result["status"] == "consistent_claim" and "passed" not in result
    assert result["review_flags"] == []
    assert result["weak_quote_periods"] == result["weak_trade_periods"] == []
    assert result["quote_margin_polls"] == 89
    with pytest.raises(ValueError):
        audit.review(summary, "b" * 40)


def test_strict_quote_and_inclusive_trade_floors_and_weak_periods(summary):
    e = summary["evidence"]
    aud = e["exposure"]["aud"]
    windows = aud["five_minute_windows"]
    e.update(kraken_fresh=1711, quote_usable=1711, quote_primary=1711, aud_trade=1710)
    aud.update(usable_both_fresh=1711, neither_fresh=89, longest_joint_gap_polls=89,
               aligned_trade_during_absence=89, quote_margin_polls=0)
    windows[0]["usable_quotes"] = 61
    windows[2]["aligned_trades"] = 142
    windows[3]["aligned_trades"] = 68
    with pytest.raises(ValueError):
        audit.review(summary, SHA)  # Missing the exact-minimum warning.
    e["review_flags"] = ["aud_trade_at_minimum"]
    result = audit.review(summary, SHA)
    assert result["review_flags"] == ["aud_trade_at_minimum"]
    assert result["weak_quote_periods"] == [1] and result["quote_margin_polls"] == 0
    assert result["weak_trade_periods"] == [3, 4]
    low = deepcopy(summary)
    low["evidence"].update(aud_trade=1709, review_flags=[])
    low["evidence"]["exposure"]["aud"]["five_minute_windows"][2]["aligned_trades"] = 141
    with pytest.raises(ValueError):
        audit.review(low, SHA)
    e.update(kraken_fresh=1710, quote_usable=1710, quote_primary=1710)
    aud.update(usable_both_fresh=1710, neither_fresh=90, longest_joint_gap_polls=90,
               aligned_trade_during_absence=90, quote_margin_polls=-1)
    windows[0]["usable_quotes"] = 60
    with pytest.raises(ValueError):
        audit.review(summary, SHA)


def test_no_pass_from_contradictory_counts_or_flags(summary):
    for edit in (
        lambda e: e.update(passed=False),
        lambda e: e.update(exit_code=False),
        lambda e: e.update(async_error_lines=1),
        lambda e: e.update(failures=["market_exit"]),
        lambda e: e.update(fault_checks_passed=1),
        lambda e: e.update(polls=1799),
        lambda e: e.update(scheduled=1800.0),
        lambda e: e.update(missed_slots=False),
        lambda e: e.update(seconds=3599),
        lambda e: e.update(drills=23),
        lambda e: e.update(failed_drills=1),
        lambda e: e.update(disagreements=1),
        lambda e: e.update(quote_backup=1),
        lambda e: e.update(review_flags=["unknown-private-flag"]),
        lambda e: e.update(review_flags=["kraken_aud_quote_absent_5m"]),
        lambda e: e["archive_events"].pop("BTCUSDT"),
        lambda e: e["archive_events"].update(ETHUSDT=0),
        lambda e: e["archive_events"].update(ETHUSDT=68),
        lambda e: e["exposure"]["missing_aud_venue_events"].update(ETHUSDT=["okx_spot"]),
        lambda e: e["exposure"]["reference"]["symbols"].pop("ETHUSDT"),
        lambda e: e["exposure"]["reference"]["symbols"]["BTCUSDT"].update(failed_periods=[1]),
        lambda e: e["exposure"]["reference"]["symbols"]["ETHUSDT"].update(no_backup_polls=1),
        lambda e: e["exposure"]["reference"].update(any_symbol_without_backup_polls=1),
        lambda e: e["exposure"]["reference"]["symbols"]["BTCUSDT"].update(
            drill_fallback_polls=dict(kraken_spot=0, okx_spot=0)),
        lambda e: e["exposure"]["aud"].update(trade_gap_open=True),
        lambda e: e["exposure"]["aud"].update(quote_margin_polls=88),
        lambda e: e["exposure"]["aud"]["five_minute_windows"].pop(),
        lambda e: e["exposure"]["aud"]["five_minute_windows"][1].update(period=1),
        lambda e: e["exposure"]["aud"]["five_minute_windows"][0].update(usable_quotes=149),
        lambda e: e["exposure"]["aud"]["five_minute_windows"][0].update(aligned_trades=149),
    ):
        changed = deepcopy(summary)
        edit(changed["evidence"])
        with pytest.raises(ValueError):
            audit.review(changed, SHA)


def test_fault_support_and_joint_gaps_must_be_possible(summary):
    e = summary["evidence"]
    a = e["exposure"]["aud"]
    a["usable_only_fresh"]["kraken_spot"] = 1798
    a["usable_both_fresh"] = 2
    with pytest.raises(ValueError):
        audit.review(summary, SHA)
    a["usable_only_fresh"]["kraken_spot"] = 0
    e.update(quote_primary=1796, kraken_fresh=1796, quote_usable=1796)
    a.update(usable_both_fresh=1796, quote_margin_polls=85, neither_fresh=4,
             aligned_trade_during_absence=4, longest_joint_gap_polls=4)
    a["five_minute_windows"][0]["usable_quotes"] = 148
    a["five_minute_windows"][-1]["usable_quotes"] = 148
    with pytest.raises(ValueError):
        audit.review(summary, SHA)
    a["five_minute_windows"][0]["usable_quotes"] = 150
    a["five_minute_windows"][-1]["usable_quotes"] = 146
    a["trailing_joint_gap_polls"] = 1
    with pytest.raises(ValueError):
        audit.review(summary, SHA)
    a["trailing_joint_gap_polls"] = 4
    assert audit.review(summary, SHA)["trailing_joint_misses"] == 4


def test_review_preserves_nonfatal_flags_and_rejects_impossible_overlap(summary):
    e = summary["evidence"]
    a = e["exposure"]["aud"]
    e.update(quote_primary=1797, quote_backup=1, kraken_fresh=1798, quote_usable=1798,
             aud_trade=1799, disagreements=1,
             review_flags=["aud_provider_disagreement", "aud_gap_open_at_end"])
    a.update(usable_both_fresh=1797, quote_margin_polls=87, fresh_quote_vetoes=1,
             neither_fresh=1, aligned_trade_during_absence=1, longest_joint_gap_polls=1,
             trade_gap_open=True)
    a["usable_only_fresh"]["independent_reserve"] = 1
    a["five_minute_windows"][0]["usable_quotes"] = 149
    a["five_minute_windows"][-1].update(usable_quotes=149, aligned_trades=149)
    result = audit.review(summary, SHA)
    assert result["review_flags"] == e["review_flags"]
    assert result["backup_quotes"] == result["joint_quote_misses"] == 1
    a["five_minute_windows"][0]["usable_quotes"] = 148
    a["five_minute_windows"][-1]["usable_quotes"] = 150
    with pytest.raises(ValueError):
        audit.review(summary, SHA)


def test_cli_rejects_incomplete_duplicate_and_invalid_data_privately(
    summary, tmp_path, monkeypatch, capsys
):
    path = tmp_path / "private-summary.json"
    monkeypatch.setattr(sys, "argv", ["check", str(path), SHA])
    raw = json.dumps(summary)
    path.write_text(raw)
    assert audit.main() == 0
    assert json.loads(capsys.readouterr().out)["status"] == "consistent_claim"
    assert path.read_text() == raw
    for invalid in (
        raw[:-1],
        '{"passed":true,' + raw[1:],
        json.dumps(summary | {"stage": "review"}),
        json.dumps(summary | {"passed": False}),
        json.dumps(summary | {"exit_code": False}),
        json.dumps(summary | {"evidence": None}),
        json.dumps(dict(stage="preflight", passed=False, commit=SHA, failure="private error")),
        raw + " " * 65536,
    ):
        path.write_text(invalid)
        assert audit.main() == 2
        captured = capsys.readouterr()
        assert "private" not in captured.out + captured.err
        assert "consistent_claim" not in captured.out
