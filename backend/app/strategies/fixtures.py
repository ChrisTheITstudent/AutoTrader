"""Four predeclared synthetic days. No input files, external observations or fitting."""

from dataclasses import dataclass
from decimal import Context, Decimal, localcontext

from app.backtest.design import DAY, START
from app.backtest.tape import Tick

ENTRY_MS = (1500, 6500)
HOLD_MS = 2000
MATURITY_MS = HOLD_MS + 1000
NAMES = ("practice", "continuation", "reversal", "mixed")
FIRST = START + 10 * DAY


@dataclass(frozen=True, slots=True)
class MarketDay:
    name: str
    ticks: tuple[Tick, ...]
    stop_ms: int | None = None

    @property
    def entries(self) -> tuple[int, ...]:
        return tuple(self.ticks[0].at_ms + offset for offset in ENTRY_MS)


def _path(change: int, outcome: int) -> list[str]:
    """Changes in cents. Build the prior trades separately from the subsequent move."""
    # The prior three trades end at 100. Quotes then move one tick against
    # the requested side at 500 ms and two at 1000 ms.
    cents = (-2 * change, -change, 0, 0, 1, 2, outcome, outcome, outcome - 1, outcome - 2)
    return [format(Decimal(100) + Decimal(n) / 100, ".2f") for n in cents]


def _day(
    index: int, btc: tuple[int, int, int, int], eth: tuple[int, int, int, int],
    close: tuple[str, str],
) -> MarketDay:
    start = FIRST + index * DAY
    a = _path(*btc[:2]) + _path(*btc[2:])
    b = _path(*eth[:2]) + _path(*eth[2:])
    ticks = [Tick(start + n * 500, pa, pb) for n, (pa, pb) in enumerate(zip(a, b, strict=True))]
    ticks.extend(Tick(start + h * 3_600_000, *close) for h in range(1, 24))
    ticks.append(Tick(start + DAY - 1, *close))
    return MarketDay(NAMES[index], tuple(ticks))


def schedule() -> tuple[MarketDay, ...]:
    # Per instrument: preceding change, subsequent move, repeated at the second slot.
    with localcontext(Context(prec=160)):
        return (
            _day(0, (100, 100, 0, 0), (-100, 100, 0, 0), ("100.00", "100.00")),
            _day(1, (100, 120, -80, -90), (-100, -110, 90, 110), ("102.00", "99.00")),
            _day(2, (-100, 140, 120, -80), (80, -100, -90, 130), ("99.50", "101.50")),
            _day(3, (60, 30, -60, 20), (20, 80, -10, -30), ("100.20", "100.10")),
        )
