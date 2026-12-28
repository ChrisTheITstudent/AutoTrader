"""One bounded observation interval for a verified synthetic late order."""

import re
from dataclasses import dataclass

from app.backtest.design import BTC
from app.backtest.tape import Tick
from app.midnight.late_orders import confirmation
from app.midnight.orders import FIRST, STEP, Plan

VERSION = "autotrader.synthetic.continuation.v1"
TIMES = tuple(FIRST + i * STEP for i in range(7, 12))
PATHS = ("ordinary", "gap", "emergency", "suspension", "drawdown")


@dataclass(frozen=True, slots=True)
class Case:
    plan: Plan
    parent: str
    linked: str
    outcome: str
    path: str = "ordinary"

    def __post_init__(self) -> None:
        confirmation(self.plan, self.parent, self.outcome)
        if (type(self.linked) is not str or not re.fullmatch("[0-9a-f]{64}", self.linked)
                or self.linked == self.parent or type(self.path) is not str
                or self.path not in self.paths(self.outcome)):
            raise ValueError("unknown synthetic continuation")

    @staticmethod
    def paths(outcome: str) -> tuple[str, ...]:
        return PATHS if outcome == "filled" else PATHS[:3]

    def ticks(self) -> tuple[Tick, ...]:
        # Two subsequent observations exist even on a fault. They must not
        # conceal the refusal, clear a stop or be used to infer missing prices.
        prices = ["100.00", "102.00", "101.00", "104.00", "103.00"]
        if self.path == "suspension":
            prices[2] = "86.00"
        if self.path == "drawdown":
            prices[1:3] = ["180.00", "100.00"]
        return tuple(Tick(
            at, btc=price if self.plan.asset == BTC else "100.00",
            eth="100.00" if self.plan.asset == BTC else price,
            depth=not (i == 2 and self.path in ("gap", "emergency")),
        ) for i, (at, price) in enumerate(zip(TIMES, prices, strict=True)))
