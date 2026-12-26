"""Bind past-only test requests to the existing independent risk and settlement replay."""

import hashlib
import json
from collections import Counter
from dataclasses import asdict, dataclass, replace
from decimal import Context, Decimal, localcontext
from typing import Any

from sqlalchemy import select

from app import influences
from app.backtest.design import FX_TICK, Probe, Window, instruments
from app.backtest.returns import measure
from app.backtest.tape import build
from app.db import make_engine
from app.paper.history import START, LimitDecision, encode
from app.paper.replay import Costs
from app.paper.venue import Limit
from app.risk import engine, journal
from app.risk.publications import PublishedEvidence, scenario_pin

Row = dict[str, Any]
REQUIRED = ("mid_price", "last_price", "vwap_3")


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


@dataclass(frozen=True, slots=True)
class Prepared:
    window: Window
    segments: tuple[bytes, ...]
    publications: bytes
    influences_sha256: str
    observations: tuple[Row, ...]
    orders: tuple[LimitDecision, ...]
    seal: str = ""

    def fingerprint(self) -> str:
        # Detect accidental drift across arms, including edits to nested observation rows.
        return sha(encode(dict(
            design=asdict(self.window), archives=[sha(s) for s in self.segments],
            publications=sha(self.publications), influences=self.influences_sha256,
            observations=self.observations, orders=[asdict(o) for o in self.orders],
        )).encode("ascii"))


def _request(probe: Probe, rows: list[Row]) -> LimitDecision | None:
    # No execution book, later observation, outcome, coverage count or performance input.
    if (
        tuple(r["key"] for r in rows) != REQUIRED
        or any(r["at_ms"] != probe.at_ms or r["symbol"] != probe.symbol for r in rows)
        or any(ref["available_ms"] >= probe.at_ms for r in rows for ref in r["refs"])
    ):
        raise ValueError("unavailable or misaligned inputs")
    if any(r["value"] is None for r in rows):
        return None
    # Invented trades occur at the ask. Allow two ticks of movement beyond the
    # previous ask or bid, with a one-tick spread. Never choose side or size by price.
    with localcontext(Context(prec=160)):
        offset = Decimal("0.02") if probe.side == "buy" else Decimal("-0.03")
        cap = Decimal(rows[1]["value"]) + offset
        return LimitDecision(
            f"probe-{probe.at_ms}", probe.symbol, probe.side, probe.quantity, probe.at_ms,
            Limit(format(cap, ".2f"), probe.policy),
        )


def prepare(window: Window) -> Prepared:
    segments, publications = build(window.ticks)
    times = tuple(p.at_ms for p in window.probes)
    if not set(times) <= {tick.at_ms for tick in window.ticks}:
        raise ValueError("request outside synthetic samples")
    report = influences.evaluate(segments, times, source="synthetic")
    inputs = {(r["at_ms"], r["symbol"], r["key"]): r for r in json.loads(report)["rows"]}
    observations, orders = [], []
    for probe in window.probes:
        selected = [inputs[probe.at_ms, probe.symbol, key] for key in REQUIRED]
        order = _request(probe, selected)
        observations.append(dict(
            probe=asdict(probe), inputs=selected, request=asdict(order) if order else None,
            withheld=[r["reason"] for r in selected if r["value"] is None],
        ))
        if order is not None:
            orders.append(order)
    data = Prepared(window, segments, publications, sha(report), tuple(observations), tuple(orders))
    return replace(data, seal=data.fingerprint())


