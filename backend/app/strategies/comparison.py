"""Paired, descriptive comparisons over internally verified M6 trials only."""

from dataclasses import asdict
from decimal import Context, Decimal, localcontext
from itertools import pairwise
from typing import Any

from app.backtest.design import BASE, BTC, DAY, ETH, STRESS
from app.backtest.returns import measure
from app.paper.history import START, encode
from app.strategies.fixtures import ENTRY_MS, FIRST
from app.strategies.rules import RULES

Row = dict[str, Any]
_PASSIVE = {"passive_btc": BTC, "passive_eth": ETH}
_BENCHMARKS = ("cash", *_PASSIVE)
_ARMS = (*_BENCHMARKS, *RULES)
_LOT = Decimal("0.060")


def _common(trial: Row) -> str:
    # The plan and its scenario hash may differ. The market, rules and clocks must match.
    manifest = {k: v for k, v in trial["manifest"].items()
                if k not in ("orders", "scenario_sha256")}
    return encode((manifest, [e["record"]["at_ms"] for e in trial["events"]]))


def _complete(trial: Row) -> bool:
    manifest = trial["manifest"]
    events = trial["events"]
    if (
        manifest["source"] != "synthetic" or manifest["start_aud"] != str(START)
        or manifest["costs"] not in (asdict(BASE), asdict(STRESS))
        or not manifest["archives"] or not manifest["evidence_sha256"]
        or not events or trial["status"] != "complete" or trial["pending"] is not None
    ):
        return False
    # Recheck the full-day requirement against the underlying before/after marks.
    rows = [(e["record"], {**e, "pending": None}) for e in events]
    try:
        daily = measure(rows, start_ms=rows[0][0]["at_ms"], end_ms=rows[-1][0]["at_ms"],
                        status=trial["status"])
    except ValueError:
        return False
    return bool(daily["days"]) and daily == trial["performance"]


def _passive_filled(trial: Row, symbol: str, start: int) -> bool:
    orders = trial["manifest"]["orders"]
    fills = [e["record"]["outcome"] for e in trial["events"]
             if e["record"].get("outcome", {}).get("status") == "filled"]
    account = trial["accounting"]
    return (
        len(orders) == len(fills) == 1
        and orders[0]["side"] == "buy" and orders[0]["symbol"] == symbol
        and orders[0]["decision_ms"] == start + ENTRY_MS[0]
        and fills[0]["order_id"] == orders[0]["order_id"]
        and account["counts"].get("settlement_filled") == 1
        and Decimal(orders[0]["quantity"]) == Decimal(fills[0]["filled_quantity"]) == _LOT
        and Decimal(account["positions"][symbol]["quantity"]) == _LOT
    )


def _daily(trial: Row) -> Row:
    perf, accounting = trial["performance"], trial["accounting"]
    # M7 enters one lot at a time with fill-or-kill orders. Realised P&L changes
    # on the closing fill only. Hypothetical liquidation never creates a trade.
    trips = []
    for event in trial["events"]:
        record = event["record"]
        outcome = record.get("outcome", {})
        if outcome.get("status") == "partial":
            raise ValueError("unexpected partial strategy fill")
        if outcome.get("status") == "filled":
            before, after = record["before"], event["account"]
            if not any(Decimal(p["quantity"]) for p in after["positions"].values()):
                trips.append(format(Decimal(after["realized_aud"])
                                    - Decimal(before["realized_aud"]), "f"))
    return dict(
        net_aud=perf["net_aud"], return_pct=perf["return_pct"],
        max_drawdown_pct=perf["max_drawdown_pct"], fees_aud=str(accounting["fees_aud"]),
        closed_trades_aud=trips, open_at_end=any(
            Decimal(p["quantity"]) for p in accounting["positions"].values()
        ),
    )


