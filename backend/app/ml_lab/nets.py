"""Two small synthetic regressors. All state is local to one explicit fit."""

from dataclasses import dataclass
from math import fsum, sqrt, tanh
from random import Random

from .trees import Predictor, Rows, Vector, bounded, check_fit, check_row

_WIDTH = 5
_STEPS = 16


def _initial(recurrent: bool) -> Vector:
    rng = Random(1212)
    if recurrent:
        # Linear readout (bias, imbalance, level, last hidden state), then four
        # gate rows (input, recurrent weight, bias). Only forget starts biased.
        parameters = [0.0] * 4
        for gate in range(4):
            parameters.extend((rng.uniform(-1, 1), rng.uniform(-1, 1), float(gate == 1)))
    else:
        # Output bias, then one row per hidden unit: six inputs, bias, readout.
        parameters = [0.0]
        for _ in range(_WIDTH):
            parameters.extend(rng.uniform(-0.6, 0.6) for _ in range(6))
            parameters.extend((0.0, 0.0))
    return tuple(parameters)


def _mlp(w: Vector, x: Vector, grad: list[float] | None = None) -> float:
    result = w[0]
    if grad is not None:
        grad[0] = 1.0
    for k in range(1, len(w), 8):
        a = w[k + 6]
        for j in range(6):
            a += x[j] * w[k + j]
        hidden = tanh(a)
        result += hidden * w[k + 7]
        if grad is not None:
            delta = (1 - hidden * hidden) * w[k + 7]
            for j in range(6):
                grad[k + j] = x[j] * delta
            grad[k + 6] = delta
            grad[k + 7] = hidden
    return result


def _sigmoid(a: float) -> float:
    return 0.5 * (1 + tanh(a / 2))


def _lstm(w: Vector, x: Vector, grad: list[float] | None = None) -> float:
    # One independent four-return sequence per row. Reset both states each time.
    h = c = 0.0
    states = []
    for value in x[:4]:
        i = _sigmoid(value * w[4] + h * w[5] + w[6])
        f = _sigmoid(value * w[7] + h * w[8] + w[9])
        o = _sigmoid(value * w[10] + h * w[11] + w[12])
        g = tanh(value * w[13] + h * w[14] + w[15])
        old_c = c
        c = f * c + i * g
        z = tanh(c)
        if grad is not None:
            states.append((value, h, old_c, i, f, o, g, z))
        h = o * z
    if grad is not None:
        # Backpropagate through every gate at each step, including both recurrent paths.
        grad[:4] = [1.0, x[4], x[5], h]
        dh, dc = w[3], 0.0
        for value, old_h, old_c, i, f, o, g, z in reversed(states):
            dc += dh * o * (1 - z * z)
            deltas = (dc * g * i * (1 - i), dc * old_c * f * (1 - f),
                      dh * z * o * (1 - o), dc * i * (1 - g * g))
            dh = 0.0
            dc *= f
            for k, delta in zip((4, 7, 10, 13), deltas, strict=True):
                grad[k] += delta * value
                grad[k + 1] += delta * old_h
                grad[k + 2] += delta
                dh += delta * w[k + 1]
    return w[0] + x[4] * w[1] + x[5] * w[2] + h * w[3]


@dataclass(frozen=True, slots=True)
class _Network:
    recurrent: bool
    weights: Vector
    mean: float
    scale: float

    def __call__(self, row: Vector) -> float:
        check_row(row)
        predict = _lstm if self.recurrent else _mlp
        return bounded(self.mean + self.scale * predict(self.weights, row))


def fit(name: str, x: Rows, y: Vector) -> Predictor:
    """Full-batch Adam on half squared error. No validation rows or early stopping."""
    check_fit(x, y)
    if name not in ("Neural net", "LSTM"):
        raise ValueError("unknown network study")
    recurrent = name == "LSTM"
    predict = _lstm if recurrent else _mlp
    weights = _initial(recurrent)
    mean = fsum(y) / len(y)
    scale = max(abs(t - mean) for t in y)
    if min(y) == max(y):
        return _Network(recurrent, weights, y[0], 0.0)
    targets = tuple((t - mean) / scale for t in y)
    first = [0.0] * len(weights)
    second = [0.0] * len(weights)
    for step in range(1, _STEPS + 1):
        gradient = [0.0] * len(weights)
        for row, target in zip(x, targets, strict=True):
            partial = [0.0] * len(weights)
            error = predict(weights, row, partial) - target
            for j, derivative in enumerate(partial):
                gradient[j] += error * derivative
        updated = []
        for j, total in enumerate(gradient):
            d = total / len(y)
            first[j] = 0.9 * first[j] + 0.1 * d
            second[j] = 0.999 * second[j] + 0.001 * d * d
            m = first[j] / (1 - 0.9 ** step)
            v = second[j] / (1 - 0.999 ** step)
            updated.append(weights[j] - 0.04 * m / (sqrt(v) + 1e-8))
        weights = tuple(updated)
    return _Network(recurrent, weights, mean, scale)
