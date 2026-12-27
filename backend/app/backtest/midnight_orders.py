"""Measure two partial windows in one synthetic M4 account. No day or trade credit."""

from dataclasses import asdict, dataclass, replace
from decimal import ROUND_CEILING, ROUND_FLOOR, Context, Decimal, localcontext

from sqlalchemy import Engine

from app.backtest.design import BASE, STRESS
from app.backtest.returns import _summary
from app.midnight.orders import END, FIRST, START, STEP, Plan, Row, Tape
from app.paper.history import START as CAPITAL
from app.paper.replay import BPS, UNIT, ZERO, Costs
from app.risk import midnight_orders


def _require(valid: bool, what: str) -> None:
    if not valid:
        raise ValueError("unreconciled midnight " + what)


def _charges(gross: Decimal, buy: bool, costs: Costs) -> tuple[Decimal, Decimal, Decimal]:
    # Fixed synthetic bid and ask. Never reuse the reported charge to derive itself.
    sign = 1 if buy else -1
    rate = Decimal("1.500" if buy else "1.499")
    fee = (gross * costs.taker_bps / BPS).quantize(UNIT, rounding=ROUND_CEILING)
    converted = (gross + sign * fee) * rate
    fx_fee = (converted * costs.fx_bps / BPS).quantize(UNIT, rounding=ROUND_CEILING)
    amount = (converted + sign * fx_fee).quantize(
        UNIT, rounding=ROUND_CEILING if buy else ROUND_FLOOR)
    return amount, fee, fx_fee


@dataclass
class _Posted:
    """Recalculate actual fills from consumed levels, excluding estimated exit costs."""

    cash: Decimal = CAPITAL
    held: Decimal = ZERO
    basis: Decimal = ZERO
    realised: Decimal = ZERO
    fees: Decimal = ZERO
    fills: int = 0

    def check(self, account: Row, asset: str) -> None:
        positions = account["positions"]
        _require(Decimal(account["cash_aud"]) == self.cash
                 and Decimal(account["fees_aud"]) == self.fees
                 and Decimal(account["realized_aud"]) == self.realised
                 and self.cash + self.basis == CAPITAL + self.realised
                 and asset in positions and all(
                     Decimal(pos["quantity"]) == (self.held if key == asset else ZERO)
                     and Decimal(pos["basis_aud"]) == (self.basis if key == asset else ZERO)
                     for key, pos in positions.items()), "account")

    def post(self, pending: Row, fill: Row, at: int, costs: Costs) -> None:
        order = pending["order"]
        buy = order["side"] == "buy"
        qty = Decimal(fill["filled_quantity"])
        cancelled = Decimal(fill["cancelled_quantity"])
        levels = [(Decimal(p), Decimal(q)) for p, q in fill["candidate_levels"]]
        _require(not pending["invalidated"] and at == fill["available_ms"]
                 and at >= order["decision_ms"] + costs.latency_ms
                 and qty == Decimal("0.060") == Decimal(fill["candidate_quantity"])
                 and qty == sum(q for _, q in levels)
                 and qty + cancelled == Decimal(order["quantity"])
                 and (fill["status"] == "partial") == (cancelled > 0), "fill")
        sign = 1 if buy else -1
        gross = sum((p * q for p, q in levels), ZERO)
        rate = Decimal(fill["fx_aud"])
        amount, fee, fx_fee = _charges(gross, buy, costs)
        _require(gross == Decimal(fill["gross_usdt"]) and fee == Decimal(fill["exchange_fee_usdt"])
                 and fx_fee == Decimal(fill["fx_fee_aud"])
                 and rate == Decimal("1.500" if buy else "1.499")
                 and -sign * amount == Decimal(fill["candidate_cash_delta_aud"]), "charges")
        if buy:
            _require(ZERO < amount <= Decimal(pending["debit"]) <= self.cash, "debit")
            self.basis += amount
        else:
            _require(qty == self.held, "sale quantity")
            self.realised += amount - self.basis
            self.basis = ZERO
        self.held += sign * qty
        self.cash -= sign * amount
        self.fees += fee * rate + fx_fee
        self.fills += 1


def _reserve(plan: Plan, event: Row, pending: Row, seen: set[str]) -> None:
    order = event["request"]
    name = order["order_id"]
    requests = {o.decision_ms: asdict(o) for o in plan.requests()}
    _require(name not in seen and requests.get(event["at_ms"]) == order, "order identity")
    buy = order["side"] == "buy"
    gross = Decimal(order["quantity"]) * Decimal(order["limit"]["price"])
    debit = _charges(gross, True, STRESS if plan.stress else BASE)[0] if buy else ZERO
    decision = event["decision"]
    _require(decision["status"] == "reserved" and pending is not None
             and pending["order"] == order and pending["debit"] == decision["reserved_aud"]
             and not pending["invalidated"] and Decimal(pending["debit"]) == debit, "reservation")
    seen.add(name)


