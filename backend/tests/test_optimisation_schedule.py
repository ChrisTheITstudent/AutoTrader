from dataclasses import asdict
from decimal import Decimal

import pytest

from app.backtest.design import DAY
from app.backtest.replay import sha
from app.backtest.tape import Tick
from app.influences.registry import encode
from app.learning import data
from app.optimisation.schedule import tape


@pytest.mark.parametrize("index", [-1, 8, True, False, 1.0, "0", None])
def test_closed_schedule(index: object) -> None:
    with pytest.raises(ValueError, match="unknown optimisation block"):
        tape(index)  # type: ignore[arg-type]


def test_fixed_paths_and_time_split() -> None:
    digests = []
    for i in range(8):
        ticks = tape(i)
        start = data.FIRST + (8 + i) * DAY
        assert tuple(t.at_ms for t in ticks) == tuple(range(start, start + 60_000, 500))
        assert all(t.depth and t.orders_known and Decimal(t.ask_qty) >= data.LOT for t in ticks)
        digests.append(sha(encode([asdict(t) for t in ticks])))
    expected = "c4012b5894a0fc696208a7573373be97f33406da13f28f6f511575594c2441c0"
    assert sha(encode(digests)) == expected


def _inputs(ticks: tuple[Tick, ...]) -> set[tuple[Decimal, str]]:
    result: set[tuple[Decimal, str]] = set()
    for left, right in zip(ticks[1::10], ticks[2::10], strict=True):
        btc = Decimal(right.btc) - Decimal(left.btc)
        eth = Decimal(right.eth) - Decimal(left.eth)
        assert btc == -eth and btc != 0
        assert right.btc == right.eth == "100.00"
        result.update(((btc, right.ask_qty), (eth, right.ask_qty)))
    return result


def test_earlier_moves_do_not_repeat_across_blocks_or_m8() -> None:
    seen = {abs(step) for i in range(8) for step, _ in _inputs(data.tape(i))}
    for i in range(8):
        pairs = _inputs(tape(i))
        assert len(pairs) == 16
        magnitudes = {abs(step) for step, _ in pairs}
        assert len(magnitudes) == 2
        assert magnitudes.isdisjoint(seen)
        seen.update(magnitudes)
