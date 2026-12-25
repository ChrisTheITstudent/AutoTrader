"""Compare synthetic recordings, keeping provider vetoes distinct from missing evidence."""

import asyncio
import hashlib
import json
import sys
from dataclasses import replace

import pytest
from provider_rig import BTC, ETH, Rig, T

from app.market_data.archive import capture
from app.market_data.aud_quote import save_quote
from app.market_data.reference_models import TERTIARY, PriceObservation
from app.market_data.reference_storage import save_reference
from app.paper.history import History, encode
from app.risk.reconcile import reconcile
from app.risk.recording import Feeds, Recorder, digest
from scripts import review_risk_recording as review


@pytest.fixture
def capture_pair():
    rig = Rig()
    try:
        yield rig, Recorder(Feeds(rig.candles, rig.reference, rig.aud, rig.depth))
    finally:
        rig.close()


def rewrite(raw, change):
    tape = json.loads(raw)["tape"]
    change(tape["frames"])
    return encode(dict(tape=tape, sha256=digest(tape))).encode("ascii")


def test_segments_can_split_differently_without_double_counting(capture_pair):
    rig, recorder = capture_pair
    for i in range(3):
        rig.tick(T + i * 300)
        recorder.sample(T + i * 300, orders_known=True)
    raw = recorder.export()
    segments = [
        capture(rig.db, BTC, T, T + 300),
        capture(rig.db, ETH, T, T + 601),
        capture(rig.db, BTC, T + 300, T + 601),
    ]
    result = review.compare(raw, segments)
    assert result == {
        "scope": "archive_comparison_only", "status": "consistent",
        "recording_sha256": hashlib.sha256(raw).hexdigest(),
        "archive_sha256": History(segments).digests,
        "frames": 3, "unmatched_frames": 0, "archive_instants": 3,
        "missing_frames": 0, "symbols_without_archived_depth": [],
        "mismatches": {}, "condition_frames": 3, "recorded_conditions": {},
    }
    assert review.compare(raw, segments) == result


def test_veto_and_unknown_order_are_preserved_even_when_data_matches(capture_pair):
    rig, recorder = capture_pair
    rig.tick(T)
    rig.aud.conflict_id = rig.aud.highest.trade_id
    rig.depth.workers[0].state = "synchronising"
    recorder.sample(T, orders_known=False)
    result = review.compare(recorder.export(), rig.segments())
    assert result["status"] == "consistent"
    assert result["recorded_conditions"] == {
        "unknown_orders": 1, "aud_disagreement": 1, "no_usable_quote": 1,
        "no_aligned_trade": 1, "BTCUSDT:missing_depth": 1,
    }
    assert "passed" not in result and "eligible" not in result


def test_missing_decision_at_quote_or_depth_is_never_filled(capture_pair):
    rig, recorder = capture_pair
    rig.tick(T)
    recorder.sample(T, orders_known=True)
    save_quote(rig.db, replace(rig.aud.quotes.quote, event_ms=T + 100, received_ms=T + 200))
    rig.tick(T + 300)
    rig.tick(T + 600)
    recorder.sample(T + 600, orders_known=True)
    result = review.compare(recorder.export(), rig.segments())
    assert result["status"] == "differences"
    assert result["frames"] == 2 and result["archive_instants"] == 4
    assert result["missing_frames"] == 2 and not result["unmatched_frames"]


def test_disconnected_venue_is_not_silently_reselected(capture_pair):
    rig, recorder = capture_pair
    for i in range(3):
        rig.tick(T + i * 300, backup_quote=i == 1)
        recorder.sample(T + i * 300, orders_known=True)
    result = review.compare(recorder.export(), rig.segments())
    assert result["status"] == "differences" and result["unmatched_frames"] == 1
    assert result["mismatches"] == {"quote_venue_mismatch": 1}


