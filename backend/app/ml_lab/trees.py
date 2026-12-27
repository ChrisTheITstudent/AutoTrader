"""Local implementations of four regression tree families."""

from bisect import bisect_left
from dataclasses import dataclass
from math import isfinite
from random import Random
from typing import Callable

Vector = tuple[float, ...]
Rows = tuple[Vector, ...]
Predictor = Callable[[Vector], float]
_Ids = tuple[int, ...]
_All = tuple(range(6))
_ROUNDS = 8
_RATE = 0.3


def _number(v: float, bound: int) -> bool:
    return type(v) in (int, float) and -bound <= v <= bound and isfinite(v)


def check_row(x: Vector) -> None:
    if type(x) is not tuple or len(x) != 6 or not all(_number(v, 2) for v in x):
        raise ValueError("invalid synthetic feature vector")


def check_fit(x: Rows, y: Vector) -> None:
    if (
        type(x) is not tuple or type(y) is not tuple or not 1 <= len(x) == len(y) <= 2048
        or not all(_number(v, 1) for v in y)
    ):
        raise ValueError("invalid synthetic training sample")
    for row in x:
        check_row(row)


def bounded(value: float) -> float:
    if not isfinite(value):
        raise ValueError("nonfinite estimate")
    return min(1.0, max(-1.0, value))


@dataclass(frozen=True, slots=True)
class _Tree:
    value: float
    split: tuple[int, float, "_Tree", "_Tree"] | None = None

    def predict(self, row: Vector) -> float:
        node = self
        while node.split is not None:
            feature, cut, left, right = node.split
            node = left if row[feature] <= cut else right
        return node.value


@dataclass(frozen=True, slots=True)
class _Ensemble:
    base: float
    rate: float
    trees: tuple[_Tree, ...]

    def __call__(self, row: Vector) -> float:
        check_row(row)
        return bounded(self.base + self.rate * sum(t.predict(row) for t in self.trees))


@dataclass(frozen=True, slots=True)
class _Split:
    gain: float
    feature: int
    cut: float

    def divide(self, x: Rows, ids: _Ids) -> tuple[_Ids, _Ids]:
        left: list[int] = []
        right: list[int] = []
        for i in ids:
            (left if x[i][self.feature] <= self.cut else right).append(i)
        return tuple(left), tuple(right)


