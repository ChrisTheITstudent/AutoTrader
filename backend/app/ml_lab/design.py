"""A prospective split by entire, simultaneous two-instrument opportunities."""

from dataclasses import dataclass
from decimal import Context, Decimal, localcontext
from hashlib import sha256
from itertools import pairwise

from app.backtest.design import BASE, BTC, DAY, ETH, START, STRESS
from app.backtest.tape import Tick
from app.market_data.aud_quote import AudQuote
from app.market_data.aud_reference import FX_SOURCE
from app.paper.replay import Costs, settlement

D = Decimal
Vector = tuple[float, ...]
FIRST = START + 500 * DAY
TRAIN, CALIBRATE, TEST = 96, 16, 24
SPLIT = TRAIN + CALIBRATE
ASSETS = (BTC, ETH)
HORIZONS = (2, 4, 6)
BUY = 2500
END = BUY + 7000
BLOCKS = ("Continuation", "Reversal", "Sideways", "Turbulence")
LOT = D("0.060")


@dataclass(frozen=True, slots=True)
class Example:
    index: int
    asset: str
    at: int
    mature: int
    x: Vector
    net: tuple[Decimal | None, ...]
    marks: tuple[Decimal, ...]


def _price(cents: int) -> str:
    return f"{cents // 100}.{cents % 100:02}"


def _path(index: int, asset: str, pressure: int) -> list[int]:
    # Independent deterministic draws by opportunity and instrument. The first
    # five observations are generated without using the subsequent block type.
    s = sha256(f"ml-122:{index}:{asset}".encode()).digest()
    level = 10000 + s[0] % 61 - 30
    steps = [s[i] % 137 - 68 for i in range(1, 5)]
    early = [level]
    for change in reversed(steps):
        early.insert(0, early[0] - change)
    trend = steps[-1] + sum(steps[:3]) // 4 + 32 * pressure
    noise = [s[i] % 71 - 35 for i in range(5, 8)]
    block = (index - SPLIT) // 6 if index >= SPLIT else 0
    if block == 1:
        trend = -trend
    moves = [22 + trend, 34 + trend * 3 // 2, 30 + 2 * trend]
    if block == 2:
        moves = [0, 0, 0]
    if block == 3:
        moves = [trend, -trend, trend // 2]
        noise = [3 * n for n in noise]
    ticks = early + [level, level + 1, level + 2]
    for move, shock in zip(moves, noise, strict=True):
        value = level + move + shock
        # One matched outage of liquidity in each test block, on both instruments.
        miss = 7 if index >= SPLIT and (index - SPLIT) % 6 == 5 else 0
        ticks.extend((value, value, value - 1 - miss, value - 2 - miss))
    return ticks


def tape(index: int) -> tuple[Tick, ...]:
    if type(index) is not int or not 0 <= index < SPLIT + TEST:
        raise ValueError("unknown paired episode")
    pressure = (index * 7 + index // 5) % 3 - 1
    size = ("4", "1", "0.25")[pressure + 1]
    a, b = (_path(index, symbol, pressure) for symbol in ASSETS)
    return tuple(
        Tick(FIRST + index * DAY + i * 500, _price(left), _price(right), ask_qty=size)
        for i, (left, right) in enumerate(zip(a, b, strict=True))
    )


def price(tick: Tick, symbol: str) -> Decimal:
    if symbol not in ASSETS:
        raise ValueError("unknown asset")
    return D(tick.btc if symbol == BTC else tick.eth)


def observe(prefix: tuple[Tick, ...], symbol: str, at: int) -> Vector:
    if (
        tuple(t.at_ms for t in prefix) != tuple(range(at - BUY, at, 500))
        or any(not t.depth or not t.orders_known for t in prefix)
    ):
        raise ValueError("incomplete or late entry observations")
    prices = [price(t, symbol) for t in prefix]
    returns = [float((b - a) / a * 100) for a, b in pairwise(prices)]
    size = D(prefix[-1].ask_qty)
    return (*returns, float((1 - size) / (1 + size)), float(prices[-1] - 100))


def _amount(t: Tick, asset: str, costs: Costs, buy: bool) -> Decimal:
    # Counterfactual labels use the same M3 rounding as the independent M4 trials.
    fx = AudQuote(t.at_ms, t.at_ms, "1.499", "1.500", "100", "100")
    unit = price(t, asset) - (D(0) if buy else D(".01"))
    return settlement(unit * LOT, buy, fx, FX_SOURCE, costs, {}, {})[0]


def label(index: int, ticks: tuple[Tick, ...], asset: str, costs: Costs) -> Example:
    first = FIRST + index * DAY
    if (
        costs not in (BASE, STRESS)
        or tuple(t.at_ms - first for t in ticks) != tuple(range(0, END + 1, 500))
        or any(not t.orders_known or not t.depth or D(t.ask_qty) < LOT for t in ticks)
    ):
        raise ValueError("unsafe synthetic tape")
    with localcontext(Context(prec=80)):
        x = observe(ticks[:5], asset, first + BUY)
        delay = 1 if costs == BASE else 2
        entry = ticks[5 + delay]
        if price(entry, asset) > price(ticks[4], asset) + D(".02"):
            raise ValueError("entry would not fill")
        debit = _amount(entry, asset, costs, True)
        net: list[Decimal | None] = []
        marks = []
        for seconds in HORIZONS:
            slot = 5 + seconds * 2
            previous, later = ticks[slot - 1], ticks[slot + delay]
            marks.append(_amount(previous, asset, costs, False) - debit)
            filled = price(later, asset) >= price(previous, asset) - D(".02")
            net.append(_amount(later, asset, costs, False) - debit if filled else None)
        return Example(index, asset, first + BUY, first + END, x, tuple(net), tuple(marks))


def examples(start: int, count: int, costs: Costs) -> tuple[Example, ...]:
    return tuple(
        label(i, tape(i), asset, costs) for i in range(start, start + count) for asset in ASSETS
    )
