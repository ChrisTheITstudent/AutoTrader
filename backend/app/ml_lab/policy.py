"""Fixed size or cash. All sizes and requests remain subject to independent M4 replay."""

from dataclasses import dataclass
from decimal import Decimal

from .design import TRAIN, Example, Vector
from .forecasts import Estimate, Fit, explain, outcome, validate

D = Decimal
State = tuple[int, int]
Table = tuple[tuple[State, Decimal, Decimal], ...]


def _sign(n: float | Decimal) -> int:
    return int(n > 0) - int(n < 0)


def _state(x: Vector) -> State:
    return _sign(x[3]), _sign(x[4])


def _review(mark: Decimal, previous: Decimal) -> State:
    return _sign(mark), _sign(mark - previous)


def _values(table: Table, state: State) -> tuple[Decimal, Decimal]:
    # Unseen states default to cash before entry or an immediate sell request.
    return next(((a, b) for s, a, b in table if s == state), (D(0), D(0)))


@dataclass(frozen=True, slots=True)
class Policy:
    entry: Table
    exits: tuple[Table, ...]


def _table(
    observations: list[tuple[State, Decimal, Decimal]],
) -> Table:
    result = []
    for state in sorted({s for s, _, _ in observations}):
        values = [(a, b) for s, a, b in observations if s == state]
        left = sum((v[0] for v in values), D(0)) / len(values)
        right = sum((v[1] for v in values), D(0)) / len(values)
        result.append((state, left, right))
    return tuple(result)


def fit_policy(train: tuple[Example, ...]) -> Policy:
    """Finite-horizon fitted Q iteration on full synthetic action coverage.

    Intermediate reward is zero. Sale reward is terminal net, discount is one.
    Work backwards, substituting the largest mean action value at the next state.
    """
    validate(train, 0, TRAIN)
    later = [outcome(r, 2) for r in train]
    tables: list[Table] = []
    for h in (1, 0):
        states = [_review(r.marks[h], r.marks[0] if h else D(0)) for r in train]
        table = _table([
            (states[i], outcome(r, h), later[i]) for i, r in enumerate(train)
        ])
        tables.insert(0, table)
        later = [max(_values(table, state)) for state in states]
    entry = _table([(_state(r.x), D(0), later[i]) for i, r in enumerate(train)])
    return Policy(entry, tuple(tables))


@dataclass(frozen=True, slots=True)
class Decision:
    asset: int | None
    h: int | None
    enter: bool
    reason: str
    estimate: Estimate | None = None
    driver: str | None = None
    impact: Decimal | None = None


def choose(fit: Fit, features: tuple[Vector, ...]) -> Decision:
    if len(features) != 2:
        raise ValueError("missing instrument")
    # Fixed ties favour the earlier horizon, then BTC.
    candidates = [(i, h, fit.predict(x, h))
                  for h in range(3) for i, x in enumerate(features)]
    i, h, estimate = max(candidates, key=lambda row: row[2].net)
    driver, impact = explain(fit, features[i], h)
    enter = estimate.net > 0
    reason = "Highest positive net estimate" if enter else "No positive net estimate"
    if enter and fit.name == "Hybrid" and features[i][3] <= 0:
        enter, reason = False, "Latest move did not confirm the forecast"
    return Decision(i, h, enter, reason, estimate, driver, impact)


def entry(policy: Policy, features: tuple[Vector, ...]) -> int | None:
    if len(features) != 2:
        raise ValueError("missing instrument")
    values = [_values(policy.entry, _state(x))[1] for x in features]
    return values.index(max(values)) if max(values) > 0 else None


def sell(policy: Policy, seen: tuple[Decimal, ...]) -> bool:
    if not 1 <= len(seen) <= 3 or not all(v.is_finite() for v in seen):
        raise ValueError("invalid review history")
    if len(seen) == 3:
        return True
    state = _review(seen[-1], seen[0] if len(seen) > 1 else D(0))
    sell_now, wait = _values(policy.exits[len(seen) - 1], state)
    return sell_now >= wait
