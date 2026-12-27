"""Independent reconstruction of the fixed search, its cutoffs and the held-out scores."""

import json
import socket
from dataclasses import replace
from decimal import ROUND_FLOOR, Context, Inexact, localcontext
from fractions import Fraction

import pytest

from app.backtest.replay import sha
from app.influences.registry import encode
from app.learning.model import restore
from app.optimisation import experiment, run, verify
from app.optimisation.ranking import TRIALS
from app.optimisation.search import check_prefix, fit, recover, search
from scripts.optimisation_demo import PIN, summary


@pytest.fixture(scope="module")
def report():
    def refuse(*args, **kwargs):
        pytest.fail("network access")

    with pytest.MonkeyPatch.context() as guard:
        guard.setattr(socket, "socket", refuse)
        guard.setattr(socket, "getaddrinfo", refuse)
        with localcontext(Context(prec=4, rounding=ROUND_FLOOR, traps=[Inexact])):
            raw = run()
        verify(raw, PIN)
    return json.loads(raw)


def test_closed_run_and_zero_credit(report, learning_blocks):
    assert sha(encode(report)) == PIN
    assert report["source"] == "synthetic" and report["initial_aud"] == "50.00"
    assert all(report[k] is False for k in (
        "promotion", "activation", "autonomous_learning", "execution",
    ))
    compact = summary(report)
    assert compact["decision"]["reason"] == "retain_prior"
    assert compact["decision"]["selected"] == "prior"
    assert all(compact[k] == 0 for k in (
        "credited_learning_days", "credited_paper_days", "credited_trades",
    ))
    with pytest.raises(TypeError):
        run("live")
    assert report["distinct_pairs"] == [16] * 8
    seen = {obs.x for b in learning_blocks for obs in b.features}
    for i, b in enumerate(report["evidence"]):
        assert b["index"] == i + 8
        pairs = {tuple(row["x"]) for row in b["features"]}
        assert len(pairs) == 16 and not pairs.intersection(seen)
        seen.update(pairs)


def test_all_42_fits_and_losses(report):
    study = report["validation"]
    blocks = report["evidence"]
    assert sha(encode(study)) == experiment.LOCK_PIN
    assert sha(encode(blocks[:6])) == study["history_sha256"]
    expected = [(i, k) for i in (3, 4, 5) for k in ("baseline", "stress")]
    assert [(f["index"], f["case"]) for f in study["folds"]] == expected
    for j, fold in enumerate(study["folds"]):
        i, case = expected[j]
        assert set(fold["results"]) == set(TRIALS)
        for name, trial in fold["results"].items():
            checkpoint = trial["fit"]
            indexes = list(range(i - 2 if name.endswith("_recent") else 0, i))
            assert checkpoint["blocks"] == indexes
            assert checkpoint["mature_ms"] == blocks[i - 1][case][-1]["mature_ms"]
            assert checkpoint["mature_ms"] < blocks[i]["features"][0]["at_ms"]
            model = restore(encode(checkpoint["state"]), checkpoint["sha256"])
            assert model.seen == 24 * len(indexes)
            assert model.wins == sum(y["won"] for n in indexes for y in blocks[n][case])
            if name.startswith("book_"):
                assert not Fraction(model.slopes[0])
            if name.startswith("return_"):
                assert not Fraction(model.slopes[1])
            loss = sum(
                (Fraction(p) - y["won"]) ** 2
                for p, y in zip(trial["forecasts"], blocks[i][case], strict=True)
            )
            result = study["decision"]["trials"][name]
            assert loss == Fraction(result["fold_sse"][j])
            assert trial["scores"]["brier"] == format(loss / 24, ".12f")
            assert result["eligible"] is (name == "prior")


