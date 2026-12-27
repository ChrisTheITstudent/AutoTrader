"""Frozen synthetic estimate of the chance that waiting one review costs more."""

from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Context, Decimal, localcontext
from typing import Any

_PLACES = Decimal("0.000000000001")
_BINS = 9
_MINIMUM = 2
_MAX_ROWS = 10_000
_MAX_TIME = 4_102_444_800_000


@dataclass(frozen=True, slots=True)
class Sample:
    """Only net and move are known to predict. Both sale outcomes mature later."""

    episode: int
    at: int
    mature: int
    net: Decimal
    move: Decimal
    sell: Decimal
    wait: Decimal


def _valid(value: Decimal) -> bool:
    return type(value) is Decimal and value.is_finite()


def _sign(value: Decimal) -> int:
    if not _valid(value):
        raise ValueError("invalid exit feature")
    return 0 if value < 0 else 1 if value == 0 else 2


def _bin(net: Decimal, move: Decimal) -> int:
    return 3 * _sign(net) + _sign(move)


def _check(rows: tuple[Sample, ...]) -> None:
    if type(rows) is not tuple or not 0 < len(rows) <= _MAX_ROWS:
        raise ValueError("expected a bounded sample of matched exits")
    previous_episode, previous_time = -1, 0
    for row in rows:
        if (
            type(row) is not Sample
            or type(row.episode) is not int or row.episode < max(0, previous_episode)
            or type(row.at) is not int or type(row.mature) is not int
            or not previous_time < row.at < row.mature <= _MAX_TIME
            or not _valid(row.sell) or not _valid(row.wait)
        ):
            raise ValueError("invalid or unordered matched exits")
        previous_episode, previous_time = row.episode, row.at


def _rate(worse: int, total: int) -> Decimal:
    # One extra outcome of each kind, also applied to the global reference.
    with localcontext(Context(prec=48, rounding=ROUND_HALF_EVEN)):
        return (Decimal(worse + 1) / (total + 2)).quantize(_PLACES)


@dataclass(frozen=True, slots=True)
class Model:
    cutoff: int
    last_episode: int
    cells: tuple[tuple[int, int], ...]  # (waiting was worse, matched examples)

    def __post_init__(self) -> None:
        if (
            type(self.cutoff) is not int or not 0 < self.cutoff <= _MAX_TIME
            or type(self.last_episode) is not int or self.last_episode < 0
            or type(self.cells) is not tuple or len(self.cells) != _BINS
            or any(
                type(c) is not tuple or len(c) != 2
                or type(c[0]) is not int or type(c[1]) is not int or not 0 <= c[0] <= c[1]
                for c in self.cells
            )
            or not 0 < self.train <= _MAX_ROWS
        ):
            raise ValueError("invalid frozen exit model")

    @property
    def train(self) -> int:
        return sum(n for _, n in self.cells)

    @property
    def prior(self) -> Decimal:
        return _rate(sum(w for w, _ in self.cells), self.train)

    def predict(self, net: Decimal, move: Decimal) -> Decimal:
        worse, n = self.cells[_bin(net, move)]
        return _rate(worse, n) if n >= _MINIMUM else self.prior


def fit(rows: tuple[Sample, ...], cutoff: int) -> Model:
    _check(rows)
    if type(cutoff) is not int or not 0 < cutoff <= _MAX_TIME:
        raise ValueError("invalid exit training cutoff")
    cells = [(0, 0)] * _BINS
    for row in rows:
        if row.mature >= cutoff:
            raise ValueError("exit label not mature before the cutoff")
        index = _bin(row.net, row.move)
        worse, n = cells[index]
        cells[index] = (worse + int(row.wait < row.sell), n + 1)
    return Model(cutoff, rows[-1].episode, tuple(cells))


def score(model: Model, rows: tuple[Sample, ...]) -> dict[str, Any]:
    """Paired Brier scores for subsequent synthetic episodes. No fitting or updates."""
    _check(rows)
    if (
        type(model) is not Model
        or rows[0].episode <= model.last_episode or rows[0].at < model.cutoff
    ):
        raise ValueError("test exits overlap training")
    with localcontext(Context(prec=48, rounding=ROUND_HALF_EVEN)):
        brier = baseline = Decimal(0)
        prior = model.prior
        worse = 0
        for row in rows:
            predicted = model.predict(row.net, row.move)
            target = int(row.wait < row.sell)
            brier += (predicted - target) ** 2
            baseline += (prior - target) ** 2
            worse += target
        n = len(rows)
        return dict(
            train=model.train, test=n, worse=worse, prior=format(prior, ".6f"),
            brier=format(brier / n, ".6f"), baseline=format(baseline / n, ".6f"),
            neutral="0.250000",  # Predicting 0.5 always yields squared error 0.25.
        )
