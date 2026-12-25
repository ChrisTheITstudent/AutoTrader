"""Offline interrupted-hour checks against a cut-down synthetic recording."""

import json
import sys

import pytest
from test_extended_review import hour as hour
from test_extended_review import lines

from scripts import review_interrupted_hour as audit


@pytest.fixture
def partial(tmp_path, hour):
    market, shadow = hour
    (tmp_path / "shadow").mkdir()
    (tmp_path / "soak-1.jsonl").write_bytes(lines(market[:3]))
    (tmp_path / "shadow/soak-2.jsonl").write_bytes(
        b"".join(shadow.splitlines(keepends=True)[:69])
    )
    return tmp_path


def test_read_only_incomplete_exit_separate_totals(partial, monkeypatch, capsys):
    (partial / "market.err").write_text("private")
    (partial / "market.exit").write_text("1")
    before = {p: p.read_bytes() for p in partial.rglob("*") if p.is_file()}
    monkeypatch.setattr(sys, "argv", ["check", str(partial)])
    assert audit.main() == 1
    assert json.loads(capsys.readouterr().out) == {
        "status": "incomplete",
        "last_checkpoint": {
            "minute": 2, "polls": 61, "missed_slots": 0, "quote_usable": 61, "aud_trade": 61,
        },
        "shadow_polls": 68, "market_final": False, "shadow_final": False, "exit_recorded": True,
    }
    assert before == {p: p.read_bytes() for p in partial.rglob("*") if p.is_file()}


def test_stop_before_first_checkpoint_has_no_invented_counts(partial, hour):
    (partial / "soak-1.jsonl").write_bytes(lines(hour[0][:1]))
    (partial / "shadow/soak-2.jsonl").write_bytes(hour[1].splitlines(keepends=True)[0])
    result = audit.review(partial)
    assert result["last_checkpoint"] is None
    assert result["shadow_polls"] == 0 and result["exit_recorded"] is False


@pytest.mark.parametrize("file", ["soak-1.jsonl", "shadow/soak-2.jsonl"])
@pytest.mark.parametrize("case", ["truncated", "duplicate_key", "ambiguous", "repeated_row"])
def test_invalid_or_ambiguous_records_fail_privately(partial, file, case, monkeypatch, capsys):
    path = partial / file
    data = path.read_bytes()
    if case == "truncated":
        path.write_bytes(data[:-1])
    if case == "duplicate_key":
        path.write_bytes(data + b'{"private":1,"private":2}\n')
    if case == "ambiguous":
        (path.parent / "soak-9.jsonl").write_bytes(data)
    if case == "repeated_row":
        path.write_bytes(data + data.splitlines(keepends=True)[-1])
    monkeypatch.setattr(sys, "argv", ["check", str(partial)])
    assert audit.main() == 2
    text = capsys.readouterr().out
    assert str(partial) not in text and "last_checkpoint" not in text


def test_reject_claim_that_disagrees_with_shadow(partial):
    path = partial / "soak-1.jsonl"
    rows = [json.loads(line) for line in path.read_bytes().splitlines()]
    rows[-1]["evidence"]["healthy_polls"]["aud_trade"] -= 1
    path.write_bytes(lines(rows))
    with pytest.raises(ValueError):
        audit.review(partial)


def test_reject_short_hour_with_same_slot_count(partial):
    path = partial / "shadow/soak-2.jsonl"
    header, tail = path.read_bytes().split(b"\n", 1)
    row = json.loads(header)
    row["evidence"]["seconds"] = 3599
    path.write_bytes(lines([row]) + tail)
    with pytest.raises(ValueError):
        audit.review(partial)


def test_reject_extra_row_at_shadow_limit(partial, hour):
    (partial / "soak-1.jsonl").write_bytes(lines(hour[0][:-1]))
    path = partial / "shadow/soak-2.jsonl"
    polls = hour[1].splitlines(keepends=True)[:-1]
    path.write_bytes(b"".join(polls))
    assert audit.review(partial)["shadow_polls"] == 1800
    path.write_bytes(b"".join(polls) + polls[-1])
    with pytest.raises(ValueError):
        audit.review(partial)


def test_no_success_from_worker_or_completed_hour(partial, hour):
    exit_file = partial / "market.exit"
    exit_file.write_text("0")
    with pytest.raises(ValueError):
        audit.review(partial)
    exit_file.unlink()
    (partial / "soak-1.jsonl").write_bytes(lines(hour[0]))
    (partial / "shadow/soak-2.jsonl").write_bytes(hour[1])
    with pytest.raises(ValueError):
        audit.review(partial)
