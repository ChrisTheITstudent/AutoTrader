"""Measure a single synthetic trial from a verified M4 journal, in event order."""

from decimal import Context, Decimal, localcontext
from itertools import pairwise
from typing import Any

from app.paper.history import START
from app.risk.limits import next_boundary_ms

Row = dict[str, Any]
DAY_MS = 86_400_000


def _drawdown(rows: list[tuple[Row, Row]]) -> tuple[str | None, list[Row]]:
    # A high immediately before a fill can be lost if only final states are kept.
    peak, worst = START, Decimal(0)
    missing = []
    observed = False
    for event, state in rows:
        marks = [("before", event["limits"]["equity"], event["mark_error"])]
        outcome = event.get("outcome", {})
        if outcome.get("status") in ("filled", "partial"):
            marks.append(("after", state["limits"]["equity"], outcome["post_mark_error"]))
        for phase, value, reason in marks:
            if value is None:
                missing.append(dict(at_ms=event["at_ms"], phase=phase, reason=reason))
                continue
            observed = True
            equity = Decimal(value)
            peak = max(peak, equity)
            worst = max(worst, (peak - equity) * 100 / peak)
    return format(worst, ".12f") if observed else None, missing


def measure(
    rows: list[tuple[Row, Row]], *, start_ms: int, end_ms: int, status: str,
) -> Row:
    """Inclusive endpoints. Each independent trial starts with AUD 50, including warm-up.

    M4 v2 qualifies only a single instant. A new day's first sample can never
    stand in for the prior midnight valuation. Keep failed trials visible.
    """
    midnight = next_boundary_ms(start_ms)
    next_boundary_ms(end_ms)
    statuses = ("complete", "paused", "stopped", "unresolved")
    if end_ms < start_ms or not rows or status not in statuses:
        raise ValueError("invalid trial or risk status")
    times = [event["at_ms"] for event, _ in rows]
    if (
        any(event["sequence"] != n for n, (event, _) in enumerate(rows, 1))
        or any(a >= b for a, b in pairwise(times))
        or times[0] < start_ms or times[-1] > end_ms
    ):
        raise ValueError("unexpected trial sequence")

    last = rows[-1][1]
    closing = last["limits"]["equity"]
    boundary_missing = any(state["limits"]["boundary_missing"] for _, state in rows)
    errors = sum(bool(event["evidence_errors"]) for event, _ in rows)
    with localcontext(Context(prec=160)):
        observed, missing = _drawdown(rows)
        reasons = []
        if status != "complete":
            reasons.append(status)
        if last["limits"]["stopped"] and status != "stopped":
            reasons.append("stopped")
        if last["pending"] is not None and status != "unresolved":
            reasons.append("unresolved")
        if times[0] != start_ms or times[-1] != end_ms:
            reasons.append("incomplete_window")
        if boundary_missing or end_ms >= midnight:
            reasons.append("unverified_midnight")
        if errors:
            reasons.append("evidence_errors")
        if missing or closing is None:
            reasons.append("missing_mark")
        net = None if reasons else Decimal(closing) - START
        pct = None if net is None else format(net * 100 / START, ".12f")

    days = []
    if net is not None and midnight - start_ms == DAY_MS and end_ms == midnight - 1:
        days.append(dict(start_ms=start_ms, end_ms=end_ms, opening_aud=str(START),
                         closing_aud=closing, net_aud=format(net, "f"), return_pct=pct))
    return dict(
        complete=not reasons, reasons=reasons, ticks=len(times), last_ms=times[-1],
        max_interval_ms=max((b - a for a, b in pairwise(times)), default=None),
        coverage="synthetic_sample_times_only", missing_marks=missing,
        boundary_missing=boundary_missing, evidence_error_ticks=errors,
        last_equity_aud=closing, observed_max_drawdown_pct=observed,
        max_drawdown_pct=None if reasons else observed,
        net_aud=None if net is None else format(net, "f"), return_pct=pct,
        days=days, loss_days=int(net < 0) if net is not None and days else None,
    )
