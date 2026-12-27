"""Temporal isolation, disjoint blocks, evidence refusal and locked final evaluation."""

import json
import socket
from dataclasses import replace
from decimal import ROUND_FLOOR, Context, Inexact, localcontext
from fractions import Fraction

import pytest

from app.influences.registry import encode
from app.learning import experiment as study
from app.learning import run, verify
from app.learning.data import COSTS, _block, _features, _label, sha, tape
from app.learning.model import restore
from scripts.learning_demo import PIN, summary


@pytest.fixture(scope="module")
def report():
    def refuse(*args, **kwargs):
        pytest.fail("unexpected network access")

    with pytest.MonkeyPatch.context() as guard:
        guard.setattr(socket, "socket", refuse)
        guard.setattr(socket, "getaddrinfo", refuse)
        with localcontext(Context(prec=3, rounding=ROUND_FLOOR, traps=[Inexact])):
            raw = run()
        assert sha(raw) == PIN
        verify(raw, PIN)
    return raw


def test_plan_has_no_execution_promotion_or_external_input(report):
    data = json.loads(report)
    assert data["source"] == "synthetic" and data["initial_aud"] == "50.00"
    assert all(data[k] is False for k in (
        "promotion", "execution", "autonomous_learning", "activation",
    ))
    assert len(data["evidence"]) == 8
    assert sha(encode(data["evidence"])) == study.DATA_PIN
    with pytest.raises(TypeError):
        run("history")
    seen = set()
    for block in data["evidence"]:
        inputs = block["features"]
        vectors = {tuple(row["x"]) for row in inputs}
        assert len(inputs) == 24 and len(vectors) == 12
        assert not seen.intersection(vectors)
        seen.update(vectors)
        assert all(max(row["available_ms"]) == row["at_ms"] - 500 for row in inputs)
    assert set(data["studies"]) == {"baseline", "stress"}


@pytest.mark.parametrize("case", ["baseline", "stress"])
def test_folds_maturity_recovery_and_independent_final_scores(report, case):
    data = json.loads(report)
    result = data["studies"][case]
    compact = summary(data)["studies"][case]
    assert [f["phase"] for f in result["folds"]] == [
        "reference", "validation", "validation", "test", "test",
    ]
    assert compact["drift_alert_blocks"] == [5, 6] and compact["rollback_verified"]
    fits = result["checkpoints"]
    old = restore(encode(fits["3"]["full"]["state"]), study.REFERENCE_PINS[case])
    paired = {arm: [] for arm in study.ARMS}
    for index, fold in enumerate(result["folds"], 3):
        n = min(index, 6)
        assert fold["index"] == index and fold["train_blocks"] == n
        state = fits[str(n)]
        assert state["case"] == case
        assert state["full"]["state"]["seen"] == 24 * n
        block = data["evidence"][index]
        for p, x, y in zip(fold["predictions"], block["features"], block[case], strict=True):
            assert p["symbol"] == x["symbol"] == y["symbol"]
            assert state["last_maturity_ms"] < p["at_ms"] == x["at_ms"] == y["at_ms"]
            assert p["case"] == y["cost_case"] == case
            assert p["input_sha256"] == sha(encode(x))
            assert p["fit_sha256"] == sha(encode([fits["3"], state]))
            assert y["mature_ms"] == p["at_ms"] + 3000 <= fold["scored_at_ms"]
            assert p["probabilities"]["frozen"] == old.predict(tuple(x["x"]))
            if index >= 6:
                for arm in paired:
                    paired[arm].append((Fraction(p["probabilities"][arm]), y["won"]))
    for arm, pairs in paired.items():
        scores = compact["final_scores"][arm]
        assert len(pairs) == scores["n"] == 48
        assert scores["wins"] == sum(y for _, y in pairs)
        squared = sum((p - y) ** 2 for p, y in pairs)
        accuracy = sum((p > Fraction(1, 2)) == y for p, y in pairs)
        assert scores["brier"] == format(squared / 48, ".12f")
        assert scores["accuracy"] == format(Fraction(accuracy, 48), ".12f")
    scores = result["test"]
    assert scores["prior"]["brier"] < scores["challenger"]["brier"] < scores["frozen"]["brier"]


def test_training_cutoff_ties_overlap_and_missing_blocks(learning_blocks):
    prefix = learning_blocks[:3]
    end = prefix[-1].baseline[-1].mature_ms
    for cutoff in (end - 1, end):
        with pytest.raises(ValueError, match="matured"):
            study._fit(prefix, "baseline", cutoff)
    fit = study._fit(prefix, "baseline", end + 1)
    assert fit.full.seen == 72
    with pytest.raises(ValueError, match="unavailable"):
        study._predict(prefix[-1].features, fit, fit)
    with pytest.raises(ValueError, match="reordered"):
        study._fit(prefix[::-1], "baseline", end + 1)
    with pytest.raises(ValueError, match="prefix"):
        study._fit(learning_blocks[:7], "baseline", end + 1)
    with pytest.raises(ValueError, match="cost"):
        study._fit(prefix, "unknown", end + 1)


