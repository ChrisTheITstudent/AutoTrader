"""Synthetic roster changes cannot select a new primary or erase old versions."""

from dataclasses import FrozenInstanceError, replace
from decimal import Decimal
from typing import Any

import pytest

from app.competition.registry import Change, Registry, Spec, rollback_exercise, roster

V1 = next(s for s in roster() if s.key == "consensus")
V2 = replace(V1, version=2, threshold=Decimal("0.04"))


def test_fixed_roles_and_trusted_roster() -> None:
    specs = roster()
    assert len(specs) == len({s.uid for s in specs}) == 9
    assert [s.uid for s in specs if s.role == "Primary"] == ["logistic@1"]
    assert [s.uid for s in specs if s.role == "Selector"] == ["adaptive@1"]
    assert [s.key for s in specs if s.role == "Benchmark"] == ["cash", "btc", "eth"]
    assert V1.threshold == Decimal("0.02")
    for spec in specs:
        if spec.role != "Challenger":
            with pytest.raises(ValueError):
                Registry().retire(spec.uid)
            with pytest.raises(ValueError):
                Registry().register(replace(spec, version=2))
            with pytest.raises(ValueError):
                Registry().register(replace(V2, key=spec.key, name=spec.name))
    target: Any = V1
    with pytest.raises(FrozenInstanceError):
        target.threshold = Decimal(0)


def test_distinct_parameters_retirement_and_reinstatement_need_fresh_versions() -> None:
    other = replace(V1, key="high_bar", name="High bar", threshold=Decimal("0.20"))
    registered = Registry().register(other)
    assert registered.active == (*roster(), other)
    retired = registered.retire("high_bar@1")
    assert retired.active == roster()
    assert retired.versions == registered.versions
    with pytest.raises(ValueError):
        retired.retire(other.uid)
    with pytest.raises(ValueError):
        retired.register(other)
    new = replace(other, version=2, threshold=Decimal(0))
    current = retired.register(new)
    assert current.active == (*roster(), new)
    assert current.versions == (*roster(), other, new)
    assert Registry(current.history) == current


def test_rollback_restores_only_the_definition_and_retains_both_versions() -> None:
    second = Registry().register(V2)
    assert V1 not in second.active and V2 in second.active
    restored = rollback_exercise()
    assert restored == second.rollback("consensus@1")
    assert restored.active == roster() and restored.versions == (*roster(), V2)
    assert restored.history == (Change("register", V2), Change("rollback", V1))
    assert Registry().history == ()
    with pytest.raises(ValueError):
        restored.register(V2)
    with pytest.raises(ValueError):
        restored.rollback(V2.uid)
    third = replace(V2, version=3, threshold=Decimal("0.06"))
    assert restored.register(third).rollback(V2.uid).active == second.active


def test_invalid_transitions_and_identity_changes_are_refused() -> None:
    for invalid in (
        V1, replace(V2, version=3), replace(V2, name="Other"),
        replace(V2, rule="forest", threshold=Decimal(0)),
        replace(V1, key="other", name="cash"), replace(V2, key="new_key"),
    ):
        with pytest.raises(ValueError):
            Registry().register(invalid)
    active = Registry().register(V2)
    with pytest.raises(ValueError):
        active.retire(V1.uid)
    with pytest.raises(ValueError):
        active.rollback(V2.uid)
    with pytest.raises(ValueError):
        active.rollback("unknown@1")
    for change in (
        Change("promote", V2), Change("train", V1),
        Change("rollback", replace(V1, threshold=Decimal("0.08"))),
        Change("retire", replace(V2, name="Other")),
    ):
        with pytest.raises(ValueError):
            Registry((*active.history, change))


def test_untrusted_definitions_fail_closed() -> None:
    invalid: tuple[dict[str, Any], ...] = (
        {"name": "<script>"}, {"key": "consensus@2"}, {"key": "bad__key"},
        {"version": True}, {"version": 0}, {"version": 1.1},
        {"role": "Live"}, {"role": "Primary"}, {"rule": "arbitrary.module"},
        {"rule": lambda: None}, {"rule": "forest"}, {"threshold": 0.04},
        *({"threshold": Decimal(v)}
          for v in ("NaN", "sNaN", "Infinity", "-Infinity", "-0.01", "0.20001")),
    )
    for fields in invalid:
        with pytest.raises(ValueError):
            replace(V1, **fields)
    raw: Any = {"rule": "cash"}
    with pytest.raises(ValueError):
        Registry().register(raw)
    with pytest.raises(ValueError):
        Registry((raw,))
    with pytest.raises(ValueError):
        Registry(raw)
    with pytest.raises(ValueError):
        Spec("new", 1, "New", "Challenger", "logistic")
