"""Predeclared short synthetic price paths, separate from the M7 through M9 studies."""

from decimal import Context, Decimal, localcontext

from app.backtest.design import BTC, DAY, ETH, START, Probe, Window
from app.backtest.tape import Tick
from app.strategies.fixtures import HOLD_MS

BUY = 1_500
REVIEWS = tuple(BUY + i * HOLD_MS for i in range(1, 8))
END = REVIEWS[-1] + 1_000
FIRST = START + 300 * DAY

# Seven moves in cents relative to a 100 USDT ask, fixed before evaluation.
# Alternating BTC and ETH. Only one confirmed 0.060-unit lot per fresh AUD 50 trial.
PRACTICE = (
    ("A", (25, 60, 100, 140, 180, 220, 260)),
    ("B", (70, 145, 120, 95, 70, 40, 10)),
    ("C", (-10, -50, -90, -130, -170, -210, -250)),
    ("D", (-50, -80, -20, 20, 70, 95, 135)),
    ("E", (120, 100, 65, 30, 0, -30, -60)),
    ("F", (5, 30, -20, 25, -20, 10, 0)),
    ("G", (150, 175, 220, 250, 210, 170, 145)),
    ("H", (40, 40, 40, 40, 40, 40, 40)),
)
HOLDOUT = (
    ("Rise and fade", (50, 130, 230, 310, 185, 90, -10)),
    ("Steady climb", (35, 75, 110, 165, 225, 270, 330)),
    ("Early spike", (220, 125, 70, 10, -55, -95, -135)),
    ("Fast decline", (-15, -55, -90, -135, -185, -210, -235)),
    ("False reversal", (110, 185, 100, 200, 240, 290, 320)),
    ("Late recovery", (-65, -105, -115, -30, 85, 140, 180)),
    ("Flat after costs", (20, 20, 20, 20, 20, 20, 20)),
    ("Missed limit", (105, 210, 285, 160, 60, 15, -55)),
)
CUTOFF = FIRST + len(PRACTICE) * DAY


def window(index: int) -> Window:
    if type(index) is not int or not 0 <= index < len(PRACTICE) + len(HOLDOUT):
        raise ValueError("unknown synthetic episode")
    name, moves = (PRACTICE + HOLDOUT)[index]
    symbol = (BTC, ETH)[index % 2]
    start = FIRST + index * DAY
    # Buy request after three observations. At the two latencies, pay one or two
    # ticks more. Each sale has a distinct review, request and settlement tick.
    offsets = [-100, -50, 0, 0, 1, 2]
    for move in moves:
        offsets.extend((move, move, move - 1, move - 2))
    if name == "Missed limit":
        # All seven sell requests miss their two-tick tolerance in this example.
        for at in REVIEWS:
            offsets[(at + 500) // 500] -= 6
            offsets[(at + 1_000) // 500] -= 6
    ticks = []
    with localcontext(Context(prec=80)):
        for n, cents in enumerate(offsets):
            price = format(Decimal(100) + Decimal(cents) / 100, ".2f")
            btc, eth = (price, "100.00") if symbol == BTC else ("100.00", price)
            ticks.append(Tick(start + n * 500, btc, eth))
    probes = (Probe(start + BUY, symbol),) + tuple(
        Probe(start + at, symbol, "sell") for at in REVIEWS
    )
    return Window(name, tuple(ticks), probes)
