"""Compare every isolated policy, including conditions with insufficient evidence."""

import json
from copy import deepcopy
from dataclasses import replace
from decimal import Decimal as D
from pathlib import Path

import pytest
import test_interrupted_review as fixture
from test_forward_accounts import T, tape
from test_horizon_entry import BTC, ETH, pair
from test_interrupted_review import contents
from test_interrupted_review import providers as providers  # noqa: F401
from test_interrupted_review import ticks as ticks  # noqa: F401

from app.forward.accounts import Forward
from app.horizons import learning
from app.horizons.comparison import Comparison
from app.horizons.entry import Entries
from app.horizons.lab import Analysis
from app.horizons.learning import HORIZONS, Study
from app.horizons.report import OUTPUT, TEMPLATE, compare, render
from app.horizons.stationary import FOLDER, REVISION
from app.horizons.strategies import NAMES
from scripts import windows_comparison as cli


def prepared(prices):
    study = Study()
    for i, price in enumerate(prices):
        study.step(i*2000, price)
    return study


def frozen(h, prediction, error=0, scored=8):
    example, flat = h.queue[-1]
    h.queue[-1] = replace(example, forecasts=(0, 0, 0, prediction)), flat
    errors = h.results[-1].errors
    errors.clear()
    errors.extend([(error, 0)] * scored)


