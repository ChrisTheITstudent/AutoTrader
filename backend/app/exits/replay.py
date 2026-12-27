"""Matched, counterfactual full-lot exits on a single M6 synthetic tape."""

from dataclasses import dataclass, replace
from decimal import Context, Decimal, localcontext
from typing import Any

from app.backtest.design import BASE, BTC, ETH, STRESS, Probe, Window
from app.backtest.replay import Prepared, prepare, replay_trial
from app.paper.history import START
from app.paper.replay import Costs

from .learner import Sample
from .paths import BUY, END, REVIEWS
from .rules import Reading, forecast, proceeds

Row = dict[str, Any]


@dataclass(frozen=True, slots=True)
class Outcome:
    request: int | None
    fill: int | None
    net: Decimal
    realised: Decimal | None
    fees: Decimal
    drawdown: Decimal
    journal: str


@dataclass(frozen=True, slots=True)
class Episode:
    name: str
    symbol: str
    origin: int
    entry: int
    basis: Decimal
    points: tuple[tuple[int, Decimal], ...]
    readings: tuple[Reading, ...]
    hold: Outcome
    sales: tuple[Outcome, ...]
    seal: str

    def pairs(self, index: int) -> tuple[Sample, ...]:
        # Outcomes enter training and scoring only after each later fill.
        result = []
        for i, r in enumerate(self.readings[:-1]):
            a, b = self.sales[i : i + 2]
            if a.realised is None or b.realised is None:
                continue
            if a.fill is None or b.fill is None or not r.at < a.fill < b.fill:
                raise ValueError("invalid exit maturity")
            result.append(
                Sample(
                    index,
                    self.origin + r.at,
                    self.origin + b.fill,
                    r.mark,
                    r.move,
                    a.realised,
                    b.realised,
                )
            )
        return tuple(result)


def _trial(data: Prepared, costs: Costs, slot: int = 0) -> Row:
    # Reuse the archives, never an account. Each alternative selects just the
    # entry and at most one precomputed M6 request. M4 verifies a fresh ledger.
    if data.fingerprint() != data.seal:
        raise ValueError("changed exit evidence")
    if (
        type(slot) is not int or not 0 <= slot <= len(REVIEWS)
        or len(data.orders) != len(REVIEWS) + 1
        or len(data.orders) != len(data.window.probes)
        or len(data.observations) != len(data.orders)
    ):
        raise ValueError("missing exit inputs")
    indices = (0, slot) if slot else (0,)
    sub = replace(data.window, probes=tuple(data.window.probes[i] for i in indices))
    arm = replace(
        data,
        window=sub,
        orders=tuple(data.orders[i] for i in indices),
        observations=tuple(data.observations[i] for i in indices),
    )
    return replay_trial(replace(arm, seal=arm.fingerprint()), "probe", costs)


def _outcome(trial: Row, origin: int, symbol: str, at: int | None) -> Outcome:
    perf = trial["performance"]
    if (
        not perf["complete"]
        or trial["pending"] is not None
        or perf["last_ms"] != origin + END
        or trial["status"] != "complete"
    ):
        raise ValueError("incomplete or stopped exit trial")
    fills = [
        e["record"]["at_ms"] - origin
        for e in trial["events"]
        if e["record"].get("outcome", {}).get("status") == "filled"
    ]
    acc = trial["accounting"]
    open_lot = Decimal(acc["positions"][symbol]["quantity"])
    fill = None
    realised = None
    net = Decimal(perf["net_aud"])
    if len(fills) == 2:
        if at is None or fills[-1] <= at or open_lot or net != Decimal(acc["realized_aud"]):
            raise ValueError("sale does not reconcile")
        fill, realised = fills[-1], net
    elif len(fills) != 1 or open_lot != Decimal("0.060") or Decimal(acc["realized_aud"]):
        raise ValueError("unconfirmed opening lot")
    return Outcome(
        at,
        fill,
        net,
        realised,
        Decimal(acc["fees_aud"]),
        Decimal(perf["max_drawdown_pct"]),
        trial["journal_sha256"],
    )