def test_collect_all_bad_frames_while_replay_rejects_the_whole_recording(capture_pair):
    rig, recorder = capture_pair
    for i in range(6):
        rig.tick(T + i * 300)
        recorder.sample(T + i * 300, orders_known=True)

    def change(frames):
        frames[0]["aud"]["trade"]["aud_per_usdt"] = "1.49"
        frames[1]["aud"]["trade"]["received_ms"] -= 1
        frames[2]["symbols"][BTC]["selected"]["received_ms"] -= 1
        frames[3]["symbols"][ETH]["book"]["sha256"] = "a" * 64
        frames[4]["aud"]["quote"]["ask_qty"] = "101"

    raw = rewrite(recorder.export(), change)
    segments = rig.segments()
    result = review.compare(raw, segments)
    assert result["status"] == "differences" and result["unmatched_frames"] == 5
    assert result["mismatches"] == {
        "primary_receipt_mismatch": 1, "aud_receipt_mismatch": 1, "aud_trade_mismatch": 1,
        "depth_mismatch": 1, "quote_mismatch": 1,
    }
    with pytest.raises(ValueError, match="inconsistent provider evidence"):
        reconcile(raw, segments, History(segments))


@pytest.mark.parametrize("saved,expected", [
    ("original", {}), ("missing", {"backup_trade_missing": 1}),
    ("repeated", {"backup_receipt_mismatch": 1}),
    ("different", {"backup_trade_mismatch": 1}),
])
def test_selected_backup_and_sole_dependence_are_different(capture_pair, saved, expected):
    rig, recorder = capture_pair
    okx = rig.reference.tertiary_workers[BTC]
    okx.state = "observing"
    original = PriceObservation(
        TERTIARY, BTC, "BTC-USDT", "BTC", "USDT", "aggregate_trade", 2, T, T, "100"
    )
    okx.observation = original
    if saved != "missing":
        save_reference(rig.db, replace(original, price="99" if saved == "different" else "100"))
    rig.tick(T)
    recorder.sample(T, orders_known=True)
    rig.tick(T + 300)
    if saved == "repeated":
        okx.observation = replace(original, received_ms=T + 300)
    rig.micro.state = "reconnecting"
    asyncio.run(rig.reference.step(T + 300))
    recorder.sample(T + 300, orders_known=True)
    result = review.compare(recorder.export(), rig.segments())
    assert result["mismatches"] == expected
    assert result["status"] == ("differences" if expected else "consistent")
    assert result["recorded_conditions"] == {
        "BTCUSDT:only_okx_spot": 2, "BTCUSDT:fallback_selected": 1,
        "BTCUSDT:primary_unavailable": 1, "ETHUSDT:primary_unavailable": 1,
    }


def test_outside_a_half_open_window_is_unmatched_even_if_fresh(capture_pair):
    rig, recorder = capture_pair
    rig.tick(T)
    for t in (T, T + 1):
        recorder.sample(t, orders_known=True)
    result = review.compare(recorder.export(), rig.segments())
    assert result["mismatches"] == {"outside_archive_window": 1}
    assert result["unmatched_frames"] == 1 and result["status"] == "differences"


@pytest.mark.parametrize("problem", [
    "missing_symbol", "unequal_end", "unequal_start", "noncontiguous", "bad_digest",
    "reversed", "repeated", "truncated", "legacy_summary",
])
def test_no_partial_report_from_unpaired_or_invalid_inputs(capture_pair, problem):
    rig, recorder = capture_pair
    for t in (T, T + 300):
        rig.tick(t)
        recorder.sample(t, orders_known=True)
    raw, segments = recorder.export(), rig.segments()
    if problem == "missing_symbol":
        segments.pop()
    elif problem == "unequal_end":
        segments[0] = capture(rig.db, BTC, T, T + 300)
    elif problem == "unequal_start":
        segments[0] = capture(rig.db, BTC, T + 1, T + 301)
    elif problem == "noncontiguous":
        segments.append(segments[0])
    elif problem == "bad_digest":
        segments[-1] = segments[-1].replace(b"100", b"111")
    elif problem == "reversed":
        raw = rewrite(raw, lambda frames: frames.reverse())
    elif problem == "repeated":
        raw = rewrite(raw, lambda frames: frames.append(frames[-1]))
    elif problem == "truncated":
        raw = raw[:-1]
    else:
        raw = b'{"stage":"complete","passed":true,"evidence":{"polls":1800}}'
    with pytest.raises(ValueError):
        review.compare(raw, segments)


