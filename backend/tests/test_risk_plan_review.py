"""Check original request instants against saved evidence without creating a ledger."""

import hashlib
import json
import sys
from dataclasses import asdict

import pytest
from provider_rig import BTC, Rig, T

from app.market_data.models import FeedError
from app.paper.history import LimitDecision, encode
from app.paper.venue import Limit
from app.risk.recording import Feeds, Recorder, digest
from scripts import risk_evidence as evidence

SOURCE = dict(source="synthetic", revision="a" * 40)
NAME = "private_run"


def order(t):
    return asdict(LimitDecision(f"secret-{t}", BTC, "buy", "0.06", t, Limit("100", "FOK")))


def sha(data):
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def pair(tmp_path, monkeypatch):
    monkeypatch.setattr(evidence, "DATA_DIR", tmp_path / "data")
    rig = Rig()
    try:
        rec = Recorder(Feeds(rig.candles, rig.reference, rig.aud, rig.depth))
        for t in (T, T + 300, T + 600):
            rig.tick(t)
            if t == T + 300:
                rig.aud.conflict_id = rig.aud.highest.trade_id
            rec.sample(t, orders_known=t != T + 300)
        return rec.export(), rig.segments()
    finally:
        rig.close()


def arguments(tmp_path, pair, *stamps):
    saved = evidence.save(NAME, *pair, **SOURCE)
    path = tmp_path / "private_plan.json"
    raw = encode([order(t) for t in stamps]).encode()
    path.write_bytes(raw)
    return dict(run=NAME, expected_sha256=saved["manifest_sha256"], **SOURCE,
                plan=path, plan_sha256=sha(raw))


def test_request_coverage_is_disjoint_and_uses_actual_window(tmp_path, pair):
    args = arguments(tmp_path, pair, T - 1, T, T + 1, T + 300, T + 600, T + 601)
    report = evidence.review_plan(**args)
    assert report["status"] == "differences" and report["differences"] == ["request_differences"]
    archive = report["comparison"]
    assert archive["status"] == "consistent" and archive["missing_frames"] == 0
    assert archive["request_coverage"] == {
        "total": 6, "outside_window": 2, "missing": 1, "unmatched": 0,
        "matched": 3, "mismatches": {}, "condition_frames": 3,
        "recorded_conditions": {
            "unknown_orders": 1, "aud_disagreement": 1,
            "no_aligned_trade": 1, "no_usable_quote": 1,
        },
    }


def test_matching_requests_cannot_erase_an_unrequested_gap(tmp_path, pair):
    raw, segments = pair
    tape = json.loads(raw)["tape"]
    del tape["frames"][1]
    raw = encode(dict(tape=tape, sha256=digest(tape))).encode()
    args = arguments(tmp_path, (raw, segments), T, T + 600)
    report = evidence.review_plan(**args)
    assert report["differences"] == ["archive_differences"]
    assert report["comparison"]["missing_frames"] == 1
    assert report["comparison"]["request_coverage"]["matched"] == 2


def test_veto_and_unknown_order_remain_visible_with_conflicting_receipt(tmp_path, pair):
    raw, segments = pair
    tape = json.loads(raw)["tape"]
    tape["frames"][1]["symbols"][BTC]["selected"]["received_ms"] -= 1
    raw = encode(dict(tape=tape, sha256=digest(tape))).encode()
    report = evidence.review_plan(**arguments(tmp_path, (raw, segments), T + 300))
    assert report["differences"] == ["archive_differences", "request_differences"]
    counts = report["comparison"]["request_coverage"]
    assert counts["matched"] == 0 and counts["unmatched"] == 1
    assert counts["mismatches"] == {"primary_receipt_mismatch": 1}
    assert counts["recorded_conditions"]["unknown_orders"] == 1
    assert counts["recorded_conditions"]["aud_disagreement"] == 1


def test_expected_source_and_revision_cannot_relabel_the_original(tmp_path, pair):
    args = arguments(tmp_path, pair, T)
    report = evidence.review_plan(**{**args, "source": "historical", "revision": "b" * 40})
    assert report["status"] == "differences"
    assert report["differences"] == ["source_mismatch", "revision_mismatch"]
    assert report["declared_source"] == "synthetic" and report["declared_revision"] == "a" * 40
    assert report["comparison"]["request_coverage"]["recorded_conditions"] == {}


@pytest.mark.parametrize("raw", [
    b"[]", b"{}", b"[null]", b"[1]", b"[{}]", b" " * 1_000_001,
    encode([order(T), order(T)]).encode(), encode([order(T), order(T - 1)]).encode(),
    encode([order(T)]).replace('"side":', '"side":"sell","side":').encode(),
    encode([{**order(T), "decision_ms": True}]).encode(),
    encode([{**order(T), "decision_ms": 4_102_444_800_001}]).encode(),
    encode([{**order(T), "symbol": "unknown"}]).encode(),
    encode([{**order(T), "side": "short"}]).encode(),
    encode([{**order(T), "quantity": "NaN"}]).encode(),
    encode([{**order(T), "limit": {"price": "100", "policy": "REST"}}]).encode(),
])
def test_invalid_plans_never_return_partial_results(tmp_path, pair, raw):
    args = arguments(tmp_path, pair, T)
    args["plan"].write_bytes(raw)
    with pytest.raises((ValueError, TypeError, FeedError)):
        evidence.review_plan(**{**args, "plan_sha256": sha(raw)})


@pytest.mark.parametrize("change", [{"revision": "abridged"}, {"source": "inferred"}])
def test_malformed_expectations_refused(tmp_path, pair, change):
    args = arguments(tmp_path, pair, T)
    with pytest.raises(ValueError):
        evidence.review_plan(**{**args, **change})


def test_changed_plan_during_review_fails(tmp_path, pair, monkeypatch):
    args = arguments(tmp_path, pair, T)
    original = evidence.load_pair

    def change(*a, **kw):
        args["plan"].write_bytes(encode([order(T + 1)]).encode())
        return original(*a, **kw)

    monkeypatch.setattr(evidence, "load_pair", change)
    with pytest.raises(ValueError):
        evidence.review_plan(**args)


@pytest.mark.parametrize("case,code", [
    ("veto", 0), ("missing", 1), ("source", 1), ("wrong_plan", 2), ("wrong_pair", 2),
])
def test_private_cli_is_read_only(tmp_path, monkeypatch, capsys, pair, case, code):
    args = arguments(tmp_path, pair, T + (1 if case == "missing" else 300))
    before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    monkeypatch.setattr(sys, "argv", [
        "script", "review", NAME, "--source", "historical" if case == "source" else "synthetic",
        "--revision", SOURCE["revision"], "--plan", str(args["plan"]),
        "--sha256", "0" * 64 if case == "wrong_pair" else args["expected_sha256"],
        "--plan-sha256", "0" * 64 if case == "wrong_plan" else args["plan_sha256"],
    ])
    assert evidence.main() == code
    output = capsys.readouterr()
    assert not output.err and all(s not in output.out for s in ("private_", "secret-", str(T)))
    assert before == {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    if code == 2:
        assert "incomplete" in output.out and "sha256" not in output.out
    else:
        result = json.loads(output.out)
        assert result["status"] == ("consistent" if code == 0 else "differences")
        assert result["plan_sha256"] == args["plan_sha256"]
        if case == "veto":
            assert result["comparison"]["request_coverage"]["recorded_conditions"]["unknown_orders"]
