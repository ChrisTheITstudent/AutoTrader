"""Offline comparison only. No rule here can place an order or select a live policy."""

from dataclasses import asdict, dataclass, replace
from decimal import Context, Decimal, localcontext
from itertools import product

from app.backtest.design import BASE, BTC, ETH, STRESS, Probe, Window
from app.backtest.replay import Prepared, Row, prepare, replay_trial
from app.paper.replay import Costs

from .paths import BUY, END, REVIEWS
from .replay import Outcome, _outcome, _reading
from .rules import Reading

RULES = ("Trailing", "Volatility", "Confirmation", "Reversal", "Combined")
STEPS = (2000, 1000, 500)
ARMS = tuple(product(RULES, STEPS))
TIMES = tuple(range(REVIEWS[0], REVIEWS[-1] + 1, 500))
MINIMUM = Decimal("0.02")


@dataclass(frozen=True, slots=True)
class Choice:
    reading: Reading
    gap: Decimal | None
    reason: str


def _gap(history: list[Reading], adjust: bool) -> Decimal:
    peak = history[-1].peak
    distance = peak * Decimal("0.30")
    # Exclude the current change and the irregular first move from the entry.
    if adjust and len(history) >= 6:
        noise = sum((abs(r.move) for r in history[-5:-1]), Decimal(0)) / 4
        distance = min(peak * Decimal("0.50"), peak * Decimal("0.20") + 2 * noise)
    return max(MINIMUM, distance)


def decide(history: list[Reading], rule: str, step: int) -> Choice | None:
    """One prefix ending 500 ms before this decision. No future mark or sale input."""
    if (
        (rule, step) not in ARMS or type(step) is not int or not history
        or tuple(r.at for r in history) != TIMES[:len(history)]
    ):
        raise ValueError("invalid adaptive review")
    current = history[-1]
    if (current.at - TIMES[0]) % step:
        return None
    with localcontext(Context(prec=160)):
        active = current.peak >= Decimal("0.05")
        adjust = rule in ("Volatility", "Combined")
        gap = _gap(history, adjust) if active and rule != "Reversal" else None
        if current.at == TIMES[-1]:
            return Choice(current, gap, "Last scheduled review")
        if not active:
            return None
        stride = step // 500
        if gap is not None and current.peak - current.mark >= gap:
            if rule in ("Trailing", "Volatility"):
                return Choice(current, gap, "Trailing floor reached")
            previous = history[:-stride]
            if previous:
                prior = previous[-1]
                if prior.peak >= Decimal("0.05") and prior.peak - prior.mark >= _gap(
                    previous, adjust
                ):
                    return Choice(current, gap, "Two consecutive floor breaches")
        if rule in ("Reversal", "Combined") and len(history) > 2 * stride:
            a, b = history[-1 - 2 * stride].mark, history[-1 - stride].mark
            if a > b > current.mark and a - current.mark >= MINIMUM:
                return Choice(current, gap, "Two declines totalling at least two cents")
    return None


def prepare_reviews(path: Window) -> Prepared:
    if not path.ticks or not path.probes:
        raise ValueError("missing adaptive inputs")
    origin, symbol = path.ticks[0].at_ms, path.probes[0].symbol
    entry = Probe(origin + BUY, symbol)
    if (
        path.stop_ms is not None or symbol not in (BTC, ETH)
        or tuple(t.at_ms - origin for t in path.ticks) != tuple(range(0, END + 1, 500))
        or path.probes != (entry, *(Probe(origin + t, symbol, "sell") for t in REVIEWS))
    ):
        raise ValueError("invalid adaptive path")
    probes = (entry, *(Probe(origin + t, symbol, "sell") for t in TIMES))
    data = prepare(replace(path, probes=probes))
    if len(data.orders) != len(probes) or len(data.observations) != len(probes):
        raise ValueError("missing adaptive inputs")
    return data


