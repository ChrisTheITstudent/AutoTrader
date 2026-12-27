"""Independent arithmetic, causality, selection, failure and restart checks."""

import json
from dataclasses import replace
from decimal import Decimal as D
from functools import cache
from hashlib import sha256

import pytest

from app.backtest.design import BASE, STRESS
from app.competition import replay
from app.competition.decisions import Past, alert, plan, propose, regime, select
from app.competition.paths import COUNT, START, WINDOW, tape
from app.competition.registry import Registry, Spec, rollback_exercise, roster
from app.ml_lab.design import ASSETS, BUY, HORIZONS, SPLIT, TEST, label, observe
from app.ml_lab.forecasts import Estimate, Fit
from app.ml_lab.ledger import matrix
from scripts import competition

ZERO = (0.0,) * 6
DIP = (0.0, 0.0, 0.0, -0.6, 0.0, 0.0)
BOUNCE = (0.0, 0.0, 0.0, 0.6, 0.0, 0.0)


def fit(name, net):
    def prediction(x, h=0):
        return Estimate(D(net), D(0), D(".7"))
    return Fit(name, (prediction,) * 3)


def test_signal_and_both_custom_experiments_use_only_prior_quotes():
    assert START == SPLIT + TEST
    assert [regime(x) for x in [(ZERO, ZERO), (DIP, DIP), (BOUNCE, BOUNCE), (DIP, ZERO)]] == [
        "Quiet", "Falling", "Rising", "Mixed",
    ]
    with pytest.raises(ValueError):
        regime((DIP,))
    with pytest.raises(ValueError):
        tape(True)
    with pytest.raises(ValueError):
        tape(COUNT)
    ticks = tape(0)
    at = ticks[0].at_ms + BUY
    with pytest.raises(ValueError):
        observe(ticks[:6], ASSETS[0], at)
    changed = (*ticks[:5], *(replace(t, btc="99.99", eth="99.98") for t in ticks[5:]))
    x, y = (tuple(observe(path[:5], a, at) for a in ASSETS) for path in (ticks, changed))
    fits = {n: fit(n, ".03") for n in ("Logistic", "Forest", "Ensemble")}
    history = {s.uid: () for s in roster()}
    assert plan(roster(), history, x, fits) == plan(roster(), history, y, fits)
    by_rule = {s.rule: s for s in roster()}
    reverse, agree = by_rule["reversal"], by_rule["consensus"]
    assert propose(reverse, (ZERO, DIP), fits).asset == 1
    assert not propose(reverse, (ZERO, (*DIP[:4], -0.1, 0.0)), fits).enter
    assert propose(agree, x, fits).enter
    assert not propose(replace(agree, threshold=D(".03")), x, fits).enter
    fits["Logistic"] = fit("Logistic", ".01")
    assert not propose(agree, x, fits).enter
    with pytest.raises(ValueError):
        propose(by_rule["adaptive"], x, fits)


def test_deterioration_and_causal_selection_without_lookahead():
    skipped = Past("Mixed", D(0), "Skipped")
    loss = Past("Mixed", D("-.02"), "Sold")
    small = Past("Mixed", D(".01"), "Sold")
    gain = Past("Falling", D(".012"), "Sold")
    open_gain = Past("Mixed", D(".5"), "Unfilled")
    assert not alert((loss, small, skipped, skipped, skipped))
    assert not alert((loss, open_gain) + (skipped,) * 4)
    assert alert((loss, small) + (skipped,) * 4)
    assert not alert((loss, small) + (skipped,) * 5)
    history = {s.uid: (skipped,) * WINDOW for s in roster()}
    history["logistic@1"] = (gain,) + (skipped,) * 5
    history["forest@1"] = (small,) + (skipped,) * 5
    assert select(roster(), history, "Mixed")[0] == "forest@1"
    assert select(roster(), history, "Falling")[0] == "logistic@1"
    history["logistic@1"] = (gain, open_gain) + (skipped,) * 4
    history["forest@1"] = (small, loss) + (skipped,) * 4
    assert select(roster(), history, "Mixed")[0] == "cash@1"
    history["forest@1"] = (gain,) * 5
    with pytest.raises(ValueError):
        select(roster(), history, "Mixed")
    with pytest.raises(ValueError):
        select(roster(), {}, "Rising")


@pytest.fixture(scope="module")
def paired():
    return {(i, cost): matrix(START+i, tape(i), cost)
            for i in range(2) for cost in (BASE, STRESS)}


