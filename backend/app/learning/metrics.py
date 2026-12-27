"""Descriptive scores for paired, matured synthetic outcomes. No model control."""

import re
from decimal import ROUND_HALF_EVEN, Context, Decimal, localcontext
from typing import Any

Rows = tuple[tuple[str, bool], ...]
_MINIMUM = 16
_THRESHOLD = Decimal("0.10")


def _totals(rows: Rows) -> tuple[Decimal, Decimal, dict[str, int]]:
    if type(rows) is not tuple:
        raise ValueError("expected a tuple of forecasts")
    total = squared = Decimal(0)
    counts = dict(tp=0, fp=0, tn=0, fn=0)
    for row in rows:
        if type(row) is not tuple or len(row) != 2:
            raise ValueError("expected a probability and a binary outcome")
        value, won = row
        if (
            type(value) is not str or not re.fullmatch(r"0\.[0-9]{12}|1\.0{12}", value)
            or type(won) is not bool
        ):
            raise ValueError("invalid forecast or unmatured outcome")
        p = Decimal(value)
        total += p
        error = p - int(won)
        squared += error * error
        if p > Decimal("0.5"):
            counts["tp" if won else "fp"] += 1
        else:
            counts["fn" if won else "tn"] += 1
    return total, squared, counts


def _mean(total: Decimal, n: int) -> str | None:
    return format(total / n, ".12f") if n else None


def score(rows: Rows) -> dict[str, Any]:
    """Report probability error, calibration in the mean and a strict 0.5 cutoff."""
    with localcontext(Context(prec=80, rounding=ROUND_HALF_EVEN)):
        total, squared, counts = _totals(rows)
        n = len(rows)
        wins = counts["tp"] + counts["fn"]
        return dict(
            n=n, wins=wins, brier=_mean(squared, n), confusion=counts,
            accuracy=_mean(Decimal(counts["tp"] + counts["tn"]), n),
            mean_probability=_mean(total, n), win_rate=_mean(Decimal(wins), n),
        )


def drift(reference: Rows, observed: Rows) -> dict[str, Any]:
    """Advisory rise in frozen-model Brier score. Compare before display rounding."""
    with localcontext(Context(prec=80, rounding=ROUND_HALF_EVEN)):
        _, before, _ = _totals(reference)
        _, after, _ = _totals(observed)
        m, n = len(reference), len(observed)
        status, rise = "insufficient", None
        if min(m, n) >= _MINIMUM:
            # Cross products are exact even when either block mean repeats.
            change = after * m - before * n
            status = "alert" if change >= _THRESHOLD * m * n else "stable"
            rise = _mean(change, m * n)
        return dict(
            status=status, reference_n=m, observed_n=n, minimum_n=_MINIMUM,
            threshold=format(_THRESHOLD, ".12f"), reference_brier=_mean(before, m),
            observed_brier=_mean(after, n), rise=rise,
        )
