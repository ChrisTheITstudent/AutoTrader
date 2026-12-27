"""One bounded validation comparison. No access to held-out forecasts or trading."""

from decimal import Context, Decimal, localcontext
from typing import Any

TRIALS = (
    "prior", "full_all", "return_all", "book_all", "full_recent", "return_recent", "book_recent",
)


def _totals(folds: tuple[Decimal, ...]) -> tuple[Decimal, Decimal, Decimal]:
    if type(folds) is not tuple or len(folds) != 6 or any(
        type(x) is not Decimal or not x.is_finite() or not 0 <= x <= 24
        or int(x.as_tuple().exponent) < -24 for x in folds
    ):
        raise ValueError("expected six exact sums for 24 forecasts each")
    return sum(folds[::2], Decimal(0)), sum(folds[1::2], Decimal(0)), max(folds)


def rank(losses: dict[str, tuple[Decimal, ...]]) -> dict[str, Any]:
    """Compare equal-size folds in block order, baseline then stress within each block."""
    if (type(losses) is not dict or any(type(k) is not str for k in losses)
            or losses.keys() != set(TRIALS)):
        raise ValueError("expected the complete fixed trial set")
    # Squared errors have at most 24 fractional places, their total at most 144.
    with localcontext(Context(prec=32)):
        totals = {name: _totals(losses[name]) for name in TRIALS}
        ref_base, ref_stress, ref_peak = totals["prior"]
        trials = {}
        candidates = []
        for index, name in enumerate(TRIALS):
            base, stress, peak = totals[name]
            failures = []
            if name != "prior":
                if base >= ref_base:
                    failures.append("baseline_not_better")
                if stress >= ref_stress:
                    failures.append("stress_not_better")
                if peak > ref_peak:
                    failures.append("worst_fold_worse")
                if not failures:
                    candidates.append((max(base, stress), base + stress, index))
            trials[name] = dict(
                fold_sse=[format(x, "z.24f") for x in losses[name]],
                baseline_sse=format(base, ".24f"), stress_sse=format(stress, ".24f"),
                worst_fold_sse=format(peak, "z.24f"), eligible=not failures, failures=failures,
            )
        return dict(
            selected=TRIALS[min(candidates)[2]] if candidates else "prior",
            reason="robust_improvement" if candidates else "retain_prior", trials=trials,
        )
