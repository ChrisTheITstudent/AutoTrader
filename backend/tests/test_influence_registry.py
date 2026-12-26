"""Verify the offline catalogue, time-indexed lifecycle and retained registry bytes."""

import hashlib
import json
from dataclasses import FrozenInstanceError, replace

import pytest

from app.influences import CATALOGUE, DEFAULT, Change, Family, Registry, evaluate, verify
from app.influences.registry import MAX_TIME, definition
from scripts.influence_demo import START, example

DISCOVER = Change("last_price", 1, START + 100, "discovered", "reviewed_formula")
OBSERVE = Change("last_price", 1, START + 500, "observing", "synthetic_trial")
RETIRE = Change("last_price", 1, START + 1100, "retired", "trial_ended")


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def test_reviewed_definitions_and_units_are_unambiguous():
    assert {x.value for x in Family} == {
        "price", "technicals", "order_book", "volume", "trade_flow", "liquidity", "execution",
        "market_regimes", "seasonality", "correlations", "macroeconomics", "news", "sentiment",
        "asset_events", "on_chain", "portfolio", "data_quality",
    }
    assert len({(d.key, d.version) for d in CATALOGUE}) == len(CATALOGUE) == 14
    assert all(type(d.version) is int and d.version == 1 for d in CATALOGUE)
    assert {d.key: (d.family.value, d.stream, d.count, d.unit) for d in CATALOGUE} == {
        "last_price": ("price", "trade", 1, "USDT"),
        "return_bps": ("technicals", "trade", 2, "bps"),
        "flow_3": ("trade_flow", "trade", 3, "ratio"),
        "volume_3": ("volume", "trade", 3, "base_asset"),
        "mid_price": ("price", "depth", 1, "USDT"),
        "spread_bps": ("liquidity", "depth", 1, "bps"),
        "book_imbalance": ("order_book", "depth", 1, "ratio"),
        "bid_depth_5": ("liquidity", "depth", 1, "base_asset"),
        "book_delay_ms": ("data_quality", "depth", 1, "ms"),
        "ask_depth_5": ("liquidity", "depth", 1, "base_asset"),
        "depth_imbalance_5": ("order_book", "depth", 1, "ratio"),
        "trade_delay_ms": ("data_quality", "trade", 1, "ms"),
        "vwap_3": ("price", "trade", 3, "USDT"),
        "range_bps_3": ("technicals", "trade", 3, "bps"),
    }
    assert set(DEFAULT.at(1)) == set(CATALOGUE)
    assert {v.stage for v in DEFAULT.at(1).values()} == {"observing"}


def test_lifecycle_is_immutable_and_effective_at_each_boundary():
    spec = definition("last_price", 1)
    registry = Registry()
    previous = None
    for change in (DISCOVER, OBSERVE, RETIRE):
        original = registry
        registry = registry.append(change)
        assert original.at(MAX_TIME).get(spec) == previous
        assert registry.at(change.at_ms - 1).get(spec) == previous
        assert registry.at(change.at_ms)[spec] == registry.at(change.at_ms + 1)[spec] == change
        previous = change
    registry.at(MAX_TIME).clear()
    assert registry.at(MAX_TIME) == {spec: RETIRE}
    with pytest.raises(FrozenInstanceError):
        spec.version = 2
    with pytest.raises(FrozenInstanceError):
        registry.history[-1].stage = "active"
    with pytest.raises(FrozenInstanceError):
        registry.history = ()


@pytest.mark.parametrize("bad", [True, 1.0, "1", None, -1, MAX_TIME + 1])
def test_strict_time_and_version_types(bad):
    with pytest.raises(ValueError):
        Registry().at(bad)
    with pytest.raises(ValueError):
        Registry((replace(DISCOVER, at_ms=bad),))
    with pytest.raises(ValueError):
        Registry((replace(DISCOVER, version=bad),))


