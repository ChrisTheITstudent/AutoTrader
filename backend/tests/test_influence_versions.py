"""Reference digests computed from the unmodified PR #85 tree before the v2 changes."""

import hashlib
import json

import pytest

from app.influences import DEFAULT, V1, Change, Registry, evaluate, verify
from app.influences.registry import encode
from scripts.influence_demo import START, example

V1_REGISTRY = "60ddf42d034aa4b096f8675ac71dae903fed8b00a3a8812a810bb513b1f4b837"
V1_REPORT = "b87780966a43c7aad3d8b12488b7c1715898fbc26cb484a4171d9c6fb3cd6b60"


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def test_original_example_and_new_report_agree_on_all_existing_measurements():
    args = example()
    baseline = Registry.restore(V1.export(), V1_REGISTRY)
    old = evaluate(*args, registry=baseline, source="synthetic")
    verify(old, V1_REPORT, *args, registry=baseline, source="synthetic")
    previous = json.loads(old)
    assert previous["format"] == "autotrader.influences.report.v1"
    assert len(previous["rows"]) == 144
    assert sum(r["value"] is not None for r in previous["rows"]) == 86
    current = json.loads(evaluate(*args, source="synthetic"))
    keys = {spec.key for spec in baseline.catalogue}
    assert current["format"] == "autotrader.influences.report.v2"
    for field in ("rows", "hourly_coverage"):
        assert [r for r in current[field] if r["key"] in keys] == previous[field]
    for entry in current["coverage"]:
        del entry["evidence"]
    assert [r for r in current["coverage"] if r["key"] in keys] == previous["coverage"]
    # The caller chooses a pinned registry. The report cannot choose its own verifier.
    with pytest.raises(ValueError, match="replay mismatch"):
        verify(old, V1_REPORT, *args, source="synthetic")


def test_restored_custom_trial_keeps_v1_when_appending_a_retirement():
    prior = Registry((
        Change("flow_3", 1, START, "discovered", "reviewed_formula"),
        Change("flow_3", 1, START + 1, "observing", "synthetic_trial"),
    ), format_version=1)
    reg = Registry.restore(prior.export(), digest(prior.export()))
    final = reg.append(Change("flow_3", 1, START + 15_001, "retired", "quality_issue"))
    assert digest(final.export()) == (
        "b304afe86973985aa2daf24118a532931d110d00b84fea3919a5333d55af30ff"
    )
    assert digest(evaluate(*example(), registry=final, source="synthetic")) == (
        "d12a19864d7c52f29cccebc612ee4ca4d847a614b0b6bb4fff7fd63878b99ee3"
    )
    with pytest.raises(ValueError, match="unavailable"):
        reg.append(Change("vwap_3", 1, START + 2, "discovered", "reviewed_formula"))


@pytest.mark.parametrize("version", [True, 1.0, "2", None, 0, 3])
def test_format_version_is_a_supported_integer(version):
    with pytest.raises(ValueError):
        Registry(format_version=version)


@pytest.mark.parametrize("registry,other", [(DEFAULT, V1), (V1, DEFAULT)])
def test_mixed_catalogue_and_format_refused_even_with_new_digest(registry, other):
    data = json.loads(registry.export())
    data["format"] = json.loads(other.export())["format"]
    edited = encode(data)
    with pytest.raises(ValueError, match="invalid influence registry"):
        Registry.restore(edited, digest(edited))


def test_row_budget_preserves_largest_v1_schedule_and_bounds_v2():
    segments, _ = example()
    # 25,000 potential rows, two symbols, nine or fourteen formulas per symbol.
    times = tuple(range(START, START + 1389))
    assert digest(evaluate(segments, times[:-1], registry=V1, source="synthetic")) == (
        "ed9d330da870255477b3a65c51915b376722f1713ff5d51e3fb6e18bb2360a4a"
    )
    for registry, size in ((V1, 1389), (DEFAULT, 893)):
        with pytest.raises(ValueError):
            evaluate(segments, times[:size], registry=registry, source="synthetic")
    assert len(json.loads(evaluate(segments, times[:892], source="synthetic"))["rows"]) == 24976
