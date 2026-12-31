"""Only the opt-in reader adds fixed groups to the four control accounts."""

from copy import deepcopy
from decimal import Decimal as D
from pathlib import Path

import pytest
from test_forward_accounts import T, tape
from test_horizon_reader import PIN, append, files
from test_horizon_reader import journal as journal  # noqa: F401

from app.horizons.comparison import Comparison
from app.horizons.lab import PROFILES, Lab
from app.horizons.learning import HORIZONS
from app.horizons.reader import Follower
from app.horizons.strategies import NAMES, Strategies


def test_live_fixed_groups_match_offline_costs_risk_and_controls_without_writing(journal):
    path = [*range(92, 122), 121, 117, 117, 116, 116, 118, 118, 115, 110, 111, 112, 112]
    lab = Lab(journal.root, T, PIN, fixed=True)
    rows = tape(path)
    for i, raw in enumerate(rows):
        append(journal, raw)
        if i == 30:
            while not lab.advance(raw["at_ms"]):
                assert lab.reader.seq < lab.reader.tail
            first = lab.snapshot("Baseline", "cash", raw["at_ms"])
            frozen = deepcopy(first)

    now = rows[-1]["at_ms"]
    before = files(journal)
    assert lab.advance(now) and first == frozen
    control = Lab(journal.root, T, PIN)
    experiment = Comparison()
    offline = Follower(journal.root, experiment.step, PIN)
    for src in (control.reader, offline):
        while not src.poll(now):
            assert src.seq < src.tail
    assert control.advance(now)
    report = experiment.report("synthetic")
    assert offline.head == lab.reader.head == control.reader.head == journal.head

    wallets, costs = set(), set()
    for name, expected in zip(PROFILES, report["profiles"], strict=True):
        analysis = lab.studies[name]
        for group in (analysis.strategies, *analysis.fixed.values()):
            wallets.update(id(a.account.paper) for a in group.accounts.values())
        view = lab.snapshot(name, "adaptive", now)
        assert view["credit"] == 0 and view["status"] == "following"
        groups = view.pop("fixed_strategies")
        old = control.snapshot(name, "adaptive", now)
        assert "fixed_strategies" not in old
        assert view.pop("free_bytes") >= 0 and old.pop("free_bytes") >= 0
        assert view == old
        assert [g["seconds"] for g in groups] == list(HORIZONS)
        for group, reference in zip(groups, expected["horizons"], strict=True):
            assert [a["id"] for a in group["accounts"]] == list(NAMES)
            for row, target in zip(group["accounts"], reference["accounts"], strict=True):
                assert row["summary"].items() <= target.items()
                assert row["horizon_s"] in (None, group["seconds"])
                assert row["point"]["at_ms"] == now
                for field in ("id", "budget_aud", "exit_floor_aud", "exit_reason", "triggers",
                              "worst_overrun_aud", "loss_breaches"):
                    assert row[field] == target[field]
        peak = groups[1]["accounts"][1]
        assert peak["triggers"] and peak["loss_breaches"] and D(peak["worst_overrun_aud"]) > 0
        costs.add(D(peak["summary"]["fees_aud"]))
    assert len(wallets) == 88 and len(costs) == 2 and min(costs) > 0
    assert files(journal) == before


def test_only_verified_ticks_reach_live_groups_and_gaps_remain_visible(journal):
    lab = Lab(journal.root, T, PIN, fixed=True)
    rows = tape([100]*20)
    for raw in rows[:18]:
        append(journal, raw)
    now = rows[-1]["at_ms"]
    assert not lab.advance(now)
    with pytest.raises(ValueError):
        lab.snapshot("Stress", "cash", now)
    assert lab.advance(now)
    append(journal, rows[-1])
    assert lab.advance(now)
    view = lab.snapshot("Stress", "btc", now)
    assert view["samples"] == 19 and view["eligible"] == 18
    assert all(not r["pending"] for r in view["learning"]["rows"])
    for group in view["fixed_strategies"]:
        for row in group["accounts"]:
            assert row["point"]["action"] == "gap" and row["summary"]["missing"] == 1
            assert D(row["summary"]["fees_aud"]) == 0
    (journal.root/"STOP").touch()
    with pytest.raises(ValueError):
        lab.advance(now)
    assert lab.reader.failed
    with pytest.raises(ValueError):
        lab.snapshot("Stress", "cash", now)


@pytest.mark.parametrize("value", [0, 20, 5.0, "10", True])
def test_fixed_timing_requires_an_explicit_supported_horizon(value):
    with pytest.raises(ValueError):
        Strategies("Baseline", fixed_s=value)


def test_strategy_choices_use_checked_local_groups_only():
    assets = Path(__file__).parents[1]/"app/horizons"
    html = (assets/"index.html").read_text("utf-8")
    script = (assets/"lab.js").read_text("utf-8")
    assert 'id="strategyControl" hidden' in html and 'value="control"' in html
    assert 'aria-controls="strategyResults strategyCards"' in html
    assert 'aria-describedby="strategyRule"' in html
    assert 'groups.length === horizons.length' in script
    assert 'group.seconds === horizons[i]' in script
    assert 'checkGroup(d,group.accounts,group.seconds)' in script
    assert 'row.horizon_s===seconds' in script
    assert 'observed.fixed === (groups !== undefined)' in script
    assert 'group ? group.accounts : data.strategies' in script
    assert script.count("fetch(") == 1
