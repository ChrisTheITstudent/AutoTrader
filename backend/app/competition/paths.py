"""New, paired, invented paths strictly after the M12.2 episodes."""

from hashlib import sha256

from app.backtest.design import DAY
from app.backtest.tape import Tick
from app.ml_lab.design import ASSETS, FIRST, SPLIT, TEST

START = SPLIT + TEST
WINDOW = 6
BLOCKS = ("Continuation", "Reversal", "Sideways", "Turbulence", "Recovery", "Fade")
COUNT = WINDOW * len(BLOCKS)


def _asks(i: int, symbol: str, pressure: int) -> list[str]:
    # The first five observations do not encode a condition or a future fill.
    seed = sha256(f"competition-123:{symbol}:{i}".encode("ascii")).digest()
    level = 10000 + seed[0] % 61 - 30
    early = [level]
    changes = [s % 137 - 68 for s in seed[1:5]]
    for step in reversed(changes):
        early.insert(0, early[0] - step)
    trend = changes[-1] + sum(changes[:3]) // 4 + 30 * pressure
    noise = [s % 75 - 37 for s in seed[5:8]]
    scenarios = (
        (60 + trend, 80 + trend, 95 + 2 * trend),
        (5 - trend, -10 - trend, -25 - 2 * trend),
        (0, 0, 0),
        (2 * trend, -2 * trend, trend // 2),
        (35 + trend, 65 + trend, 85 + 2 * trend),
        (70 + trend, 40, -trend),
    )
    moves = scenarios[i // WINDOW]
    ticks = early + [level, level + 1, level + 2]
    for h, (move, n) in enumerate(zip(moves, noise, strict=True)):
        v = level + move + n
        # Both assets can miss the limit. Some misses depend on latency.
        miss = 7 if i % WINDOW == 4 else 0
        late = 5 if (i + h) % 7 == 0 else 0
        ticks.extend((v, v, v - 1 - miss, v - 2 - miss - late))
    return [f"{v // 100}.{v % 100:02}" for v in ticks]


def tape(i: int) -> tuple[Tick, ...]:
    if type(i) is not int or not 0 <= i < COUNT:
        raise ValueError("unknown competition episode")
    pressure = sha256(f"size:{i}".encode()).digest()[0] % 3 - 1
    qty = ("4", "1", "0.25")[pressure + 1]
    start = FIRST + (START + i) * DAY
    btc, eth = (_asks(i, asset, pressure) for asset in ASSETS)
    return tuple(
        Tick(start + t * 500, b, e, ask_qty=qty)
        for t, (b, e) in enumerate(zip(btc, eth, strict=True))
    )
