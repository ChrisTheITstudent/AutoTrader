"""Cross-check every held-out alternative against the independent M4 ledger."""

from dataclasses import asdict, dataclass, replace
from decimal import Decimal
from typing import Any

from app.backtest.design import DAY, Probe, Window
from app.backtest.replay import Prepared, prepare, replay_trial, sha
from app.backtest.tape import Tick
from app.paper.history import encode
from app.paper.replay import Costs

from .design import ASSETS, END, FIRST, HORIZONS, LOT, Example, label

Row = dict[str, Any]


@dataclass(frozen=True, slots=True)
class Result:
    net: Decimal
    fees: Decimal
    drawdown: Decimal
    status: str
    journal: str


@dataclass(frozen=True, slots=True)
class Matrix:
    tape_id: str
    rows: tuple[Example, ...]
    cash: Result
    holds: tuple[Result, ...]
    sales: tuple[tuple[Result, ...], ...]


def _arm(data: Prepared, indices: tuple[int, ...], costs: Costs) -> Row:
    if data.fingerprint() != data.seal or len(data.orders) != 4 or len(data.observations) != 4:
        raise ValueError("missing or changed evidence")
    if not indices:
        return replay_trial(data, "cash", costs)
    sub = replace(
        data, window=replace(data.window, probes=tuple(data.window.probes[i] for i in indices)),
        orders=tuple(data.orders[i] for i in indices),
        observations=tuple(data.observations[i] for i in indices),
    )
    return replay_trial(replace(sub, seal=sub.fingerprint()), "probe", costs)


def _result(r: Row, status: str, asset: str, end: int) -> Result:
    p = r["performance"]
    a = r["accounting"]
    held = status in ("Held", "Unfilled")
    if (
        r["status"] != "complete" or r["pending"] is not None
        or not p["complete"] or p["last_ms"] != end
        or a["counts"]["settlement_filled"] != (0 if status == "Cash" else 1 if held else 2)
        or any(Decimal(a["positions"][s]["quantity"]) != (LOT if held and s == asset else 0)
               for s in ASSETS)
        or Decimal(a["realized_aud"]) != (Decimal(p["net_aud"]) if status == "Sold" else 0)
    ):
        raise ValueError("unreconciled account")
    return Result(Decimal(p["net_aud"]), Decimal(a["fees_aud"]),
                  Decimal(p["max_drawdown_pct"]), status, r["journal_sha256"])


def matrix(index: int, ticks: tuple[Tick, ...], costs: Costs) -> Matrix:
    start = FIRST + DAY * index
    rows = tuple(label(index, ticks, s, costs) for s in ASSETS)
    holds = []
    sales = []
    cash = None
    seal = ""
    for row in rows:
        symbol = row.asset
        probes = (Probe(row.at, symbol),) + tuple(
            Probe(row.at + h * 1000, symbol, "sell") for h in HORIZONS
        )
        data = prepare(Window(f"paired-{index}", ticks, probes))
        digest = sha(encode([sha(s) for s in data.segments] + [sha(data.publications)]).encode())
        if seal and seal != digest:
            raise ValueError("unmatched paired archives")
        seal = digest
        if cash is None:
            cash = _result(_arm(data, (), costs), "Cash", symbol, start + END)
            if cash.net or cash.fees:
                raise ValueError("cash changed")
        hold = _arm(data, (0,), costs)
        kept = _result(hold, "Held", symbol, start + END)
        holds.append(kept)
        results = []
        for slot, net in enumerate(row.net):
            trade = _arm(data, (0, slot + 1), costs)
            length = 5 + 2 * HORIZONS[slot]
            if (
                trade["events"][:length] != hold["events"][:length]
                or Decimal(hold["events"][length - 1]["limits"]["equity"]) - 50 != row.marks[slot]
            ):
                raise ValueError("pre-decision account changed")
            result = _result(trade, "Sold" if net is not None else "Unfilled", symbol, start + END)
            if net is not None and net != result.net:
                raise ValueError("counterfactual label differs from M4")
            if net is None and (result.net != kept.net or result.fees != kept.fees
                                or trade["accounting"]["counts"]["reserved"] != 2):
                raise ValueError("unfilled sale must retain the opening lot")
            results.append(result)
        sales.append(tuple(results))
    if cash is None:
        raise ValueError("missing cash benchmark")
    return Matrix(seal, rows, cash, tuple(holds), tuple(sales))


def fingerprint(results: tuple[Matrix, ...]) -> str:
    return sha(encode([asdict(case) for case in results]).encode("ascii"))