def _choices(events: list[Row], data: Prepared, costs: Costs) -> dict[tuple[str, int], Choice]:
    origin, symbol = data.window.ticks[0].at_ms, data.window.probes[0].symbol
    history: list[Reading] = []
    choices: dict[tuple[str, int], Choice] = {}
    for i, at in enumerate(TIMES, 1):
        prefix = events[:at // 500]
        history.append(_reading(prefix, data.observations[i], origin, at, symbol, history, costs))
        for arm in ARMS:
            if arm not in choices and (choice := decide(history, *arm)) is not None:
                choices[arm] = choice
    return choices


def _sell(data: Prepared, costs: Costs, events: list[Row], at: int) -> Outcome:
    # Bind just the two selected M6 requests to a fresh, independently verified M4 ledger.
    if data.fingerprint() != data.seal:
        raise ValueError("changed adaptive inputs")
    i = TIMES.index(at) + 1
    w = data.window
    arm = replace(data, window=replace(w, probes=(w.probes[0], w.probes[i])),
                  orders=(data.orders[0], data.orders[i]),
                  observations=(data.observations[0], data.observations[i]))
    trial = replay_trial(replace(arm, seal=arm.fingerprint()), "probe", costs)
    if trial["events"][:at // 500] != events[:at // 500]:
        raise ValueError("changed pre-request journal")
    result = _outcome(trial, w.ticks[0].at_ms, w.probes[0].symbol, at)
    # A rejected or absent request cannot count as a confirmed, unfilled sale.
    request = trial["events"][at // 500]["record"]
    due = at + (500 if costs == BASE else 1000)
    reply = trial["events"][due // 500]["record"].get("outcome", {})
    if (
        any(e["limits"]["suspended"] for e in trial["events"])
        or request.get("request") != asdict(arm.orders[1])
        or request.get("decision", {}).get("status") != "reserved"
        or reply.get("order_id") != arm.orders[1].order_id
        or (result.fill is not None and result.fill != due)
        or (result.fill is None and (
            reply.get("status") != "cancelled" or reply.get("reasons") != ["fok_unfilled"]
        ))
    ):
        raise ValueError("unverified adaptive sale")
    return result


def compare(data: Prepared, costs: Costs) -> Row:
    """Lock the requests before replaying any sales. Reuse outcomes only within this case."""
    if costs not in (BASE, STRESS):
        raise ValueError("unknown adaptive costs")
    origin, symbol = data.window.ticks[0].at_ms, data.window.probes[0].symbol
    hold = replay_trial(data, "passive", costs)
    _outcome(hold, origin, symbol, None)
    events = hold["events"]
    if any(e["limits"]["suspended"] for e in events):
        raise ValueError("suspended exit history")
    entry = next(e["record"]["at_ms"] - origin for e in events
                 if Decimal(e["account"]["positions"][symbol]["quantity"]))
    choices = _choices(events, data, costs)
    sales = {at: _sell(data, costs, events, at)
             for at in sorted({c.reading.at for c in choices.values()})}
    runs = []
    with localcontext(Context(prec=160)):
        for rule, step in ARMS:
            choice = choices[rule, step]
            r = choice.reading
            sale = sales[r.at]
            baseline = sales[choices["Trailing", 2000].reading.at]
            same_step = sales[choices["Trailing", step].reading.at]
            runs.append(dict(
                rule=rule, step_ms=step, request=r.at, fill=sale.fill,
                status="Sold" if sale.fill is not None else "Marked open",
                reason=choice.reason, mark=format(r.mark, "f"), peak=format(r.peak, "f"),
                gap=None if choice.gap is None else format(choice.gap, "f"),
                net=format(sale.net, "f"), fees=format(sale.fees, "f"),
                realised=None if sale.realised is None else format(sale.realised, "f"),
                drawdown=format(sale.drawdown, "f"), journal=sale.journal,
                delta=format(sale.net - baseline.net, "f"),
                rule_delta=format(sale.net - same_step.net, "f"),
            ))
    return dict(name=data.window.name, symbol=symbol, entry=entry, evidence=data.seal,
                runs=runs, replays=1 + len(sales))
