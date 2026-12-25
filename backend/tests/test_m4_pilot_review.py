"""Use temporary, invented #78-format evidence. Never run a collector or read owner data."""

import asyncio
import json
from dataclasses import replace

import provider_rig
import pytest
from provider_rig import BTC, SYMBOLS, Rig, T

from app.market_data.archive import capture
from app.market_data.aud_quote import save_quote
from app.market_data.aud_reference import AudRate
from app.market_data.depth_storage import save_depth
from app.risk.recording import Feeds, Recorder
from scripts import m4_pilot_review as audit
from scripts import observe_m4, risk_evidence


def store(backend, rig, recorder, start, end, monkeypatch):
    # Emulate only the original local save step, including its source declaration.
    raw = recorder.export()
    segments = [capture(rig.db, symbol, start, end) for symbol in SYMBOLS]
    logs = backend / "logs"
    logs.mkdir(parents=True)
    window = {"start_ms": start, "end_ms": end, "revision": audit.CAPTURE}
    (logs / "window.json").write_text(json.dumps(window))
    (logs / "recording.partial").write_bytes(raw)
    with monkeypatch.context() as local:
        local.setattr(risk_evidence, "DATA_DIR", backend / "data")
        _, summary = observe_m4._review(raw, segments, audit.CAPTURE, logs)
    (logs / "summary.json").write_text(json.dumps(summary))
    return summary


def files(backend):
    return {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in backend.rglob("*") if p.is_file()}


@pytest.fixture
def rig():
    market = Rig()
    try:
        yield market, Recorder(Feeds(market.candles, market.reference, market.aud, market.depth))
    finally:
        market.close()


def test_invented_run_with_same_clock_and_first_failure_counts(rig, tmp_path, monkeypatch):
    # One possible overlap of causes. Never infer these details from the published totals.
    market, recorder = rig
    for offset in [0, 2000, 4000, 6000]:
        recorder.sample(T + offset, orders_known=True)
    previous = None

    def observe_quote(db, quote):
        nonlocal previous
        if i % 12 != 11:
            stamp = now if i < 2 else now - 50
            previous = save_quote(db, replace(quote, event_ms=stamp, received_ms=stamp))
        return previous

    monkeypatch.setattr(provider_rig, "save_quote", observe_quote)
    monkeypatch.setattr(provider_rig, "save_depth",
                        lambda db, book, t: save_depth(db, book, t + 1))
    for i in range(144):
        now = T + (i + 6) * 2000
        market.tick(now - 1)
        if i < 131:
            text = "1.499500" if i < 87 else "1.4995"
            asyncio.run(market.aud.accept(AudRate(i + 1, now - 1, now, text), "rest"))
        if i >= 141:
            market.candles.prices.pop(BTC)
        recorder.sample(now, orders_known=True)
    backend = tmp_path / "private"
    original = store(backend, market, recorder, T, T + 300_000, monkeypatch)
    assert original["missed_slots"] == 2 and original["unmatched_frames"] == 131
    assert original["mismatches"] == {"aud_trade_mismatch": 87, "aud_receipt_mismatch": 44}
    assert original["timing"] == {
        "frames": 148, "both_books": 144, "complete_inputs": 141,
        "depth_instants": 144, "quote_instants": 132, "simultaneous_instants": 2,
        "missing_depth_instants": 0, "missing_quote_instants": 130,
        "missing_simultaneous_instants": 0, "missing_frames": 130,
    }
    before = files(backend)
    result = audit.review(backend)
    assert files(backend) == before
    assert result["scope"] == "m4_pilot_diagnosis" and result["status"] == "reviewed"
    assert result["original_summary_reproduced"] and result["archive_comparison"] == "differences"
    assert result["matched_frames"] == 17 and result["complete_and_matched"] == 10
    assert result["archive_instants"] == 274 and result["sampled_archive_instants"] == 144
    assert result["matched_archive_instants"] == 13
    assert result["complete_matched_archive_instants"] == 10
    assert result["trades"]["rate_text_and_receipt"] == 87
    assert result["trades"]["recorded_receipt_later"] == 131
    assert result["quotes"]["exact"] == 144 and result["quote_failures_hidden_by_trade"] == 0
    output = json.dumps(result)
    for private in (str(T), "1.4995", audit.CAPTURE, "private", "trade_id", "sha256", ".json"):
        assert private not in output


