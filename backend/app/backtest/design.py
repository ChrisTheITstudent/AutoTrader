"""Predeclared, invented price paths and requests for an execution test, never a signal."""

from dataclasses import dataclass, replace
from decimal import Context, Decimal, localcontext
from typing import Literal

from app.backtest.tape import Tick
from app.influences.registry import SYMBOLS
from app.paper.replay import Costs
from app.paper.venue import Rules
from app.risk.limits import next_boundary_ms

START = next_boundary_ms(1_800_000_000_000)
DAY = 86_400_000
BTC, ETH = SYMBOLS
BASE = Costs()
STRESS = Costs(taker_bps=15, fx_bps=15, latency_ms=750)
FX_TICK = Decimal("0.00001")


def instruments() -> dict[str, Rules]:
    # Illustrative spot filters. Even the smallest IOC lot must support a stressed exit.
    return {
        s: Rules(s, Decimal("0.01"), Decimal("1000000"), Decimal("0.01"),
                 Decimal("0.051"), Decimal("2"), Decimal("0.001"), Decimal("5"), Decimal("200"))
        for s in SYMBOLS
    }


@dataclass(frozen=True, slots=True)
class Probe:
    at_ms: int
    symbol: str = BTC
    side: Literal["buy", "sell"] = "buy"
    quantity: str = "0.060"
    policy: Literal["FOK", "IOC"] = "FOK"


@dataclass(frozen=True, slots=True)
class Window:
    name: str
    ticks: tuple[Tick, ...]
    probes: tuple[Probe, ...]
    stop_ms: int | None = None


def _day(index: int, name: str, btc_move: str, eth_move: str, close: str) -> Window:
    start = START + DAY * index
    probes = (
        Probe(start + 1500), Probe(start + 3500, BTC, "sell"),
        Probe(start + 5500, ETH), Probe(start + 7500, ETH, "sell"),
    )

    def price(offset: int, move: str) -> str:
        # Each side pays a one-tick adverse move at 500 ms, two at 1000 ms.
        level = Decimal("100.00")
        if offset >= 3000:
            level += Decimal(move)
        shift = {2000: 1, 2500: 2, 4000: -1, 4500: -2}.get(offset, 0)
        return str(level + Decimal("0.01") * shift)

    warm = [Tick(start + t, price(t, btc_move), price(t - 4000, eth_move))
            for t in range(0, 9001, 500)]
    # These sparse marks are observations only. No interpolation or orders between them.
    marks = [Tick(start + h * 3_600_000, close, price(5000, eth_move)) for h in range(1, 24)]
    marks.append(replace(marks[-1], at_ms=start + DAY - 1))
    return Window(name, tuple(warm + marks), probes)


def days() -> tuple[Window, ...]:
    with localcontext(Context(prec=160)):
        return (
            _day(0, "practice", "0", "0", "100.00"),
            _day(1, "holdout_1", "1.50", "-0.50", "102.00"),
            _day(2, "holdout_2", "-1.00", "0.40", "98.50"),
        )


def faults() -> tuple[Window, ...]:
    """Separate counterexamples, including rejected, stopped and unpriced paths."""
    t = START + 4 * DAY
    ticks = tuple(Tick(t + n * 500) for n in range(13))
    buy = Probe(t + 1500)
    again = Probe(t + 3500, ETH)

    def changed(index: int, *, qty: str = "1", known: bool = True,
                depth: bool = True, btc: str = "100.00") -> tuple[Tick, ...]:
        fault = replace(ticks[index], ask_qty=qty, orders_known=known, depth=depth, btc=btc)
        return (*ticks[:index], fault, *ticks[index + 1:])

    midnight = t + DAY
    return (
        Window("partial", changed(4, qty="0.060"),
               (replace(buy, quantity="0.061", policy="IOC"),)),
        Window("thin", changed(4, qty="0.051"), (buy,)),
        Window("limits", ticks, (replace(buy, quantity="0.200"), replace(again, side="sell"))),
        Window("unknown", changed(4, known=False), (buy, again)),
        Window("unpriced", changed(12, depth=False), (buy,)),
        Window("suspension", changed(5, btc="86.00"), (buy, again)),
        Window("drawdown", changed(5, btc="200.00"), (buy, again)),
        Window("emergency", ticks, (buy, again), t + 2000),
        Window("pending", ticks[:4], (buy,)),
        Window("stale", (*ticks[:3], *(Tick(t + 20_000 + i * 500) for i in range(6))),
               (Probe(t + 20_000), Probe(t + 22_000))),
        Window("midnight", tuple(Tick(midnight + i * 500) for i in range(-5, 5)),
               (Probe(midnight + 500),)),
    )
