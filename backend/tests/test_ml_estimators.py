"""Analytic, reproducibility and chronology checks on synthetic fixtures."""

from dataclasses import FrozenInstanceError
from math import tanh
from random import Random, getstate

import pytest

from app.ml_lab import nets, trees

_LOW = (0.0, 0.0, 0.0, -1.0, 0.0, 0.0)
_HIGH = (0.0, 0.0, 0.0, 1.0, 0.0, 0.0)
_NETWORKS = ("Neural net", "LSTM")


@pytest.mark.parametrize(
    "name", ("Forest", "Newton boost", "Leaf boost", "Ordered boost", *_NETWORKS)
)
def test_learns_a_signal_and_returns_an_independent_frozen_model(name: str) -> None:
    fit = nets.fit if name in _NETWORKS else trees.fit
    x, y = (_LOW, _HIGH) * 24, (-1, 1) * 24
    state = getstate()
    model = fit(name, x, y)
    first = model(_LOW)
    assert -1 <= first < 0 < model(_HIGH) <= 1
    assert fit(name, (_LOW,), (0.5,))(_HIGH) == 0.5
    assert model == fit(name, x, y)
    assert first == model(_LOW)
    assert state == getstate()
    with pytest.raises(FrozenInstanceError):
        if isinstance(model, nets._Network):
            model.__setattr__("weights", ())
        else:
            model.__setattr__("trees", ())


def test_reject_bad_inputs_at_fit_and_prediction() -> None:
    for fit, name in ((trees.fit, "Forest"), (nets.fit, "LSTM")):
        model = fit(name, (_LOW,), (1,))
        for label in ((), (1, 0), (True,), (1.1,), (float("nan"),), (float("-inf"),)):
            with pytest.raises(ValueError):
                fit(name, (_LOW,), label)
        for x in (_HIGH[1:], (True,) * 6, (float("nan"),) * 6, (-2.01,) * 6):
            with pytest.raises(ValueError):
                fit(name, (x,), (1,))
            with pytest.raises(ValueError):
                model(x)
        with pytest.raises(ValueError):
            fit("unknown", (_LOW,), (1,))
        with pytest.raises(ValueError):
            fit(name, (), ())


def test_exact_regularised_gain_and_boosted_residual() -> None:
    x = (_LOW, _LOW, _HIGH, _HIGH)
    y = (-1, -1, 1, 1)
    split = trees._best(x, y, ((0, 1, 2, 3),), 1.0)
    assert split and (split.feature, split.cut) == (3, -1)
    assert split.gain == pytest.approx(4 / 3)
    # Each update removes 0.3 * 2 / (2 + 1) of the residual on each side.
    for name in ("Newton boost", "Leaf boost"):
        model = trees.fit(name, x, y)
        assert model(_HIGH) == pytest.approx(1 - 0.8**8)
        assert model(_LOW) == pytest.approx(-(1 - 0.8**8))


def test_histogram_leaf_budget_and_shared_symmetric_split() -> None:
    y = tuple((i - 96) / 96 for i in range(192))
    x = tuple((t,) * 6 for t in y)
    ids = tuple(range(len(y)))
    bins = trees._bins(x, ids)
    assert all(len(cuts) == 11 for cuts in bins)

    def leaves(node: trees._Tree) -> int:
        if not node.split:
            return 1
        feature, cut, left, right = node.split
        assert cut in bins[feature]
        return leaves(left) + leaves(right)

    assert leaves(trees._leafwise(x, y, ids, bins)) == 5
    grid = tuple((a, b, 0, 0, 0, 0) for a in (-1, 1) for b in (-1, 1)) * 8
    target = tuple(0.7 * row[0] + 0.3 * row[1] for row in grid)
    indices = tuple(range(len(grid)))
    root = trees._symmetric(grid, target, indices, trees._bins(grid, indices))
    assert root.split
    _, _, left, right = root.split
    assert left.split and right.split and left.split[:2] == right.split[:2] == (1, -1)


def test_ordered_residuals_exclude_future_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    original = trees._symmetric
    captured: list[trees.Vector] = []
    prefixes: list[int] = []

    def observe(
        x: trees.Rows, y: trees.Vector, ids: tuple[int, ...], bins: trees.Rows
    ) -> trees._Tree:
        if len(ids) == len(x):
            captured.append(y)
        else:
            assert len(ids) % 2 == 0 and ids == tuple(range(len(ids)))
            assert bins == trees._bins(x, ids)
            prefixes.append(len(ids))
        return original(x, y, ids, bins)

    monkeypatch.setattr(trees, "_symmetric", observe)
    x, y = (_LOW, _HIGH) * 16, (0, 1) * 16
    trees.fit("Ordered boost", x, y)
    before = captured.copy()
    captured.clear()
    trees.fit("Ordered boost", x[:16] + ((2.0,) * 6,) * 16, y[:16] + (-1,) * 16)
    assert len(before) == len(captured) == 8
    assert prefixes == [2, 4, 8, 16] * 16
    assert before[0][:4] == (0, 0, -0.5, 0.5)
    for first, changed in zip(before, captured, strict=True):
        assert first[:16] == changed[:16]
        assert first[16:] != changed[16:]


@pytest.mark.parametrize("recurrent", (False, True))
def test_backprop_matches_central_difference_for_each_weight(recurrent: bool) -> None:
    forward = nets._lstm if recurrent else nets._mlp
    x = (0.67, -0.46, 0.9, 0.34, 0.17, 0.6)
    weights = tuple(a + 0.13 for a in nets._initial(recurrent))
    grad = [0.0] * len(weights)
    forward(weights, x, grad)
    eps = 1e-6
    for i, weight in enumerate(weights):
        plus = weights[:i] + (weight + eps,) + weights[i + 1 :]
        minus = weights[:i] + (weight - eps,) + weights[i + 1 :]
        expected = (forward(plus, x) - forward(minus, x)) / (2 * eps)
        assert grad[i] == pytest.approx(expected, abs=2e-8)


def test_lstm_half_gates_and_recurrent_weight_updates() -> None:
    # All three sigmoid gates are 0.5. Each older return decays by half per step.
    weights = tuple(float(i in (3, 13)) for i in range(16))
    row = (0.3, 0.2, 0.5, -0.4, 0.0, 0.0)
    cell = sum(tanh(value) / 2 ** (4 - i) for i, value in enumerate(row[:4]))
    assert nets._lstm(weights, row) == pytest.approx(0.5 * tanh(cell))
    rng = Random(123)
    x = tuple(tuple(rng.uniform(-1, 1) for _ in range(6)) for _ in range(32))
    model = nets.fit("LSTM", x, tuple(r[0] for r in x))
    initial = nets._initial(True)
    assert isinstance(model, nets._Network)
    assert all(model.weights[j] != initial[j] for j in (5, 8, 11, 14))