@pytest.mark.parametrize("case", ["baseline", "stress"])
def test_final_comparison_without_reselection(report, case):
    trials = report["final"][case]
    assert set(trials) == {"prior", "full_all"}
    for name, result in trials.items():
        saved = next(r for r in report["validation"]["frozen"]
                     if r["trial"] == name and r["case"] == case)
        assert saved["blocks"] == list(range(6))
        model = restore(encode(saved["state"]), result["fit_sha256"])
        loss = Fraction()
        wins = 0
        for i, period in zip((6, 7), result["periods"], strict=True):
            b = report["evidence"][i]
            assert period["index"] == i
            for f, y, p in zip(b["features"], b[case], period["forecasts"], strict=True):
                assert saved["mature_ms"] < f["at_ms"]
                assert p == (model.prior() if name == "prior" else model.predict(tuple(f["x"])))
                loss += (Fraction(p) - y["won"]) ** 2
                wins += y["won"]
        assert result["scores"]["brier"] == format(loss / 48, ".12f")
        assert wins == result["scores"]["wins"] == (28 if case == "baseline" else 21)
    assert trials["prior"]["scores"]["brier"] < trials["full_all"]["scores"]["brier"]
    assert trials["prior"]["scores"]["accuracy"] == trials["full_all"]["scores"]["accuracy"]
    assert all(p["quotes"]["selected"] == 0 for p in trials["prior"]["periods"])
    net = [p["quotes"]["net_aud"] for p in trials["full_all"]["periods"]]
    assert net == (["-0.40965844", "0.63425279"] if case == "baseline"
                   else ["-0.64746556", "0.44292630"])


def test_future_outcome_cannot_change_selection_or_forecasts(optimisation_blocks):
    first, last = optimisation_blocks[-2:]
    y = first.baseline[0]
    flipped = replace(y, debit_aud=y.proceeds_aud, proceeds_aud=y.debit_aud,
                      net_aud=y.net_aud.removeprefix("-") if not y.won else "-" + y.net_aud,
                      won=not y.won)
    altered = replace(first, baseline=(flipped, *first.baseline[1:]))
    lock = encode(search(optimisation_blocks[:6]))
    original = experiment._audit(lock, (first, last))
    changed = experiment._audit(lock, (altered, last))
    assert original["stress"] == changed["stress"]
    for name, before in original["baseline"].items():
        after = changed["baseline"][name]
        assert before["scores"] != after["scores"]
        assert before["periods"][0]["forecasts"] == after["periods"][0]["forecasts"]
        assert before["periods"][1] == after["periods"][1]
    with pytest.raises(ValueError, match="reordered"):
        search(optimisation_blocks)


def test_immature_and_late_evidence(optimisation_blocks):
    prefix = optimisation_blocks[:3]
    cutoff = prefix[-1].baseline[-1].mature_ms
    with pytest.raises(ValueError, match="immature"):
        fit(prefix, "baseline", "full_all", cutoff)
    trained = fit(prefix, "baseline", "full_all", cutoff + 1)
    f = optimisation_blocks[3].features[0]
    for rows in ((), (replace(f, available_ms=(f.at_ms,)),), prefix[0].features):
        with pytest.raises(ValueError, match="forecast before"):
            trained.forecast(rows)


def test_duplicate_and_missing_evidence(optimisation_blocks):
    a, b = optimisation_blocks[:2]
    repeated = replace(b.features[0], x=a.features[0].x)
    with pytest.raises(ValueError, match="repeated"):
        check_prefix((a, replace(b, features=(repeated, *b.features[1:]))), 2)
    with pytest.raises(ValueError):
        check_prefix((replace(a, stress=a.stress[:-1]),), 1)
    with pytest.raises(ValueError, match="reordered"):
        search(optimisation_blocks[1:7])


def test_changed_selection_stops_before_reserved_periods(monkeypatch, optimisation_blocks):
    def development_only(index, ticks):
        assert index < 14
        return optimisation_blocks[index - 8]

    monkeypatch.setattr(experiment, "_block", development_only)
    monkeypatch.setattr(experiment, "search", lambda blocks: {"selected": "full_all"})
    with pytest.raises(ValueError, match="unexpected development"):
        run()


def test_reject_altered_report_and_recover(report, monkeypatch):
    raw = encode(report)
    with pytest.raises(ValueError, match="lock mismatch"):
        recover(encode(report["validation"]) + b" ", experiment.LOCK_PIN)
    for bad in (b"", b"x" * (experiment.MAX_BYTES + 1), raw[:-1], "report"):
        with pytest.raises(ValueError, match="digest mismatch"):
            verify(bad, PIN)
    monkeypatch.setattr(experiment, "run", lambda: raw)
    bad = encode({**report, "credited_trades": 500})
    with pytest.raises(ValueError, match="reproduction failed"):
        verify(bad, sha(bad))


def test_dashboard_study_matches_reviewed_search(report):
    from pathlib import Path

    from scripts.dashboard_research import summary as project

    expected = Path(__file__).resolve().parents[2] / "frontend/src/study.json"
    assert json.dumps(project(encode(report)), indent=2) + "\n" == expected.read_text("ascii")
    with pytest.raises(ValueError, match="unexpected M9 study"):
        project(encode({**report, "credited_trades": 500}))