@pytest.mark.parametrize("code", [0, 1, 2])
def test_cli_never_writes_or_prints_raw_inputs(capture_pair, tmp_path, monkeypatch, capsys, code):
    rig, recorder = capture_pair
    rig.tick(T)
    recorder.sample(T, orders_known=True)
    if code == 1:
        rig.tick(T + 300)
    data = [recorder.export(), *rig.segments()]
    paths = [tmp_path / f"PRIVATE_PATH_{i}" for i in range(3)]
    if code == 2:
        data[2] = b"PRIVATE_CONTENT"
    for path, raw in zip(paths, data, strict=True):
        path.write_bytes(raw)
    monkeypatch.setattr(sys, "argv", ["review", "--source", "synthetic", *map(str, paths)])
    assert review.main() == code
    output = capsys.readouterr()
    assert not output.err and "PRIVATE" not in output.out and "trade_id" not in output.out
    if code == 2:
        assert "incomplete" in output.out and "sha256" not in output.out
    else:
        assert json.loads(output.out)["declared_source"] == "synthetic"
    assert [p.read_bytes() for p in paths] == data
    assert set(tmp_path.iterdir()) == set(paths)


def test_cumulative_and_per_file_limits(capture_pair, tmp_path, monkeypatch):
    rig, recorder = capture_pair
    rig.tick(T)
    recorder.sample(T, orders_known=True)
    segments = rig.segments()
    monkeypatch.setattr(review, "MAX_ARCHIVE_BYTES", sum(map(len, segments)) - 1)
    with pytest.raises(ValueError, match="size"):
        review.compare(recorder.export(), segments)
    path = tmp_path / "oversize"
    path.write_bytes(b"123")
    with pytest.raises(ValueError, match="size"):
        review._read(path, 2)


def test_mismatched_receipt_does_not_hide_recorded_vetoes(capture_pair):
    rig, recorder = capture_pair
    rig.tick(T)
    rig.aud.conflict_id = rig.aud.highest.trade_id
    recorder.sample(T, orders_known=False)

    def change(frames):
        frames[0]["symbols"][BTC]["selected"]["received_ms"] -= 1

    raw = rewrite(recorder.export(), change)
    result = review.compare(raw, rig.segments())
    assert result["mismatches"] == {"primary_receipt_mismatch": 1}
    assert result["condition_frames"] == 1
    assert result["recorded_conditions"]["unknown_orders"] == 1
    assert result["recorded_conditions"]["aud_disagreement"] == 1


def test_unexpected_symbols_cannot_leak_into_counts(capture_pair):
    rig, recorder = capture_pair
    rig.tick(T)
    recorder.sample(T, orders_known=True)

    def change(frames):
        symbols = frames[0]["symbols"]
        symbols["PRIVATE"] = symbols.pop(BTC)

    result = review.compare(rewrite(recorder.export(), change), rig.segments())
    assert result["mismatches"] == {"invalid_decision": 1}
    assert result["condition_frames"] == 0 and "PRIVATE" not in encode(result)


def test_cli_argument_errors_do_not_echo_paths(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["review", "--source", "PRIVATE_PATH"])
    with pytest.raises(SystemExit) as exc:
        review.main()
    assert exc.value.code == 2
    assert "PRIVATE" not in capsys.readouterr().err


def test_no_archived_depth_is_a_gap_even_when_the_recorder_reports_an_outage(
    capture_pair, monkeypatch
):
    rig, recorder = capture_pair
    monkeypatch.setattr("provider_rig.save_depth", lambda *_: None)
    rig.tick(T)
    for worker in rig.depth.workers:
        worker.state = "synchronising"
    recorder.sample(T, orders_known=True)
    result = review.compare(recorder.export(), rig.segments())
    assert result["symbols_without_archived_depth"] == [BTC, ETH]
    assert result["status"] == "differences" and not result["missing_frames"]


def test_same_venue_quotes_arriving_together_cannot_define_a_replay_order(capture_pair):
    rig, recorder = capture_pair
    rig.tick(T)
    recorder.sample(T, orders_known=True)
    for offset in (1, 2):
        save_quote(rig.db, replace(rig.aud.quotes.quote, event_ms=T + offset, received_ms=T + 2))
    rig.tick(T + 300)
    with pytest.raises(ValueError, match="ambiguous conversion ordering"):
        review.compare(recorder.export(), rig.segments())