@pytest.mark.parametrize("seconds", HORIZONS)
def test_forecast_gates_both_patterns_and_freezes_each_holding_limit(seconds, monkeypatch):
    # Give each pattern a full uninterrupted tape. Keep only the selected clock
    # and one comparator for the controlled forecasts below.
    other = 14400 if seconds != 14400 else 3600
    monkeypatch.setattr(learning, "HORIZONS", (seconds, other))
    ticks = max(8, seconds)//2
    for path, ids in (([105, 104, 98, 99, 100], {"bottom"}),
                      ([97, 98, 99, 100, 101], {"peak", "trailing"})):
        prices = [pair(path[(4*i+ticks//2)//ticks]) for i in range(ticks+1)]
        study = prepared(prices)
        assert study.pattern(BTC, seconds) == tuple(value-.5 for value in path)
        h, comparator = study._models[BTC]
        comparator.results[-1].errors.clear()

        def choices(prices=prices, study=study):
            return Entries().step(prices[-1], study, fixed_s=seconds)

        frozen(h, .04, scored=7)
        assert not choices()
        frozen(h, .001)
        assert not choices()
        frozen(h, .004)
        assert set(choices()) == ids  # still only one scored horizon
        frozen(comparator, .05)
        assert set(choices()) == ids | {"adaptive_exit"}
        assert all(item.horizon_s == seconds for item in choices().values())
        frozen(h, .004, error=30)
        assert set(choices()) == ids  # exactly ten bp after the error deduction
        frozen(h, .004, error=29)
        assert choices()["adaptive_exit"].edge_bps == 11
        frozen(h, -.001)
        assert not choices()  # a different horizon cannot lend its edge


def test_rank_only_eligible_assets_and_never_reuse_a_pre_gap_forecast():
    prices = [pair(100+i, 100+i*2) for i in range(5)]
    study = prepared(prices)
    frozen(study._models[BTC][0], .01)
    frozen(study._models[ETH][0], -.01)
    assert Entries().step(prices[-1], study)["peak"].symbol == ETH
    assert Entries().step(prices[-1], study, fixed_s=5)["peak"].symbol == BTC
    study.step(10_000, {})
    assert not Entries().step({}, study, fixed_s=5)
    with pytest.raises(ValueError):
        Entries().step({}, study, fixed_s=20)


@pytest.mark.parametrize("long_rise", [True, False])
def test_one_minute_and_adjacent_quotes_can_disagree_on_the_same_tape(long_rise):
    # The minute checkpoints are at 0, 14, 30, 44, 60 seconds (ties go earlier).
    prices = [pair(100)]*31
    if long_rise:
        for i, price in zip((0, 7, 15, 22, 30), (95, 96, 97, 98, 100), strict=True):
            prices[i] = pair(price)
    else:
        prices[-5:] = [pair(value) for value in (95, 96, 97, 98, 100)]
    study = prepared(prices)
    for h in study._models[BTC]:
        frozen(h, .01)
    entry = Entries()
    before = study.view()
    minute = entry.step(prices[-1], study, fixed_s=60)
    short = entry.step(prices[-1], study, fixed_s=5)
    control = entry.step(prices[-1], study)
    assert ("peak" in minute) == long_rise
    assert ("peak" in short) == ("peak" in control) == (not long_rise)
    assert before == study.view()
    if long_rise:
        assert minute["peak"].edge_bps == pytest.approx(10_000*((99.5/94.5)*(99.5/100)-1))
        assert minute["peak"] == minute["trailing"]
        assert minute["peak"].horizon_s == 60


@pytest.mark.parametrize("explicit", [True, False])
def test_gap_disables_fixed_pattern_until_full_new_history_even_with_scores(explicit):
    study = prepared([pair(100+i) for i in range(51)])
    assert study.pattern(BTC, 30)
    if explicit:
        study.step(102_000, {})
        assert study.pattern(BTC, 30) is None
    for i in range(16):
        price = pair(100+i)
        study.step(104_000+2000*i, price)
        if i >= 4:
            frozen(study._models[BTC][HORIZONS.index(30)], .01)
            assert "peak" in Entries().step(price, study)
        assert bool(study.pattern(BTC, 30)) == (i == 15)
        assert bool(Entries().step(price, study, fixed_s=30)) == (i == 15)


def test_same_verified_inputs_independent_cash_fees_and_controls():
    path = [*range(92, 122), 121, 117, 117, 116, 116, 118, 118, 115, 110, 111, 112, 112]
    engine, matrix = Forward(T), Comparison()
    controls = {p.name: Analysis(p.name) for p in engine.profiles}
    with pytest.raises(ValueError):
        matrix.report("synthetic")
    for i, raw in enumerate(tape(path)):
        ev, result = engine.step(raw, False)
        matrix.step(engine, ev, result)
        for p in engine.profiles:
            controls[p.name].add(p, ev, result)
        if i == 30:
            initial = matrix.report("synthetic")
            frozen_report = deepcopy(initial)
    assert initial == frozen_report
    final = matrix.report("synthetic")
    assert final["samples"] == final["eligible"] == len(path)
    assert final["longest_clean_s"] == (len(path)-1)*2
    assert final["credit"] == 0 and len(final["profiles"]) == 2
    wallets = [c.strategy.account.paper for p in matrix.profiles.values()
               for h in p.cells.values() for c in h.values()]
    assert len({id(w) for w in wallets}) == 88
    for profile in final["profiles"]:
        name = profile["name"]
        control = controls[name].strategies.view()
        for a, b in zip(control, profile["controls"], strict=True):
            assert a["summary"].items() <= b.items()
        assert [h["seconds"] for h in profile["horizons"]] == list(HORIZONS)
        for h in profile["horizons"]:
            assert [r["id"] for r in h["accounts"]] == list(NAMES)
            for row in h["accounts"]:
                assert row["positions"] == row["closed"] + int(row["holding"])
                assert row["opportunities"] >= row["requests"] >= row["positions"]
                if h["seconds"] >= 60:
                    assert not row["requests"] and D(row["fees_aud"]) == 0
                if row["positions"]:
                    assert D(row["fees_aud"]) > 0
        peak = profile["horizons"][1]["accounts"][1]
        assert peak["triggers"] and peak["loss_breaches"] and D(peak["worst_overrun_aud"]) > 0
    assert len({p["horizons"][1]["accounts"][1]["fees_aud"] for p in final["profiles"]}) == 2
    with pytest.raises(ValueError):
        matrix.step(engine, ev, result)
    with pytest.raises(ValueError):
        matrix.report("synthetic")


def test_only_fully_verified_copies_publish_and_never_replace(tmp_path, providers, ticks,
                                                            monkeypatch):
    monkeypatch.setattr(fixture, "PIN", REVISION)
    source = fixture.write(tmp_path/FOLDER, providers, ticks[:6]+ticks[7:12], "pause")
    before = contents(source.root)
    report = compare(source.root, T+40_000, lambda _: None)
    assert report["missed"] == 1 and report["samples"] == 11 and report["eligible"] == 10
    assert report["longest_clean_s"] == 10
    assert report["source"] == "paused_copy" and report["credit"] == 0
    checkout = tmp_path/"study"
    (checkout/"logs").mkdir(parents=True)
    monkeypatch.setattr(cli, "time_ns", lambda: (T+40_000)*1_000_000)
    summary = cli._run(checkout)
    assert summary["status"] == "verified" and len(summary["scored"][1]) == len(HORIZONS)
    output = checkout/"logs"/OUTPUT
    assert output.read_bytes() == render(report, TEMPLATE.read_text("utf-8"))
    assert str(tmp_path) not in output.read_text("utf-8")
    assert all(k not in json.dumps(report) for k in ("run_id", "order_id", "revision", "ANCHOR"))
    with pytest.raises(ValueError):
        cli._run(checkout)
    assert contents(source.root) == before
    output.unlink()
    (source.root/"STOP").touch()
    with pytest.raises(ValueError):
        cli._run(checkout)
    assert not output.exists()


def test_no_secret_text_or_network_on_failure(monkeypatch, capsys):
    def fail(_):
        raise ValueError("private value")

    monkeypatch.setattr(cli, "_prepare", fail)
    monkeypatch.setattr(cli.sys, "argv", ["compare", REVISION])
    assert cli.main() == 2
    lines = capsys.readouterr().out
    assert "private" not in lines and REVISION not in lines
    assert json.loads(lines.splitlines()[-1])["restart_authorised"] is False
    for event in ("socket.connect", "socket.bind", "subprocess.Popen", "os.startfile", "os.system"):
        with pytest.raises(PermissionError):
            cli._offline(event, ())
    payload = dict(scope="m13_horizon_comparison", version=1, source="synthetic", credit=0,
                   label="</script><script>alert(1)</script>")
    assert b"</script><script>" not in render(payload, TEMPLATE.read_text("utf-8"))
    with pytest.raises(ValueError):
        render({**payload, "value": float("inf")}, TEMPLATE.read_text("utf-8"))
    assert Path(cli.SCRIPT).with_name("windows_forward.py").is_file()


def test_output_directory_replacement_fails_before_publication(tmp_path, monkeypatch):
    from app.horizons import report as output

    logs = tmp_path/"logs"
    logs.mkdir()

    def swapped(*args):
        logs.rename(tmp_path/"changed")
        logs.mkdir()
        return dict(scope="m13_horizon_comparison", version=1, source="paused_copy", credit=0)

    monkeypatch.setattr(output, "compare", swapped)
    with pytest.raises(ValueError):
        cli._run(tmp_path)
    assert not any(logs.iterdir()) and not any((tmp_path/"changed").iterdir())


def test_compare_guard_uses_expected_bootstrap_and_never_opens_trial():
    from hashlib import sha256

    path = cli.SCRIPT.with_name("windows_forward.py")
    assert sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest() == cli.BOOTSTRAP
    assert cli.SCRIPT.name == "windows_comparison.py"
    for word in ("_acquire(", "_seal_stop(", "launch(", "TRIAL_C", ".connect(", "input("):
        assert word not in cli.SCRIPT.read_text("utf-8")