def compare(trials: dict[str, Row], *, missing: tuple[str, ...] = ()) -> Row:
    """Withhold the entire paired day when an input or reference is missing."""
    if set(trials) != set(_ARMS) or type(missing) is not tuple or not set(missing) <= set(_ARMS):
        raise ValueError("invalid comparison arms")
    cash = trials["cash"]
    start = cash["events"][0]["record"]["at_ms"] if cash["events"] else None
    terms = _common(cash)
    reasons = []
    for name in _ARMS:
        trial = trials[name]
        if name in missing:
            reasons.append(f"{name}:missing_inputs")
        if _common(trial) != terms:
            reasons.append(f"{name}:unmatched_inputs")
        if not _complete(trial):
            reasons.append(f"{name}:incomplete_day")
        if name in _PASSIVE and (
            start is None or not _passive_filled(trial, _PASSIVE[name], start)
        ):
            reasons.append(f"{name}:no_passive_entry")
    if cash["manifest"]["orders"] or Decimal(cash["accounting"]["cash_aud"]) != START:
        reasons.append("cash:not_idle")
    result: Row = dict(
        comparable=not reasons, reasons=reasons, start_ms=start, costs=cash["manifest"]["costs"],
        arms=None, excess_aud=None,
    )
    if not reasons:
        with localcontext(Context(prec=160)):
            arms = {name: _daily(trials[name]) for name in _ARMS}
            net = {name: Decimal(a["net_aud"]) for name, a in arms.items()}
            result.update(arms=arms, excess_aud={
                rule: {ref: format(net[rule] - net[ref], "f") for ref in _BENCHMARKS}
                for rule in RULES
            })
    return result


def _range(values: list[str]) -> Row:
    numbers = [Decimal(v) for v in values]
    return dict(minimum=format(min(numbers), "f"), maximum=format(max(numbers), "f"))


def _aggregate(days: list[Row]) -> Row:
    trips = [Decimal(v) for day in days for v in day["closed_trades_aud"]]
    gains = sum((t for t in trips if t > 0), Decimal(0))
    losses = -sum((t for t in trips if t < 0), Decimal(0))
    reason = None
    if not trips:
        reason = "no_closed_trades"
    elif not losses:
        reason = "no_gross_loss"
    return dict(
        round_trips=len(trips), days_with_open_inventory=sum(d["open_at_end"] for d in days),
        gross_profit_aud=format(gains, "f"), gross_loss_aud=format(losses, "f"),
        profit_factor=format(gains / losses, ".12f") if losses else None,
        profit_factor_reason=reason, loss_days=sum(Decimal(d["net_aud"]) < 0 for d in days),
        fees_aud=format(sum(Decimal(d["fees_aud"]) for d in days), "f"),
        net_aud=_range([d["net_aud"] for d in days]),
        return_pct=_range([d["return_pct"] for d in days]),
        max_drawdown_pct=max((d["max_drawdown_pct"] for d in days), key=Decimal),
    )


def summarize(comparisons: tuple[Row, ...]) -> Row:
    """Three chronological holdouts. Never pool capital or drop a failed pair."""
    if type(comparisons) is not tuple:
        raise ValueError("invalid comparison series")
    days = sum(c["comparable"] is True for c in comparisons)
    reasons = []
    if len(comparisons) != 3:
        reasons.append("expected_three_holdouts")
    if days != len(comparisons):
        reasons.append("incomplete_pairs")
    if any(a["costs"] != b["costs"] for a, b in pairwise(comparisons)):
        reasons.append("mixed_costs")
    if any(c["start_ms"] != FIRST + n * DAY for n, c in enumerate(comparisons, 1)):
        reasons.append("unexpected_holdout_days")
    result: Row = dict(
        comparable=not reasons, days=days, reasons=reasons, arms=None, excess_aud=None,
    )
    if not reasons:
        with localcontext(Context(prec=160)):
            result["arms"] = {
                arm: _aggregate([c["arms"][arm] for c in comparisons]) for arm in _ARMS
            }
            result["excess_aud"] = {
                rule: {ref: _range([c["excess_aud"][rule][ref] for c in comparisons])
                       for ref in _BENCHMARKS}
                for rule in RULES
            }
    return result
