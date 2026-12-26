"""Synthetic account replay. Only a verified earlier prefix can establish a position."""

import json
from dataclasses import asdict, dataclass, replace
from decimal import Decimal
from typing import Any

from app import influences
from app.backtest.design import BTC, ETH, Probe, Window
from app.backtest.replay import Prepared, prepare, replay_trial, sha
from app.backtest.tape import build
from app.paper.history import encode
from app.paper.replay import Costs
from app.strategies.fixtures import HOLD_MS, MATURITY_MS, MarketDay
from app.strategies.rules import KEYS, RULES, evaluate

Row = dict[str, Any]
SYMBOLS = (BTC, ETH)


@dataclass(frozen=True, slots=True)
class Samples:
    day: MarketDay
    archives: tuple[str, ...]
    publications: str
    measurements: str
    windows: dict[int, dict[str, tuple[Row, ...]]]
    seal: str = ""

    def fingerprint(self) -> str:
        return sha(encode((
            asdict(self.day),
            self.archives, self.publications, self.measurements, self.windows,
        )).encode("ascii"))

    def check(self) -> None:
        if self.fingerprint() != self.seal:
            raise ValueError("changed strategy inputs")


def sample(day: MarketDay) -> Samples:
    """Separate whole-run evidence from the five rows visible to each hypothesis."""
    segments, publications = build(day.ticks)
    times = tuple(t for entry in day.entries for t in (entry, entry + HOLD_MS))
    if not set(times) <= {tick.at_ms for tick in day.ticks}:
        raise ValueError("missing strategy instant")
    report = influences.evaluate(segments, times, source="synthetic")
    rows = {(r["at_ms"], r["symbol"], r["key"]): r for r in json.loads(report)["rows"]}
    windows = {t: {s: tuple(rows[t, s, k] for k in KEYS) for s in SYMBOLS} for t in times}
    data = Samples(day, tuple(sha(s) for s in segments), sha(publications), sha(report), windows)
    return replace(data, seal=data.fingerprint())


def choose(rule: str, at: int, inputs: dict[str, tuple[Row, ...]], costs: Costs) -> Row:
    """Consider both assets together. Equal positive estimates use BTC first."""
    if set(inputs) != set(SYMBOLS):
        raise ValueError("incomplete opportunity")
    estimates = {s: evaluate(rule, s, at, inputs[s], costs) for s in SYMBOLS}
    candidates = [s for s in SYMBOLS if estimates[s]["action"] == "enter"]
    selected = None
    if not all(e["available"] for e in estimates.values()):
        reason = "missing_inputs"
    elif not candidates:
        reason = "no_positive_edge"
    else:
        selected = max(candidates, key=lambda s: Decimal(estimates[s]["edge_aud"]))
        reason = "positive_edge"
    return dict(at_ms=at, estimates=estimates, selected=selected, reason=reason)


def _check_requests(data: Prepared, probes: tuple[Probe, ...], samples: Samples) -> None:
    if len(data.orders) != len(probes):
        raise ValueError("missing execution inputs")
    for probe, observation in zip(probes, data.observations, strict=True):
        rows = samples.windows[probe.at_ms][probe.symbol]
        expected = {r["key"]: r for r in rows}
        if any(expected[row["key"]] != row for row in observation["inputs"]):
            raise ValueError("inconsistent strategy and execution windows")


def _replay(
    samples: Samples, probes: tuple[Probe, ...], costs: Costs, until: int | None = None,
) -> Row:
    # Prefix runs contain no event at or after the pending decision, even in the archive.
    day = samples.day
    ticks = tuple(t for t in day.ticks if until is None or t.at_ms < until)
    stop = day.stop_ms
    if until is not None and stop is not None and stop >= until:
        stop = None
    # M6 samples require a nonempty schedule. Its cash arm always submits zero orders.
    schedule = probes or (Probe(day.entries[0]),)
    data = prepare(Window(day.name, ticks, schedule, stop))
    if until is None and (
        samples.archives != tuple(sha(s) for s in data.segments)
        or samples.publications != sha(data.publications)
    ):
        raise ValueError("changed synthetic tape")
    if probes:
        _check_requests(data, probes, samples)
    return replay_trial(data, "probe" if probes else "cash", costs)


def _blocked(prior: Row) -> str | None:
    if prior["status"] == "stopped":
        return "terminal_stop"
    if prior["pending"] is not None:
        return "unresolved"
    if any(Decimal(p["quantity"]) for p in prior["accounting"]["positions"].values()):
        return "still_holding"
    return None


def _aligned(rows: tuple[Row, ...]) -> bool:
    if any(r["value"] is None for r in rows):
        return False
    last, book = rows[:2]
    return bool(last["refs"][-1]["event_ms"] == book["refs"][-1]["event_ms"])