@pytest.mark.parametrize("history", [
    [DISCOVER], (None,), (DISCOVER,) * (3 * len(CATALOGUE) + 1),
    (replace(DISCOVER, key="unreviewed.module"),), (replace(DISCOVER, version=2),),
    (replace(DISCOVER, stage=None),), (replace(DISCOVER, reason=False),),
    (OBSERVE,), (RETIRE,), (DISCOVER, replace(DISCOVER, at_ms=START + 200)),
    (DISCOVER, replace(OBSERVE, at_ms=DISCOVER.at_ms)),
    (DISCOVER, replace(DISCOVER, key="mid_price", at_ms=DISCOVER.at_ms - 1)),
    (DISCOVER, replace(OBSERVE, reason="trial_ended")),
    (DISCOVER, OBSERVE, replace(OBSERVE, at_ms=START + 700)),
    (DISCOVER, OBSERVE, replace(RETIRE, reason="unchecked")),
    (DISCOVER, OBSERVE, RETIRE, replace(OBSERVE, at_ms=START + 1200)),
    (DISCOVER, RETIRE, replace(DISCOVER, at_ms=START + 1200)),
])
def test_invalid_changes_fail_closed(history):
    with pytest.raises(ValueError):
        Registry(history)


@pytest.mark.parametrize("stage", ["experimenting", "validated", "active", "monitoring", "live"])
def test_changes_never_authorise_activation(stage):
    with pytest.raises(ValueError):
        Registry((DISCOVER, OBSERVE)).append(replace(RETIRE, stage=stage))


def test_restore_needs_the_original_digest_and_exact_installed_catalogue():
    raw = DEFAULT.export()
    pin = digest(raw)
    assert Registry.restore(raw, pin) == DEFAULT
    with pytest.raises(ValueError):
        Registry.restore(Registry((DISCOVER, RETIRE)).export(), pin)
    # Even under a new digest, metadata and canonical encoding must match.
    for old, new in [
        (b'"unit":"USDT"', b'"unit":"AUD"'), (b'"version":1', b'"version":2'),
        (b'"max_age_ms":15000', b'"max_age_ms":15001'),
        (b'"source":"synthetic"', b'"source":"synthetic","source":"synthetic"'),
        (b'"stage":"observing"', b'"stage":"active"'),
    ]:
        changed = raw.replace(old, new, 1)
        assert changed != raw
        with pytest.raises(ValueError):
            Registry.restore(changed, digest(changed))
    document = json.loads(raw)
    document["catalogue"].append(document["catalogue"][0])
    duplicate = json.dumps(document, sort_keys=True, separators=(",", ":")).encode()
    with pytest.raises(ValueError):
        Registry.restore(duplicate, digest(duplicate))


def test_retirement_preserves_earlier_measurements_and_stops_later_observation():
    segments, _ = example()
    times = tuple(START + n for n in (99, 100, 101, 499, 500, 501, 1099, 1100, 1101))
    trial = Registry((DISCOVER, OBSERVE))
    final = trial.append(RETIRE)
    first = evaluate(segments, times, source="synthetic", registry=trial)
    report = evaluate(segments, times, source="synthetic", registry=final)
    rows = json.loads(report)["rows"]
    prefix = [r for r in json.loads(first)["rows"] if r["at_ms"] < RETIRE.at_ms]
    assert [r for r in rows if r["at_ms"] < RETIRE.at_ms] == prefix
    assert len(rows) == 16
    for row in rows:
        assert row["at_ms"] >= DISCOVER.at_ms
        if OBSERVE.at_ms <= row["at_ms"] < RETIRE.at_ms:
            assert row["value"] is not None and row["reason"] is None and row["refs"]
        else:
            assert row["reason"] == ("discovered" if row["at_ms"] < OBSERVE.at_ms else "retired")
            assert row["value"] is None and row["refs"] == []
    restored = Registry.restore(final.export(), digest(final.export()))
    verify(report, digest(report), segments, times, source="synthetic", registry=restored)
    with pytest.raises(ValueError):
        verify(report, digest(report), segments, times, source="synthetic", registry=trial)