def _bins(x: Rows, ids: _Ids) -> Rows:
    """At most 12 equal-frequency buckets per feature. Ties stay together."""
    n = len(ids)
    result = []
    for j in _All:
        values = sorted(x[i][j] for i in ids)
        cuts = {values[(n * k - 1) // 12] for k in range(1, 12)}
        result.append(tuple(sorted(cuts - {values[-1]})))
    return tuple(result)


def _best(
    x: Rows, residual: Vector, groups: tuple[_Ids, ...], penalty: float,
    features: _Ids = _All, bins: Rows | None = None,
) -> _Split | None:
    """Maximise summed squared-error gain. A symmetric level shares one split."""
    if min(map(len, groups)) < 4:
        return None
    best = None
    for j in features:
        cuts = bins[j] if bins else tuple(sorted({x[i][j] for g in groups for i in g})[:-1])
        if not cuts:
            continue
        gains = [0.0] * len(cuts)
        for group in groups:
            counts = [0] * (len(cuts) + 1)
            sums = [0.0] * len(counts)
            for i in group:
                k = bisect_left(cuts, x[i][j])
                counts[k] += 1
                sums[k] += residual[i]
            # For half squared error, minus gradient = y - prediction, Hessian = 1.
            total, n = sum(sums), len(group)
            parent = total * total / (n + penalty)
            left = 0.0
            size = 0
            for k in range(len(cuts)):
                left += sums[k]
                size += counts[k]
                if size < 2 or n - size < 2:
                    gains[k] = float("-inf")
                    continue
                right = total - left
                gains[k] += 0.5 * (
                    left * left / (size + penalty)
                    + right * right / (n - size + penalty) - parent
                )
        k = max(range(len(cuts)), key=gains.__getitem__)
        if gains[k] > (best.gain if best else 1e-14):
            best = _Split(gains[k], j, cuts[k])
    return best


def _leaf(y: Vector, ids: _Ids, penalty: float) -> _Tree:
    return _Tree(sum(y[i] for i in ids) / (len(ids) + penalty))


def _branch(s: _Split, left: _Tree, right: _Tree) -> _Tree:
    return _Tree(0.0, (s.feature, s.cut, left, right))


def _grow(x: Rows, y: Vector, ids: _Ids, depth: int, rng: Random | None) -> _Tree:
    penalty = 0.0 if rng else 1.0
    features = tuple(rng.sample(_All, 3)) if rng else _All
    split = _best(x, y, (ids,), penalty, features) if depth else None
    if not split:
        return _leaf(y, ids, penalty)
    left, right = split.divide(x, ids)
    return _branch(
        split, _grow(x, y, left, depth - 1, rng), _grow(x, y, right, depth - 1, rng)
    )


def _leafwise(x: Rows, y: Vector, ids: _Ids, bins: Rows) -> _Tree:
    """Grow only the highest gain leaf, at most four splits per tree."""
    nodes = {1: ids}
    splits: dict[int, _Split] = {}
    frontier: dict[int, _Split] = {}

    def offer(key: int) -> None:
        candidate = _best(x, y, (nodes[key],), 1.0, bins=bins)
        if candidate:
            frontier[key] = candidate

    offer(1)
    while frontier and len(splits) < 4:
        key = max(frontier, key=lambda k: frontier[k].gain)
        split = splits[key] = frontier.pop(key)
        nodes[2 * key], nodes[2 * key + 1] = split.divide(x, nodes.pop(key))
        offer(2 * key)
        offer(2 * key + 1)

    def freeze(key: int) -> _Tree:
        if key in nodes:
            return _leaf(y, nodes[key], 1.0)
        return _branch(splits[key], freeze(2 * key), freeze(2 * key + 1))

    return freeze(1)


def _symmetric(x: Rows, y: Vector, ids: _Ids, bins: Rows) -> _Tree:
    root = _best(x, y, (ids,), 1.0, bins=bins)
    if not root:
        return _leaf(y, ids, 1.0)
    left, right = root.divide(x, ids)
    shared = _best(x, y, (left, right), 1.0, bins=bins)

    def child(group: _Ids) -> _Tree:
        if not shared:
            return _leaf(y, group, 1.0)
        a, b = shared.divide(x, group)
        return _branch(shared, _leaf(y, a, 1.0), _leaf(y, b, 1.0))

    return _branch(root, child(left), child(right))


def _ordered(x: Rows, y: Vector, ids: _Ids) -> _Ensemble:
    # The first simultaneous pair seeds the means. Each following block [k, 2k)
    # gets residuals from a separate model trained strictly on rows [0, k).
    # Even the cut points and initial means exclude the block being predicted.
    starts = [1 << j for j in range(1, (len(ids) - 1).bit_length())]
    prefixes = [(ids[:k], ids[k:2*k], _bins(x, ids[:k])) for k in starts]
    predicted = [0.0] * len(ids)
    for train, test, _ in prefixes:
        mean = sum(y[:len(train)]) / len(train)
        for i in test:
            predicted[i] = mean
    trees = []
    bins = _bins(x, ids)
    for _round in range(_ROUNDS):
        # Neither member of the first pair has a prior day to estimate its gradient.
        residual = tuple(y[i] - predicted[i] if i >= 2 else 0.0 for i in ids)
        trees.append(_symmetric(x, residual, ids, bins))
        for train, test, cuts in prefixes:
            previous = _symmetric(x, residual, train, cuts)
            for i in test:
                predicted[i] += _RATE * previous.predict(x[i])
    return _Ensemble(sum(y) / len(ids), _RATE, tuple(trees))


def fit(name: str, x: Rows, y: Vector) -> Predictor:
    """Build an immutable scalar regressor. Caller supplies time-ordered training data."""
    check_fit(x, y)
    ids = tuple(range(len(x)))
    if name == "Forest":
        rng = Random(1212)
        forest = tuple(
            _grow(x, y, tuple(rng.randrange(len(x)) for _ in ids), 4, rng) for _ in range(12)
        )
        return _Ensemble(0.0, 1 / len(forest), forest)
    if name == "Ordered boost":
        return _ordered(x, y, ids)
    if name not in ("Newton boost", "Leaf boost"):
        raise ValueError("unknown tree study")
    base = sum(y) / len(y)
    trees = []
    predictions = [base] * len(y)
    bins = _bins(x, ids) if name == "Leaf boost" else None
    for _ in range(_ROUNDS):
        residual = tuple(y[i] - predictions[i] for i in ids)
        tree = _leafwise(x, residual, ids, bins) if bins else _grow(x, residual, ids, 2, None)
        trees.append(tree)
        for i in ids:
            predictions[i] += _RATE * tree.predict(x[i])
    return _Ensemble(base, _RATE, tuple(trees))
