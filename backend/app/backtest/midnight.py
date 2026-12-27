"""M6 performance from verified M4 journals for the fixed synthetic midnight study."""

from decimal import Context, Decimal, localcontext
from itertools import pairwise

from sqlalchemy import Engine

from app.backtest.design import START
from app.backtest.returns import Row, _summary
from app.midnight import study
from app.midnight.tape import FIRST, LAST, STEP, Plan, Tape, times
from app.paper.history import START as CAPITAL
from app.risk import midnight


def _schedule() -> list[tuple[int, str]]:
    # Opening mark seven is also the first instant of the first compressed block.
    # A close is the only phase allowed to precede a mark at the same timestamp.
    expected = []
    for at, end in pairwise(times()):
        for stamp in dict.fromkeys((at, end - STEP)):
            if stamp > START + 3000:
                expected.append((stamp, "midnight_mark"))
        if end in (FIRST, LAST):
            expected.append((end, "midnight_close"))
    return expected


def _closes(rows: list[tuple[Row, Row]]) -> tuple[str, ...]:
    schedule = _schedule()
    closes: list[str] = []
    opening = str(CAPITAL)
    for i, (event, state) in enumerate(rows):
        at = event["at_ms"]
        if event["sequence"] != i + 1:
            raise ValueError("unexpected midnight journal sequence")
        if i < 7:
            if at != START + i * STEP:
                raise ValueError("unexpected opening observation")
            continue
        if (i - 7 >= len(schedule) or (at, event["kind"]) != schedule[i - 7]
                or event["phase"] != (0 if event["kind"] == "midnight_close" else 1)):
            raise ValueError("unexpected midnight observation or phase")
        limits = state["limits"]
        if (state["pending"] is not None or state["account"] != rows[6][1]["account"]
                or any(k in event for k in ("request", "decision", "outcome"))):
            raise ValueError("changed holding after opening")
        if event["kind"] == "midnight_close":
            closing = event["boundary_equity"]
            if (closing is None or closing != rows[i - 1][1]["limits"]["equity"]
                    or closing != limits["equity"] or closing != event["limits"]["equity"]):
                raise ValueError("unreconciled close")
            closes.append(closing)
            opening = closing
        if limits["opening"] != opening or event["limits"]["opening"] != opening:
            raise ValueError("unreconciled day opening")
    return tuple(closes)


def _days(closes: tuple[str, ...]) -> list[Row]:
    days = []
    at, opening = START, CAPITAL
    for until, closing in zip((FIRST, LAST), closes, strict=True):
        net = Decimal(closing) - opening
        days.append(dict(
            start_ms=at, end_ms=until - 1, until_ms=until, opening_aud=str(opening),
            closing_aud=closing, net_aud=format(net, "f"), return_pct=format(
                net * 100 / opening, ".12f"),
        ))
        at, opening = until, Decimal(closing)
    return days


def _cross_check(report: Row, reference: study.Review) -> None:
    days = tuple(study.Day(
        day["until_ms"], day["opening_aud"], day["closing_aud"], day["net_aud"], day["return_pct"],
    ) for day in report["days"])
    if (report["complete"] != (reference.status == "verified")
            or report["closes"] != reference.closes
            or days != reference.days
            or report["peak_aud"] != reference.peak_aud
            or report["suspended"] != reference.suspended
            or report["stop_reason"] != reference.stop_reason
            or report["net_aud"] != reference.net_aud
            or report["return_pct"] != reference.return_pct):
        raise ValueError("M6 and independent midnight study disagree")


def measure_midnight(
    db: Engine, plan: Plan, records: Tape, *, expected_receipt: str,
) -> Row:
    """Check the separately retained M4 receipt before measuring the verified ledger."""
    result, rows = midnight.verified(db, plan, records)
    if type(expected_receipt) is not str or result["receipt"] != expected_receipt:
        raise ValueError("external midnight receipt mismatch")
    # A refusal or an operator stop has no new valuation or trustworthy event time.
    # Keep the verified prefix, including either close, for diagnosis.
    problems: list[str] = []
    manual = rows[-1][0].get("kind") == "manual_stop"
    if manual:
        problems.append("operator_emergency_stop")
        rows = rows[:-1]
    refused = bool(rows and rows[-1][0].get("kind") == "midnight_refusal")
    if refused:
        problems.extend(rows[-1][0]["evidence_errors"] or ["evidence_refused"])
        rows = rows[:-1]
    closes = _closes(rows)
    if len(closes) != 2:
        problems.append("unverified_midnight")
    if any(state["limits"]["suspended"] for _, state in rows):
        problems.append("daily_suspension")
    limits = result["state"]["limits"]
    report, peak = _summary(
        rows, start_ms=START, end_ms=LAST, status=result["status"], problems=problems,
    )
    if refused:
        report["evidence_error_ticks"] += 1
        report["boundary_missing"] = limits["boundary_missing"]
        report["last_equity_aud"] = None
    if peak != limits["peak"]:
        raise ValueError("unreconciled midnight peak")
    report.update(
        source="synthetic", coverage="synthetic_transition_endpoints", closes=closes,
        peak_aud=peak, suspended=limits["suspended"],
        stop_reason="operator_emergency_stop" if manual else limits["stop_reason"],
        qualified=False, credited_learning_days=0, credited_paper_days=0, credited_trades=0,
    )
    if report["complete"]:
        with localcontext(Context(prec=160)):
            days = _days(closes)
            nets = [Decimal(day["net_aud"]) for day in days]
            if sum(nets) != Decimal(report["net_aud"]):
                raise ValueError("unreconciled two-day return")
            report.update(days=days, loss_days=sum(value < 0 for value in nets))
    # An operator can seal any prefix. The independent fixture has no operator input.
    if not manual:
        _cross_check(report, study.review(plan, records))
    return report