@pytest.mark.parametrize("fault", ["quote", "venue", "unselected", "none"])
def test_quote_check_does_not_stop_at_a_receipt_difference(rig, tmp_path, monkeypatch, fault):
    market, recorder = rig
    market.tick(T, backup_quote=fault == "venue")
    asyncio.run(market.aud.accept(AudRate(1, T, T + 100, "1.4995"), "rest"))
    if fault == "venue":
        save_quote(market.db, market.aud.book.quote)
    if fault == "quote":
        save_quote(market.db, replace(market.aud.quotes.quote, event_ms=T + 5, received_ms=T + 5))
    if fault == "unselected":
        market.aud.quotes.state = "reconnecting"
    recorder.sample(T + 100, orders_known=True)
    original = store(tmp_path, market, recorder, T, T + 200, monkeypatch)
    assert original["mismatches"] == {"aud_receipt_mismatch": 1}
    result = audit.review(tmp_path)
    expected = {
        "quote": "different_quote", "venue": "different_venue",
        "unselected": "unselected", "none": "exact",
    }
    assert result["quotes"][expected[fault]] == 1 and sum(result["quotes"].values()) == 1
    assert result["quote_failures_hidden_by_trade"] == int(fault in ("quote", "venue"))
    assert result["matched_frames"] == 0 and result["trades"]["receipt_only"] == 1


@pytest.fixture
def case(rig, tmp_path, monkeypatch):
    market, recorder = rig
    market.tick(T)
    recorder.sample(T, orders_known=True)
    backend = tmp_path / "backend"
    store(backend, market, recorder, T, T + 1000, monkeypatch)
    return backend


def test_separate_data_directory_and_no_database_or_rewrites(case, monkeypatch):
    monkeypatch.setattr(risk_evidence, "DATA_DIR", case / "nonexistent")
    before = files(case)
    result = audit.review(case)
    assert result["archive_comparison"] == "consistent" and result["matched_frames"] == 1
    assert result["complete_and_matched"] == 1 and result["matched_archive_instants"] == 1
    assert files(case) == before and not risk_evidence.DATA_DIR.exists()


@pytest.mark.parametrize("member", [
    "logs/manifest.sha256", "logs/recording.partial", "logs/window.json", "logs/summary.json",
    "data/m4-pilot/manifest.json", "data/m4-pilot/decisions.json",
    "data/m4-pilot/segment-000000.atmarket", "data/m4-pilot/segment-000001.atmarket",
])
def test_changed_input_blocks_review_without_repair(case, member):
    path = case / member
    path.write_bytes(path.read_bytes() + b"PRIVATE")
    before = files(case)
    with pytest.raises(ValueError):
        audit.review(case)
    assert files(case) == before


@pytest.mark.parametrize("name", ["data", "data/m4-pilot", "logs", "logs/manifest.sha256"])
def test_linked_storage_is_rejected(case, name):
    path = case / name
    target = path.rename(path.with_name("elsewhere"))
    path.symlink_to(target, target_is_directory=target.is_dir())
    with pytest.raises(ValueError):
        audit.review(case)


@pytest.mark.parametrize(("filename", "key", "value"), [
    ("window.json", "revision", "b" * 40),
    ("window.json", "end_ms", T + 999),
    ("summary.json", "local_reopen_verified", 1),
    ("summary.json", "missed_slots", 0),
    ("summary.json", "archive_comparison", "differences"),
    ("summary.json", "recorded_conditions", {"unknown_orders": 1}),
])
def test_report_must_reproduce_exactly(case, filename, key, value):
    path = case / "logs" / filename
    obj = json.loads(path.read_bytes())
    obj[key] = value
    path.write_text(json.dumps(obj))
    with pytest.raises(ValueError):
        audit.review(case)


@pytest.mark.parametrize("field", ["declared_source", "declared_revision"])
def test_other_declared_source_or_revision_rejected_even_if_repinned(case, field):
    import hashlib

    manifest = case / "data/m4-pilot/manifest.json"
    content = json.loads(manifest.read_bytes())
    content[field] = "synthetic" if field == "declared_source" else "c" * 40
    raw = json.dumps(content, sort_keys=True, separators=(",", ":")).encode()
    manifest.write_bytes(raw)
    (case / "logs/manifest.sha256").write_text(hashlib.sha256(raw).hexdigest())
    with pytest.raises(ValueError):
        audit.review(case)