def _confirm(event: Row, prior: Row, pending: Row | None, plan: Plan) -> None:
    outcome, reply = event["outcome"], event["confirmation"]
    status = outcome["status"]
    order = prior["order"]
    quantity = Decimal(order["quantity"])
    confirmed = status
    if status == "unresolved":
        confirmed = "unknown" if plan.path == "unknown" else "halt"
        reason = "unknown_orders" if confirmed == "unknown" else "safety_hold"
        _require(outcome["reasons"] == [reason] and pending == dict(prior, invalidated=True),
                 "unconfirmed reservation")
    elif status == "cancelled":
        _require(plan.path == "cancel" and pending is None
                 and outcome["reasons"] == ["cancelled_in_flight"], "cancellation")
    elif status == "pending":
        _require(prior == pending, "pending order")
    else:
        _require(status in ("filled", "partial") and pending is None, "settlement")
    filled = Decimal(outcome.get("filled_quantity", 0))
    cancelled = quantity if status == "cancelled" else Decimal(outcome.get("cancelled_quantity", 0))
    remaining = quantity if pending else ZERO
    _require(reply["at_ms"] == reply["received_ms"] == event["at_ms"]
             and order["order_id"] == outcome["order_id"] == reply["order_id"]
             and confirmed == reply["status"] and filled + cancelled + remaining == quantity
             and (filled, cancelled, remaining) == tuple(
                 Decimal(reply[k]) for k in ("filled", "cancelled", "remaining")
             ), "confirmation")


def _window(label: str, opening: Decimal, closing: Decimal, start: _Posted, end: _Posted) -> Row:
    return dict(label=label, start_ms=START if label == "before" else FIRST,
                end_ms=FIRST - 1 if label == "before" else END,
                opening_aud=str(opening), closing_aud=str(closing),
                net_aud=format(closing - opening, "f"), fills=end.fills - start.fills,
                realised_aud=format(end.realised - start.realised, "f"),
                fees_aud=format(end.fees - start.fees, "f"))


def measure_orders(db: Engine, plan: Plan, records: Tape, *, expected_receipt: str) -> Row:
    """Check the receipt before extracting any result from the verified M4 journal."""
    result, rows = midnight_orders.verified(db, plan, records)
    if type(expected_receipt) is not str or expected_receipt != result["receipt"]:
        raise ValueError("external order receipt mismatch")
    with localcontext(Context(prec=160)):
        return _measure(plan, result, rows)


def _measure(plan: Plan, result: Row, rows: list[tuple[Row, Row]]) -> Row:
    problems: list[str] = []
    manual = bool(rows and rows[-1][0].get("kind") == "manual_stop")
    if manual:
        problems.append("operator_emergency_stop")
        rows = rows[:-1]
    refused = bool(rows and rows[-1][0].get("kind") == "order_refusal")
    if refused:
        problems.extend(rows[-1][0].get("evidence_errors") or ["order_refusal"])
        rows = rows[:-1]

    posted = _Posted()
    prior: Row | None = None
    seen: set[str] = set()
    closes: tuple[str, ...] = ()
    opening = CAPITAL
    at = START
    for n, (event, state) in enumerate(rows, 1):
        _require(event["sequence"] == n and event["at_ms"] == at <= END, "sequence")
        posted.check(event["before"], plan.asset)
        pending = state["pending"]
        if at == FIRST and not closes:
            close = event["boundary_equity"]
            _require(event["kind"] == "order_close" and event["phase"] == 0
                     and close is not None and close == rows[n-2][1]["limits"]["equity"]
                     and close == event["limits"]["equity"] == state["limits"]["equity"]
                     and prior is not None and event["reservation"] == pending == prior
                     and not {"request", "decision", "outcome", "confirmation"} & event.keys(),
                     "close")
            closes, before, opening = (close,), replace(posted), Decimal(close)
        else:
            _require(event["kind"] == "order_tick" and event["phase"] == 1
                     and event["boundary_equity"] is None, "tick")
            if prior is not None:
                _require("request" not in event and "outcome" in event, "overlapping order")
                _confirm(event, prior, pending, plan)
                fill = event["outcome"]
                if fill["status"] in ("filled", "partial"):
                    posted.post(prior, fill, at, STRESS if plan.stress else BASE)
                elif fill["status"] == "unresolved":
                    problems.extend(fill["reasons"])
            else:
                _require("outcome" not in event and "confirmation" not in event, "duplicate fill")
                if "request" in event:
                    if pending is None:
                        raise ValueError("missing reservation")
                    _reserve(plan, event, pending, seen)
                else:
                    _require(pending is None, "reservation")
            at += STEP
        _require(Decimal(state["limits"]["opening"]) == opening, "opening")
        if state["limits"]["suspended"] or event["limits"]["suspended"]:
            problems.append("daily_suspension")
        posted.check(state["account"], plan.asset)
        prior = pending

    posted.check(result["state"]["account"], plan.asset)
    if not closes:
        problems.append("unverified_midnight")
    if seen != {o.order_id for o in plan.requests()}:
        problems.append("missing_order")
    report, peak = _summary(rows, start_ms=START, end_ms=END, status=result["status"],
                            problems=list(dict.fromkeys(problems)))
    limits = result["state"]["limits"]
    _require(Decimal(peak) == Decimal(limits["peak"]), "peak")
    windows = []
    if report["complete"]:
        _require(posted.fills == (0 if plan.path == "cancel" else 2 if plan.path == "sale" else 1),
                 "fill count")
        windows = [_window("before", CAPITAL, opening, _Posted(), before),
                   _window("after", opening, Decimal(report["last_equity_aud"]), before, posted)]
        _require(sum(Decimal(w["net_aud"]) for w in windows) == Decimal(report["net_aud"]),
                 "window change")
    if refused or "unknown_orders" in problems:
        report["last_equity_aud"] = None
    if refused:
        report["boundary_missing"] = limits["boundary_missing"]
        report["evidence_error_ticks"] += 1
    report.update(windows=windows, closes=closes, source="synthetic", peak_aud=peak,
                  realised_aud=format(posted.realised, "f"), fees_aud=format(posted.fees, "f"),
                  suspended=limits["suspended"],
                  stop_reason="operator_emergency_stop" if manual else limits["stop_reason"],
                  qualified=False, credited_learning_days=0, credited_paper_days=0,
                  credited_trades=0)
    return report
