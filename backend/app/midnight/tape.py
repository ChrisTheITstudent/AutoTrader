"""Closed synthetic event universe for a fixed two-day study.

A span is a lossless run of consecutive emissions with the same economic
content. It is never a claim that a sample stays valid until the next one.
Every source emits in every slot. Only the simulator knows its full schedule.
"""

from dataclasses import asdict, dataclass
from hashlib import sha256
from typing import Any

from app.backtest.design import BASE, BTC, DAY, ETH, START, STRESS
from app.market_data.depth_models import TOP_LEVELS
from app.market_data.models import SOURCE
from app.midnight.opening import Opening, opening
from app.paper.history import encode

VERSION = "autotrader.synthetic.transitions.v1"
STEP = 500
FIRST = START + DAY
LAST = FIRST + DAY
CHANNELS = ("btc_depth", "eth_depth", "aud", "btc_provider", "eth_provider", "orders")
PATHS = ("ordinary", "reversal", "suspension", "drawdown", "emergency")
Row = dict[str, Any]
Tape = tuple[bytes, ...]


def wire(value: object) -> bytes:
    return encode(value).encode("ascii")


def digest(value: bytes) -> str:
    return sha256(value).hexdigest()


@dataclass(frozen=True, slots=True)
class Plan:
    asset: str = BTC
    partial: bool = False
    stress: bool = False
    path: str = "ordinary"

    def __post_init__(self) -> None:
        if (type(self.asset) is not str or self.asset not in (BTC, ETH)
                or type(self.partial) is not bool or type(self.stress) is not bool
                or type(self.path) is not str or self.path not in PATHS):
            raise ValueError("unknown synthetic study")

    def lot(self) -> Opening:
        return opening(self.asset, self.partial, self.stress)


def identity(plan: Plan, lot: Opening) -> bytes:
    return wire(dict(format=VERSION, source="synthetic", initial_aud="50.00",
                     step_ms=STEP, start=START, end=LAST, plan=asdict(plan),
                     account="fixed-lot@1", journal=lot.journal,
                     portfolio=asdict(lot.portfolio), limits=asdict(lot.limits),
                     costs=asdict(STRESS if plan.stress else BASE)))


def times() -> tuple[int, ...]:
    # Split at every economic change and at both sides of each calendar cut.
    return (START + 3000, START + DAY // 3, START + 2 * DAY // 3, FIRST - STEP,
            FIRST, FIRST + STEP, FIRST + DAY // 2, LAST - STEP, LAST)


def _book(ask: int) -> Row:
    return dict(
        asks=[[f"{ask+i}.00", "1"] for i in range(TOP_LEVELS)],
        bids=[[f"{ask-i-1}.99", "1"] for i in range(TOP_LEVELS)],
    )


def payload(plan: Plan, lot: Opening, at: int) -> Row:
    # The first day is identical for ordinary and reversal. Their first
    # new-day prices deliberately differ at exactly the same timestamp.
    index = times().index(at)
    btc = (100, 102, 100, 101, 98, 100, 103, 99)[index]
    eth = (100, 99, 101, 99, 103, 102, 100, 102)[index]
    if index == 4 and plan.path == "reversal":
        btc, eth = 105, 95
    if index == 2 and plan.path == "suspension":
        btc = eth = 86
    if index == 3 and plan.path == "drawdown":
        btc = eth = 190
    bid = "1.499" if index < 5 else "1.489"
    ask = "1.500" if index < 5 else "1.490"
    return dict(
        btc_depth=_book(btc), eth_depth=_book(eth),
        aud=dict(source="kraken_spot", bid=bid, ask=ask, size="100",
                 trade="1.4995" if index < 5 else "1.4895", aligned=True, usable=True),
        btc_provider=dict(symbol=BTC, selected=SOURCE, fresh=True, disagreement=False),
        eth_provider=dict(symbol=ETH, selected=SOURCE, fresh=True, disagreement=False),
        orders=dict(known=True, pending=None, entry=lot.order_id, filled=lot.filled,
                    cancelled=lot.cancelled, journal=lot.journal,
                    emergency=plan.path == "emergency" and at == FIRST),
    )


def sequence(at: int) -> int:
    return 1 + (at - START) // STEP


def record(plan: Plan) -> Tape:
    """Emit only the predetermined synthetic stream. No input files or live adapters."""
    lot = plan.lot()
    header = identity(plan, lot)
    run = digest(header)
    chain = run
    rows = [header]
    schedule = times()
    for at, end in zip(schedule[:-1], schedule[1:], strict=True):
        count = (end - at) // STEP
        first = sequence(at)
        last = first + count - 1
        values = payload(plan, lot, at)
        # For emission i the sequence, event and receipt advance by i, i*STEP,
        # i*STEP. The phase is a stable tie breaker within one instant.
        feeds = [
            dict(channel=name, phase=phase, first=first, last=last, count=count,
                 event_ms=at, received_ms=at, step_ms=STEP, value=values[name])
            for phase, name in enumerate(CHANNELS, 1)
        ]
        block = wire(dict(kind="events", run=run, previous=chain, at=at, until=end, feeds=feeds))
        rows.append(block)
        chain = digest(block)
        if end in (FIRST, LAST):
            # Simulator-issued end-of-prefix barrier. Phase zero at midnight
            # precedes EVERY new-day publication, including same-time quotes.
            barrier = wire(dict(kind="closed_before", run=run, previous=chain,
                                at=end, received_ms=end, phase=0,
                                through={key: last for key in CHANNELS}))
            rows.append(barrier)
            chain = digest(barrier)
    return tuple(rows)