def test_no_score_before_maturity_or_with_wrong_cost_asset_or_size(learning_blocks):
    target = learning_blocks[3]
    before = target.features[0].at_ms
    a, b = [study._fit(learning_blocks[:3], k, before) for k, _ in COSTS]
    with pytest.raises(ValueError, match="incompatible"):
        study._predict(target.features, a, b)
    predictions = study._predict(target.features, a, a)
    labels = target.baseline
    end = labels[-1].mature_ms
    for rows, time in ((target.stress, end), (labels, end - 1), (labels[:-1], end),
                       ((labels[1], labels[0], *labels[2:]), end)):
        with pytest.raises(ValueError):
            study._pair(predictions, rows, time)
    assert len(study._pair(predictions, labels, end)["frozen"]) == 24


def test_changing_the_future_leaves_all_earlier_forecasts_intact(learning_blocks):
    # Reverse the first final BTC outcome after the prediction. No fit or other
    # forecast, even on the subsequent final day, may incorporate this result.
    ticks = tape(6)
    changed = tuple(replace(t, btc="101.30") if 6 <= i <= 9 else t for i, t in enumerate(ticks))
    revised = _block(6, changed)
    assert revised.tape_sha256 != learning_blocks[6].tape_sha256
    assert revised.features == learning_blocks[6].features
    after = (*learning_blocks[:6], revised, learning_blocks[7])
    for case, _ in COSTS:
        old, new = (study._study(blocks, case) for blocks in (learning_blocks, after))
        assert old["checkpoints"] == new["checkpoints"]
        assert old["folds"][:3] == new["folds"][:3]
        assert old["test"]["challenger"]["wins"] + 1 == new["test"]["challenger"]["wins"]
        for a, b in zip(old["folds"], new["folds"], strict=True):
            assert encode(a["predictions"]) == encode(b["predictions"])


@pytest.mark.parametrize("lag", [0, -1, 15001])
def test_tied_future_or_stale_inputs_fail(lag):
    at = 20000
    rows = tuple(dict(
        key=k, stage="observing", version=1, symbol="BTCUSDT", at_ms=at, reason=None, value="0",
        refs=[dict(event_ms=at - t, available_ms=at - t) for t in lags],
    ) for k, lags in (("return_bps", (1000, 500)), ("book_imbalance", (lag,))))
    with pytest.raises(ValueError, match="tied"):
        _features(at, "BTCUSDT", rows)


@pytest.mark.parametrize("bad", [
    {"ask_qty": "0.059"}, {"orders_known": False}, {"depth": False}, {"at_ms": 1},
])
def test_failed_window_is_never_encoded_as_a_loss(bad):
    ticks = tape(6)[:10]
    for window in (ticks[:-1], (*ticks[:-1], replace(ticks[-1], **bad))):
        with pytest.raises(ValueError, match="incomplete"):
            _label(window, "BTCUSDT", *COSTS[0])


def test_fail_closed_on_overlaps_omissions_and_coordinated_edits(learning_blocks, monkeypatch):
    blocks = learning_blocks
    last = blocks[-1]
    first, *rest = last.features
    copied = replace(first, x=blocks[0].features[0].x)
    altered = replace(first, rows_sha256="f" * 64)
    for variant in (
        blocks[:-1], blocks[::-1], (*blocks[:-1], replace(last, features=(copied, *rest))),
        (*blocks[:-1], replace(last, features=(altered, *rest))),
        (*blocks[:-1], replace(last, stress=last.stress[:-1])),
        (*blocks[:-1], replace(last, baseline=last.stress)),
    ):
        monkeypatch.setattr(study, "dataset", lambda v=variant: v)
        with pytest.raises(ValueError):
            run()


def test_bytes_and_semantic_tampering_cannot_verify(report, learning_blocks, monkeypatch):
    for bad in (b"", bytearray(report), report[:-1], b"x" * (study.MAX_BYTES + 1)):
        with pytest.raises(ValueError, match="digest"):
            verify(bad, PIN)
    monkeypatch.setattr(study, "dataset", lambda: learning_blocks)
    data = json.loads(report)
    data["studies"]["stress"]["folds"][3]["predictions"].pop()
    forged = encode(data)
    with pytest.raises(ValueError, match="reproduction"):
        verify(forged, sha(forged))
    swapped = dict(study.REFERENCE_PINS, baseline=study.REFERENCE_PINS["stress"])
    monkeypatch.setattr(study, "REFERENCE_PINS", swapped)
    with pytest.raises(ValueError, match="digest"):
        run()