def _after_entry(
    samples: Samples, probes: tuple[Probe, ...], costs: Costs,
) -> tuple[Row, str, Probe | None]:
    """A rejected, unfilled or unsettled purchase cannot generate a sale."""
    buy = probes[-1]
    at = buy.at_ms + HOLD_MS
    prefix = _replay(samples, probes, costs, until=at)
    if samples.day.stop_ms is not None and samples.day.stop_ms <= at:
        return prefix, "stopped", None
    if prefix["status"] != "complete":
        return prefix, prefix["status"], None
    quantity = Decimal(prefix["accounting"]["positions"][buy.symbol]["quantity"])
    if not quantity:
        return prefix, "no_fill", None
    if quantity != Decimal(buy.quantity):
        raise ValueError("unexpected fill-or-kill quantity")
    if not _aligned(samples.windows[at][buy.symbol]):
        return prefix, "missing_exit_inputs", None
    return prefix, "exit_requested", Probe(at, buy.symbol, "sell", buy.quantity)


def _match_prefix(prefix: Row, final: Row) -> None:
    events = prefix["events"]
    if events != final["events"][:len(events)]:
        raise ValueError("strategy replay changed an earlier decision")


def strategy(samples: Samples, costs: Costs, rule: str) -> tuple[Row, list[Row], bool]:
    samples.check()
    if rule not in RULES:
        raise ValueError("unknown rule")
    probes: tuple[Probe, ...] = ()
    decisions: list[Row] = []
    prefixes: list[Row] = []
    exits: list[Row] = []
    missing = False
    for at in samples.day.entries:
        if probes:
            prior = _replay(samples, probes, costs, until=at)
            prefixes.append(prior)
            block = _blocked(prior)
            if block:
                decisions.append(dict(at_ms=at, reason=block, selected=None))
                continue
        if samples.day.stop_ms is not None and samples.day.stop_ms <= at:
            decisions.append(dict(at_ms=at, reason="terminal_stop", selected=None))
            continue
        decision = choose(rule, at, samples.windows[at], costs)
        decisions.append(decision)
        if decision["selected"] is None:
            missing |= decision["reason"] == "missing_inputs"
            continue
        probes += (Probe(at, decision["selected"]),)
        prefix, reason, sale = _after_entry(samples, probes, costs)
        prefixes.append(prefix)
        exits.append(dict(entry_ms=at, exit_reason=reason, exit_ms=at + HOLD_MS,
                          entry_prefix_sha256=prefix["journal_sha256"]))
        missing |= reason == "missing_exit_inputs"
        if sale is not None:
            probes += (sale,)
    final = _replay(samples, probes, costs)
    for prefix in prefixes:
        _match_prefix(prefix, final)
    final["exit_reviews"] = exits
    return final, decisions, missing


def benchmark(samples: Samples, costs: Costs, symbol: str | None) -> Row:
    """Cash or a single first-slot purchase held to the end, without signal screening."""
    samples.check()
    at = samples.day.entries[0]
    if symbol is None or not _aligned(samples.windows[at][symbol]):
        return _replay(samples, (), costs)
    return _replay(samples, (Probe(at, symbol),), costs)


def alternative(samples: Samples, costs: Costs, at: int, symbol: str) -> Row:
    """Isolated, fixed-horizon opportunity. Never post it to any strategy ledger."""
    samples.check()
    if at not in samples.day.entries or symbol not in SYMBOLS:
        raise ValueError("unknown alternative")
    end = at + MATURITY_MS
    if not any(t.at_ms == end for t in samples.day.ticks):
        return dict(status="immature", net_aud=None)
    if not _aligned(samples.windows[at][symbol]):
        return dict(status="missing_inputs", net_aud=None)
    buy = Probe(at, symbol)
    prefix, reason, sale = _after_entry(samples, (buy,), costs)
    probes = (buy, sale) if sale is not None else (buy,)
    trial = _replay(samples, probes, costs, until=end + 1)
    _match_prefix(prefix, trial)
    accounting = trial["accounting"]
    realised = (
        trial["performance"]["complete"] and sale is not None
        and accounting["counts"].get("settlement_filled") == 2
        and not Decimal(accounting["positions"][symbol]["quantity"])
    )
    return dict(
        status="closed" if realised else "unavailable", exit_reason=reason, horizon_ms=end,
        net_aud=trial["performance"]["net_aud"] if realised else None,
        journal_sha256=trial["journal_sha256"],
        scenario_sha256=trial["manifest"]["scenario_sha256"],
        counts=accounting["counts"], reasons=trial["performance"]["reasons"],
        trial_sha256=sha(encode(trial).encode("ascii")),
    )
