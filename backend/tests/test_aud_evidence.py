import json
import os

import pytest

from scripts.aud_evidence import AudEvidence, Journal

PRIMARY = "kraken_spot"
BACKUP = "coinjar"


def status(basis="unavailable", source=None, backup=False, state="observing"):
    return {
        "basis": basis,
        "trade_state": "observing",
        "stream_state": "observing",
        "trade_fresh": source == PRIMARY,
        "selected_source": source,
        "venues": [{"source": BACKUP, "fresh": backup, "state": state}],
    }


def test_gap_span_and_transport_deduplication():
    evidence = AudEvidence()
    evidence.sample(status("last_trade", PRIMARY), True, 0)
    evidence.sample(status("quote_midpoint", PRIMARY) | {"trade_fresh": False}, False, 2000)
    evidence.sample(status(state="retry"), False, 4050)
    evidence.sample(status(backup=True), False, 6000)
    evidence.sample(status("disagreement"), False, 8100)
    before = evidence.report()
    evidence.sample(status("last_trade", BACKUP, True), True, 10100)
    assert not evidence.report()["gap_open"]
    evidence.sample(status("last_trade", PRIMARY), False, 12000)
    result = evidence.report()
    assert before["polls"] == 5 and "backup" not in before["outcomes"]
    assert result["polls"] == 7
    assert result["outcomes"] == dict(
        primary=1,
        backup=1,
        all_observing_none_fresh=1,
        impaired_feed_none_fresh=1,
        uncorroborated=1,
        disagreement=1,
        symbol_unavailable_or_unaligned=1,
    )
    assert result["fresh_polls"] == {PRIMARY: 2, BACKUP: 2}
    assert result["observing_polls"] == {PRIMARY: 7, BACKUP: 6}
    assert result["backup_selected_polls"] == {BACKUP: 1}
    assert result["longest_observed_gap_span_ms"] == 6100
    assert result["trade_gap_count"] == 2 and result["gap_open"]


def test_invalid_samples_fail_closed():
    evidence = AudEvidence()
    evidence.sample(status(), False, 200)
    with pytest.raises(ValueError, match="monotonic"):
        evidence.sample(status(), False, 199)
    with pytest.raises(ValueError, match="provenance"):
        evidence.sample(status("last_trade", BACKUP), True, 300)


def test_interrupted_run_isolated_from_final(tmp_path):
    first = Journal(tmp_path)
    first.write("start", {"requested_seconds": 3600})
    first.write("partial", {"polls": 30})
    second = Journal(tmp_path)
    second.write("final", {"operational_passed": False})
    rows = [json.loads(line) for line in first.path.read_text().splitlines()]
    assert [r["stage"] for r in rows] == ["start", "partial"]
    assert rows[-1]["evidence"] == {"polls": 30}
    assert json.loads(second.path.read_text())["evidence"]["operational_passed"] is False
    if os.name == "posix":
        assert first.path.stat().st_mode & 0o077 == 0


def test_journal_never_overwrites(tmp_path, monkeypatch):
    monkeypatch.setattr("scripts.aud_evidence.time.time_ns", lambda: 1)
    journal = Journal(tmp_path)
    journal.write("partial", {"polls": 8})
    with pytest.raises(FileExistsError):
        Journal(tmp_path)
    assert json.loads(journal.path.read_text())["evidence"]["polls"] == 8
