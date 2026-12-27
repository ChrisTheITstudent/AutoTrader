"""Closed synthetic schedule. No external input, order requests or position management."""

import json
from dataclasses import asdict, dataclass
from decimal import Context, Decimal, localcontext
from typing import Any

from app import influences
from app.backtest.design import BASE, BTC, DAY, START, STRESS
from app.backtest.replay import sha
from app.backtest.tape import Tick, build
from app.influences.registry import SYMBOLS, encode
from app.market_data.aud_quote import AudQuote
from app.market_data.aud_reference import FX_SOURCE
from app.paper.replay import Costs, settlement

FIRST = START + 20 * DAY
BLOCKS = 8
SLOTS = 12
HORIZON = 3000
LOT = Decimal("0.060")
COSTS = (("baseline", BASE), ("stress", STRESS))
FEATURES = ("return_bps", "book_imbalance")
_SHOCKS = (-21, 15, 5, -8, 0, 10, -14, 24, -15, 11, -4, 7)
Row = dict[str, Any]


def _path(step: int, pressure: int, shock: int, direction: int) -> tuple[str, ...]:
    # Cents around an ask of 100. The direction changes only the later move.
    move = 60 + direction * (step // 2 + pressure * 25) + shock
    values = (-2 * step, -step, 0, 0, 1, 2, move, move, move - 1, move - 2)
    return tuple(f"{(10000 + c) // 100}.{(10000 + c) % 100:02}" for c in values)


def tape(index: int) -> tuple[Tick, ...]:
    if type(index) is not int or not 0 <= index < BLOCKS:
        raise ValueError("unknown synthetic block")
    direction = -1 if index in (5, 6) else 1
    result = []
    for slot in range(SLOTS):
        offset = (slot + 5 * index) % SLOTS
        pressure = offset % 3 - 1
        step = (-106, -60, 60, 106)[offset % 4]
        # Allocate distinct return magnitudes to each block. The shuffled order
        # prevents a monotone increase in magnitude as the experiment progresses.
        step += (1 if step > 0 else -1) * (2 * ((5 * index) % BLOCKS) - 8)
        size = ("4", "1", "0.25")[pressure + 1]
        btc = _path(step, pressure, _SHOCKS[(slot + index) % SLOTS], direction)
        eth = _path(-step, pressure, _SHOCKS[(7 * slot + index + 1) % SLOTS], direction)
        at = FIRST + index * DAY + 5000 * slot
        for i, (a, b) in enumerate(zip(btc, eth, strict=True)):
            result.append(Tick(at + 500 * i, a, b, ask_qty=size))
    return tuple(result)


@dataclass(frozen=True, slots=True)
class Features:
    at_ms: int
    symbol: str
    x: tuple[str, str]
    available_ms: tuple[int, ...]
    rows_sha256: str


@dataclass(frozen=True, slots=True)
class Outcome:
    at_ms: int
    symbol: str
    cost_case: str
    mature_ms: int
    buy_ms: int
    sell_ms: int
    ask: str
    bid: str
    debit_aud: str
    proceeds_aud: str
    net_aud: str
    won: bool


@dataclass(frozen=True, slots=True)
class Block:
    index: int
    features: tuple[Features, ...]
    baseline: tuple[Outcome, ...]
    stress: tuple[Outcome, ...]
    tape_sha256: str
    archive_sha256: tuple[str, ...]
    m5_sha256: str

    def check(self) -> None:
        # Both symbols belong to the same time split. No missing, duplicate or crossed pairs.
        expected = tuple(
            (FIRST + self.index * DAY + i * 5000 + 1500, symbol)
            for i in range(SLOTS) for symbol in SYMBOLS
        )
        for (at, symbol), row, base, stress in zip(
            expected, self.features, self.baseline, self.stress, strict=True,
        ):
            if (
                (row.at_ms, row.symbol) != (at, symbol)
                or row.available_ms != (at - 1000, at - 500, at - 500)
            ):
                raise ValueError("misaligned or late observation")
            for (name, costs), outcome in zip(COSTS, (base, stress), strict=True):
                delay = _delay(costs)
                if (
                    (outcome.at_ms, outcome.symbol, outcome.cost_case) != (at, symbol, name)
                    or outcome.mature_ms != at + HORIZON
                    or outcome.buy_ms != at + delay or outcome.sell_ms != at + 2000 + delay
                    or type(outcome.won) is not bool
                    or outcome.won != (Decimal(outcome.net_aud) > 0)
                    or Decimal(outcome.proceeds_aud) - Decimal(outcome.debit_aud)
                    != Decimal(outcome.net_aud)
                ):
                    raise ValueError("misaligned or invalid outcome")


def _features(at: int, symbol: str, rows: tuple[Row, ...]) -> Features:
    receipts = []
    for key, row in zip(FEATURES, rows, strict=True):
        if (
            (row["symbol"], row["at_ms"], row["key"]) != (symbol, at, key)
            or row["stage"] != "observing" or row["version"] != 1
            or row["reason"] is not None or row["value"] is None
        ):
            raise ValueError("missing or invalid M5 input")
        offsets = (1000, 500) if key == "return_bps" else (500,)
        for lag, ref in zip(offsets, row["refs"], strict=True):
            if ref["event_ms"] != at - lag or ref["available_ms"] != at - lag:
                raise ValueError("stale, tied or delayed M5 input")
            receipts.append(ref["available_ms"])
    change, pressure = (Decimal(r["value"]) for r in rows)
    x = (format(change / 100, ".12f"), format(pressure, ".12f"))
    return Features(at, symbol, x, tuple(receipts), sha(encode(rows)))


def _delay(costs: Costs) -> int:
    return 500 * ((costs.latency_ms + 499) // 500)


def _label(window: tuple[Tick, ...], symbol: str, case: str, costs: Costs) -> Outcome:
    # A hypothetical quoted round trip, never a claim of a risk-approved fill.
    if (
        len(window) != 10 or symbol not in SYMBOLS or (case, costs) not in COSTS
        or any(t.at_ms != window[0].at_ms + i * 500 or not t.depth or not t.orders_known
               or Decimal(t.ask_qty) < LOT for i, t in enumerate(window))
    ):
        raise ValueError("incomplete hypothetical window")
    offset = _delay(costs) // 500
    entry, exit_tick = window[3 + offset], window[7 + offset]
    ask = Decimal(entry.btc if symbol == BTC else entry.eth)
    bid = Decimal(exit_tick.btc if symbol == BTC else exit_tick.eth) - Decimal("0.01")

    def amount(price: Decimal, buy: bool, t: int) -> Decimal:
        fx = AudQuote(t, t, "1.499", "1.500", "100", "100")
        return settlement(price * LOT, buy, fx, FX_SOURCE, costs, {}, {})[0]

    debit = amount(ask, True, entry.at_ms)
    proceeds = amount(bid, False, exit_tick.at_ms)
    return Outcome(
        window[3].at_ms, symbol, case, window[-1].at_ms, entry.at_ms, exit_tick.at_ms,
        str(ask), str(bid), str(debit), str(proceeds), str(proceeds - debit), proceeds > debit,
    )


def _block(index: int, ticks: tuple[Tick, ...]) -> Block:
    if len(ticks) != SLOTS * 10:
        raise ValueError("incomplete schedule")
    segments, _ = build(ticks)
    instants = tuple(t.at_ms for t in ticks[3::10])
    report = influences.evaluate(segments, instants, source="synthetic")
    data = json.loads(report)
    selected = {(r["at_ms"], r["symbol"], r["key"]): r for r in data["rows"]}
    inputs = tuple(
        _features(at, s, tuple(selected[at, s, k] for k in FEATURES))
        for at in instants for s in SYMBOLS
    )
    outcomes = [
        tuple(_label(ticks[i:i + 10], s, case, costs)
              for i in range(0, len(ticks), 10) for s in SYMBOLS)
        for case, costs in COSTS
    ]
    block = Block(
        index, inputs, outcomes[0], outcomes[1], sha(encode([asdict(t) for t in ticks])),
        tuple(sha(segment) for segment in segments), sha(report),
    )
    block.check()
    return block


def dataset() -> tuple[Block, ...]:
    with localcontext(Context(prec=80)):
        return tuple(_block(i, tape(i)) for i in range(BLOCKS))