def _ledger(
    data: Prepared, orders: tuple[LimitDecision, ...], costs: Costs,
) -> tuple[Row, Row, list[tuple[Row, Row]]]:
    rules, stop = instruments(), data.window.stop_ms
    segments = list(data.segments)
    pin = scenario_pin(
        data.publications, segments, orders, rules=rules, fx_tick=FX_TICK,
        costs=costs, stop_ms=stop,
    )
    evidence = PublishedEvidence(data.publications, pin)
    db = make_engine("sqlite://")
    try:
        def replay(mode: journal.Mode) -> Row:
            return engine.run(
                db, segments, evidence, orders, rules=rules, fx_tick=FX_TICK, costs=costs,
                mode=mode, stop_ms=stop,
            )

        result = replay("new")
        if replay("verify") != result:
            raise ValueError("inconsistent risk replay")
        with db.connect() as conn:
            manifest = json.loads(conn.execute(select(journal.checkpoint.c.manifest)).scalar_one())
            entries = journal.entries
            query = select(entries.c.record, entries.c.state).order_by(entries.c.sequence)
            rows = [(json.loads(row.record), json.loads(row.state))
                    for row in conn.execute(query)]
    finally:
        db.dispose()
    expected = [tick.at_ms for tick in data.window.ticks]
    if result["status"] == "stopped":
        expected = expected[:result["sequence"]]
    if (
        [r["at_ms"] for r, _ in rows] != expected or not rows
        or len(rows) != result["sequence"] or result["state"] != rows[-1][1]
        or manifest["scenario_sha256"] != pin or manifest["source"] != "synthetic"
    ):
        raise ValueError("incomplete risk evidence")
    return result, manifest, rows


def _accounting(rows: list[tuple[Row, Row]]) -> Row:
    """Reconcile posted amounts only. A rejected candidate can also carry fee estimates."""
    exchange, conversion, shortfall, impact, spread = (Decimal(0) for _ in range(5))
    counts: Counter[str] = Counter()
    cash = START
    for event, state in rows:
        if "decision" in event:
            counts[event["decision"]["status"]] += 1
        if event.get("aborted"):
            counts["aborted"] += 1
        outcome = event.get("outcome", {})
        status = outcome.get("status")
        if status and status != "pending":
            counts["settlement_" + status] += 1
        if status in ("filled", "partial"):
            cash += Decimal(outcome["candidate_cash_delta_aud"])
            exchange += Decimal(outcome["exchange_fee_usdt"]) * Decimal(outcome["fx_aud"])
            conversion += Decimal(outcome["fx_fee_aud"])
            shortfall += Decimal(outcome["shortfall_usdt"])
            impact += Decimal(outcome["impact_usdt"])
            spread += Decimal(outcome["spread_usdt"]) * Decimal(outcome["filled_quantity"]) / 2
        account = state["account"]
        basis = sum(Decimal(p["basis_aud"]) for p in account["positions"].values())
        if (
            cash != Decimal(account["cash_aud"])
            or exchange + conversion != Decimal(account["fees_aud"])
            or cash + basis != START + Decimal(account["realized_aud"])
        ):
            raise ValueError("backtest ledger does not balance")
    equity = rows[-1][1]["limits"]["equity"]
    return dict(
        **account, exchange_fees_aud=exchange, fx_fees_aud=conversion,
        exit_proceeds_aud=None if equity is None else Decimal(equity) - cash,
        half_spread_usdt=spread, shortfall_usdt=shortfall, impact_usdt=impact, counts=counts,
    )


def replay_trial(data: Prepared, arm: str, costs: Costs) -> Row:
    if data.fingerprint() != data.seal:
        raise ValueError("changed backtest inputs")
    if arm == "probe":
        orders = data.orders
    elif arm == "passive":
        # A single precommitted BTC purchase. Never substitute a later entry if it fails.
        first = data.window.probes[0]
        orders = tuple(o for o in data.orders if o.decision_ms == first.at_ms)
    elif arm == "cash":
        orders = ()
    else:
        raise ValueError("unknown trial")
    result, manifest, rows = _ledger(data, orders, costs)
    ticks = data.window.ticks
    performance = measure(
        rows, start_ms=ticks[0].at_ms, end_ms=ticks[-1].at_ms, status=result["status"],
    )
    with localcontext(Context(prec=160)):
        accounting = _accounting(rows)
    return dict(
        manifest=manifest, performance=performance, accounting=accounting, status=result["status"],
        stop_reason=result["state"]["limits"]["stop_reason"],
        pending=result["state"]["pending"], journal_sha256=sha(encode(rows).encode("ascii")),
        events=[dict(
            record=record, account=state["account"], limits=state["limits"],
        ) for record, state in rows],
    )