def _reading(
    prefix: list[Row],
    source: Row,
    origin: int,
    at: int,
    symbol: str,
    earlier: list[Reading],
    costs: Costs,
) -> Reading:
    """Only earlier journal events and the M6 decision inputs reach this function."""
    if not prefix or prefix[-1]["record"]["at_ms"] != origin + at - 500:
        raise ValueError("missing earlier observation")
    if any(
        e["record"]["at_ms"] >= origin + at
        or e["record"]["evidence_errors"]
        or e["limits"]["stopped"]
        or e["limits"]["equity"] is None
        for e in prefix
    ):
        raise ValueError("unsafe exit history")
    held = [e for e in prefix if Decimal(e["account"]["positions"][symbol]["quantity"])]
    if not held or held[-1] != prefix[-1]:
        raise ValueError("position unavailable")
    values = [Decimal(e["limits"]["equity"]) - START for e in held]
    position = held[-1]["account"]["positions"][symbol]
    basis = Decimal(position["basis_aud"])
    stamp = origin + at - 500
    obs = prefix[-1]["record"]["observation"]
    if (
        not obs["orders_known"]
        or not obs["quote_usable"]
        or obs["quote_event_ms"] != stamp
        or symbol not in obs["aligned_symbols"]
        or Decimal(position["quantity"]) != Decimal("0.060")
    ):
        raise ValueError("missing position or conversion evidence")
    if (
        source["withheld"] or source["request"] is None
        or [row["key"] for row in source["inputs"]] != ["mid_price", "last_price", "vwap_3"]
    ):
        raise ValueError("missing exit decision evidence")
    for row in source["inputs"]:
        if (
            row["symbol"] != symbol
            or row["at_ms"] != origin + at
            or row["value"] is None
            or not row["refs"]
            or row["refs"][-1]["event_ms"] != stamp
            or any(ref["available_ms"] >= origin + at for ref in row["refs"])
        ):
            raise ValueError("misaligned exit evidence")
    bid = Decimal(source["inputs"][1]["value"]) - Decimal("0.01")
    if proceeds(bid, stamp, costs) - basis != values[-1]:
        raise ValueError("exit valuation mismatch")
    # The first bid after the buy is the initial reference. Later intervals
    # use the last review. In this fixture the entry ask is recorded at fill.
    if earlier:
        prev = earlier[-1]
        prior = prefix[(prev.at - 500) // 500]["record"]["observation"]
        if prior["at_ms"] != origin + prev.at - 500:
            raise ValueError("missing previous mark")
        prev_mark = prev.mark
        previous_move = prev.move
    else:
        prev_mark = values[0]
        previous_move = Decimal(0)
    move = values[-1] - prev_mark
    return Reading(at, values[-1], max(values), move, previous_move, None)


def episode(window: Window, costs: Costs) -> Episode:
    with localcontext(Context(prec=160)):
        return _evaluate(window, costs)


def _evaluate(window: Window, costs: Costs) -> Episode:
    if not window.ticks or not window.probes:
        raise ValueError("missing synthetic inputs")
    origin, symbol = window.ticks[0].at_ms, window.probes[0].symbol
    expected = (Probe(origin + BUY, symbol),) + tuple(
        Probe(origin + t, symbol, "sell") for t in REVIEWS
    )
    if (
        symbol not in (BTC, ETH)
        or window.probes != expected
        or costs not in (BASE, STRESS)
        or tuple(t.at_ms - origin for t in window.ticks) != tuple(range(0, END + 1, 500))
    ):
        raise ValueError("unmatched exit design")
    data = prepare(window)
    hold = _trial(data, costs)
    hold_result = _outcome(hold, origin, symbol, None)
    events = hold["events"]
    held = [e for e in events if Decimal(e["account"]["positions"][symbol]["quantity"])]
    entry = held[0]["record"]["at_ms"] - origin
    if entry >= REVIEWS[0]:
        raise ValueError("late entry")
    basis = Decimal(held[0]["account"]["positions"][symbol]["basis_aud"])
    readings: list[Reading] = []
    sales = []
    tick = window.ticks[entry // 500]
    prior_bid = Decimal(tick.btc if symbol == BTC else tick.eth) - Decimal("0.01")
    for i, at in enumerate(REVIEWS, 1):
        prefix = events[: at // 500]
        source = data.observations[i]
        r = _reading(prefix, source, origin, at, symbol, readings, costs)
        bid = Decimal(source["inputs"][1]["value"]) - Decimal("0.01")
        extra = forecast(bid, prior_bid, origin + at - 500, costs) if at != REVIEWS[-1] else None
        readings.append(replace(r, extra=extra))
        prior_bid = bid
        trial = _trial(data, costs, i)
        if trial["events"][: len(prefix)] != prefix:
            raise ValueError("earlier state changed")
        sales.append(_outcome(trial, origin, symbol, at))
    points = tuple(
        (e["record"]["at_ms"] - origin, Decimal(e["limits"]["equity"]) - START) for e in held
    )
    return Episode(
        window.name,
        symbol,
        origin,
        entry,
        basis,
        points,
        tuple(readings),
        hold_result,
        tuple(sales),
        data.seal,
    )
