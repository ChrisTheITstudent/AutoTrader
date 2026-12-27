"""Offline experiment definitions. No model loading, training or promotion."""

import re
from dataclasses import dataclass, field, replace
from decimal import Decimal
from types import MappingProxyType

_RULES = MappingProxyType({
    "Primary": ("logistic",),
    "Benchmark": ("cash", "btc", "eth"),
    "Challenger": ("ensemble", "forest", "consensus", "reversal"),
    "Selector": ("adaptive",),
})
_KEY = re.compile(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)*")
_NAME = re.compile(r"[A-Za-z][A-Za-z0-9]*(?: [A-Za-z0-9]+)*")


@dataclass(frozen=True, slots=True)
class Spec:
    key: str
    version: int
    name: str
    role: str
    rule: str
    threshold: Decimal = Decimal(0)

    def __post_init__(self) -> None:
        if (
            any(type(s) is not str for s in (self.key, self.name, self.rule, self.role))
            or len(self.key) > 32 or not _KEY.fullmatch(self.key)
            or len(self.name) > 40 or not _NAME.fullmatch(self.name)
            or type(self.version) is not int or not 1 <= self.version <= 999_999
            or self.rule not in _RULES.get(self.role, ())
        ):
            raise ValueError("invalid model definition")
        if (
            type(self.threshold) is not Decimal or not self.threshold.is_finite()
            or not 0 <= self.threshold <= Decimal("0.20")
            or (self.rule != "consensus" and self.threshold != 0)
        ):
            raise ValueError("invalid challenger threshold")

    @property
    def uid(self) -> str:
        return f"{self.key}@{self.version}"


_INITIAL = (
    Spec("logistic", 1, "Logistic", "Primary", "logistic"),
    Spec("cash", 1, "Cash", "Benchmark", "cash"),
    Spec("btc", 1, "Hold BTC", "Benchmark", "btc"),
    Spec("eth", 1, "Hold ETH", "Benchmark", "eth"),
    Spec("ensemble", 1, "Ensemble", "Challenger", "ensemble"),
    Spec("forest", 1, "Forest", "Challenger", "forest"),
    Spec("consensus", 1, "Consensus", "Challenger", "consensus", Decimal("0.02")),
    Spec("reversal", 1, "Reversal", "Challenger", "reversal"),
    Spec("adaptive", 1, "Adaptive", "Selector", "adaptive"),
)


@dataclass(frozen=True, slots=True)
class Change:
    action: str
    spec: Spec


@dataclass(frozen=True, slots=True)
class Registry:
    """Replay reviewed changes from the fixed roster. No account state transfers."""

    history: tuple[Change, ...] = ()
    versions: tuple[Spec, ...] = field(init=False)
    active: tuple[Spec, ...] = field(init=False)

    def __post_init__(self) -> None:
        if type(self.history) is not tuple:
            raise ValueError("invalid registry history")
        latest = {s.key: s for s in _INITIAL}
        known = {s.uid: s for s in _INITIAL}
        current = latest.copy()
        for change in self.history:
            if (
                type(change) is not Change or type(change.action) is not str
                or type(change.spec) is not Spec or change.spec.role != "Challenger"
            ):
                raise ValueError("only challenger definitions may change")
            spec = change.spec
            key = spec.key
            prior = latest.get(key)
            if change.action == "register":
                if prior is None:
                    if spec.version != 1 or any(
                        s.name.casefold() == spec.name.casefold() for s in latest.values()
                    ):
                        raise ValueError("new challenger needs a distinct name and version 1")
                elif (
                    spec.version != prior.version + 1 or spec.role != prior.role
                    or spec.rule != prior.rule or spec.name != prior.name
                ):
                    raise ValueError("duplicate version or changed model identity")
                latest[key] = spec
                known[spec.uid] = spec
                current[key] = spec
            elif change.action == "retire" and current.get(key) == spec:
                del current[key]
            elif (
                change.action == "rollback" and known.get(spec.uid) == spec
                and key in current and current[key].version > spec.version
            ):
                current[key] = spec
            else:
                raise ValueError("invalid challenger transition")
        object.__setattr__(self, "versions", tuple(known.values()))
        object.__setattr__(self, "active", tuple(current[k] for k in latest if k in current))

    def _lookup(self, uid: str) -> Spec:
        if type(uid) is str:
            for spec in self.versions:
                if spec.uid == uid:
                    return spec
        raise ValueError("unknown model version")

    def register(self, spec: Spec) -> "Registry":
        """Register a new family or supersede its current definition for future trials."""
        return Registry((*self.history, Change("register", spec)))

    def retire(self, uid: str) -> "Registry":
        return Registry((*self.history, Change("retire", self._lookup(uid))))

    def rollback(self, uid: str) -> "Registry":
        """Select a recorded earlier definition of an active challenger."""
        return Registry((*self.history, Change("rollback", self._lookup(uid))))


def roster() -> tuple[Spec, ...]:
    return Registry().active


def rollback_exercise() -> Registry:
    """Independent synthetic drill. The comparison never changes its roster."""
    original = next(s for s in roster() if s.key == "consensus")
    alternate = replace(original, version=2, threshold=Decimal("0.04"))
    return Registry().register(alternate).rollback(original.uid)
