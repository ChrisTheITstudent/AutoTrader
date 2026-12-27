"""Eight invented blocks after M8. Only later moves respond to regime changes."""

from app.backtest.design import DAY
from app.backtest.tape import Tick
from app.learning.data import BLOCKS, FIRST, SLOTS, _path

# Shuffle magnitudes across dates. Neither 72..86 nor 118..132 occurs in M8.
_OFFSETS = (6, 14, 0, 10, 4, 12, 2, 8)
_BOOKS = ((-2, "4"), (-1, "2"), (1, "0.5"), (2, "0.25"))
_NOISE = (-29, 13, 6, -11, 24, -5, 31, -18, 9, -26, 17, -8)


def tape(index: int) -> tuple[Tick, ...]:
    """Use 0-2 for initial fitting, 3-5 for validation and 6-7 for final checks."""
    if type(index) is not int or not 0 <= index < len(_OFFSETS):
        raise ValueError("unknown optimisation block")
    start = FIRST + (BLOCKS + index) * DAY
    direction = -1 if index in (4, 6) else 1
    ticks = []
    for slot in range(SLOTS):
        k = (7 * slot + 5 * index) % SLOTS
        pressure, size = _BOOKS[k % 4]
        # Cross each book with both magnitudes and both signs. The two
        # symbols share the same book size and have opposite earlier moves.
        magnitude = (72, 118)[(k + k // 4) % 2] + _OFFSETS[index]
        step = magnitude if k % 3 else -magnitude
        btc = _path(step, pressure, _NOISE[(slot + index) % SLOTS], direction)
        eth = _path(-step, pressure, _NOISE[(5 * slot + index + 3) % SLOTS], direction)
        at = start + 5000 * slot
        for i, (a, b) in enumerate(zip(btc, eth, strict=True)):
            ticks.append(Tick(at + 500 * i, a, b, ask_qty=size))
    return tuple(ticks)