def test_verified_restart_and_changes_to_registry_or_evidence(monkeypatch, paired):
    monkeypatch.setattr(replay, "COUNT", 2)
    monkeypatch.setattr(replay, "freeze", cache(replay.freeze))
    monkeypatch.setattr(replay, "matrix", lambda i, t, c: paired[i-START, c])
    original = tuple(replay.stream())
    token = replay.checkpoint(original[0])
    assert tuple(replay.stream(token)) == original[1:]
    assert not tuple(replay.stream(replay.checkpoint(original[1])))
    with pytest.raises(ValueError, match="checkpoint"):
        next(replay.stream(replace(token, baseline=token.baseline.upper())))
    with pytest.raises(ValueError, match="unmatched"):
        replay.checkpoint((original[0][0], original[1][1]))
    with pytest.raises(ValueError, match="checkpoint"):
        next(replay.stream(replace(token, length=True)))
    with pytest.raises(ValueError, match="checkpoint"):
        next(replay.stream(replace(token, stress=token.baseline)))
    with pytest.raises(ValueError, match="checkpoint"):
        next(replay.stream(token, rollback_exercise()))
    new = Spec("wide", 1, "Wider margin", "Challenger", "consensus", D(".04"))
    trial = Registry().register(new).retire("forest@1")
    changed = tuple(replay.stream(registry=trial))
    assert changed[0][0].digest != token.baseline
    assert changed[0][0].events[0] == original[0][0].events[0]
    assert changed[0][0].events[-1].spec == new
    with pytest.raises(ValueError, match="evidence"):
        replay._profile("bad", (original[0][0], original[0][0]))
    monkeypatch.setattr(replay, "matrix", lambda i, t, c: paired[0, BASE])
    with pytest.raises(ValueError, match="cost scenario"):
        next(replay.stream())
    monkeypatch.setattr(replay, "matrix", lambda i, t, c: paired[int(c == BASE), c])
    with pytest.raises(ValueError, match="identical evidence"):
        next(replay.stream())


def test_all_pinned_sales_selector_choices_and_alerts():
    raw = competition.FILE.read_bytes().replace(b"\r\n", b"\n")
    assert sha256(raw).hexdigest() == competition.PIN
    data = json.loads(raw)
    assert (data["credit"], data["initial"], data["source"]) == (0, "50.00", "synthetic")
    for profile, costs in zip(data["profiles"], (BASE, STRESS), strict=True):
        accounts = profile["accounts"]
        by_id = {a["uid"]: a["cases"] for a in accounts}
        assert list(by_id) == [s.uid for s in roster()]
        assert all(len(rows) == COUNT for rows in by_id.values())
        for i in range(COUNT):
            selector = by_id["adaptive@1"][i]
            scores = {"cash@1": D(0)}
            for a in accounts:
                uid = a["uid"]
                c = by_id[uid][i]
                assert c["id"] == i+1
                if c["status"] in ("Skipped", "Cash"):
                    assert D(c["net"]) == D(c["fees"]) == 0
                if c["status"] in ("Sold", "Unfilled"):
                    s = c["symbol"] + "USDT"
                    expected = label(START+i, tape(i), s, costs).net[HORIZONS.index(c["seconds"])]
                    if expected is None:
                        assert c["status"] == "Unfilled"
                        assert c["net"] == by_id[c["symbol"].lower()+"@1"][i]["net"]
                    else:
                        assert c["status"] == "Sold" and D(c["net"]) == expected
                current = by_id[uid][max(0, i+1-WINDOW):i+1]
                sold = [D(v["net"]) for v in current if v["status"] == "Sold"]
                assert c["alert"] == (len(current) == WINDOW and len(sold) >= 2 and sum(sold) < 0)
                if a["role"] not in ("Primary", "Challenger") or i < WINDOW:
                    continue
                history = by_id[uid][i-WINDOW:i]
                gross = sum(D(v["net"]) for v in history if v["status"] == "Sold")
                if gross <= 0:
                    continue
                for v in history:
                    if v["status"] == "Sold" and v["regime"] == selector["regime"]:
                        gross += D(v["net"]) / 2
                    if v["status"] == "Unfilled":
                        gross -= D(".02") + max(-D(v["net"]), D(0))
                scores[uid] = gross
            winner = max(scores, key=scores.get)
            assert selector["source"] == winner
            origin = by_id[winner][i]
            assert all(origin[k] == selector[k] for k in
                       ("net", "fees", "drawdown", "symbol", "seconds", "probability", "predicted"))
            assert selector["status"] == ("Skipped" if winner == "cash@1" else origin["status"])


def test_stress_holds_choices_fixed_and_rejects_untrusted_bytes(monkeypatch):
    data = json.loads(competition.FILE.read_bytes())
    base, stress = data["profiles"]
    assert competition.fixed_choices(base["accounts"][1], stress) == 0
    assert competition.fixed_choices(base["accounts"][2], stress) == sum(
        D(c["net"]) for c in stress["accounts"][2]["cases"]
    ) / COUNT
    monkeypatch.setattr(competition, "run", lambda: "{}")
    with pytest.raises(ValueError, match="unverified"):
        competition.check()
