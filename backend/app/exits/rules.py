"""Fixed hypotheses. Each decision sees one immutable, earlier observation only."""

from dataclasses import dataclass
from decimal import ROUND_FLOOR, Context, Decimal, localcontext
from typing import Any

from app.market_data.aud_quote import AudQuote
from app.market_data.aud_reference import FX_SOURCE
from app.paper.replay import Costs, settlement

from .learner import Model
from .paths import REVIEWS

POLICIES = (
    "Fixed 2s",
    "Adaptive target",
    "Trailing",
    "Reversal",
    "Net edge",
    "Hybrid",
    "Frozen model",
    "Hold",
)
_ZERO = Decimal(0)
_D = Decimal


@dataclass(frozen=True, slots=True)
class Reading:
    """All amounts in AUD. The move is from the prior review or the confirmed entry mark."""

    at: int
    mark: Decimal
    peak: Decimal
    move: Decimal
    previous_move: Decimal
    extra: Decimal | None


def proceeds(bid: Decimal, at: int, costs: Costs) -> Decimal:
    # M6's fixed synthetic FX and complete lot. Never look up a later conversion.
    fx = AudQuote(at, at, "1.499", "1.500", "100", "100")
    return settlement(bid * _D("0.060"), False, fx, FX_SOURCE, costs, {}, {})[0]


def forecast(bid: Decimal, prior_bid: Decimal, stamp: int, costs: Costs) -> Decimal:
    """Compare one further interval with exiting now, including sale costs on both paths."""
    with localcontext(Context(prec=80)):
        half = ((bid - prior_bid) / 2).quantize(_D("0.01"), rounding=ROUND_FLOOR)
        change = min(_D("0.60"), max(_D("-0.60"), half))
        # Allow the M6 limit tolerance on both alternatives. Waiting pays an
        # additional two-tick uncertainty allowance. Entry is sunk on both sides.
        current = bid - _D("0.02")
        later = current + change - _D("0.02")
        return proceeds(later, stamp, costs) - proceeds(current, stamp, costs)


def _reason(
    policy: str, r: Reading, target: Decimal, floor: Decimal | None, chance: Decimal | None
) -> str | None:
    if policy == "Fixed 2s":
        return "Two seconds since buy request"
    if r.at == REVIEWS[-1]:
        return "Last scheduled review"
    if r.extra is None or chance is None:
        raise ValueError("missing exit forecast")
    if policy in ("Trailing", "Hybrid") and floor is not None and r.mark <= floor:
        return "Trailing floor reached"
    if policy in ("Reversal", "Hybrid") and r.previous_move > 0 and r.move <= _D("-0.02"):
        return "Rise reversed by at least two cents"
    if policy in ("Adaptive target", "Hybrid") and r.mark >= target:
        if policy == "Adaptive target" or r.extra < _D("0.025"):
            return "Adaptive profit target reached"
    if policy in ("Net edge", "Hybrid") and r.extra <= 0:
        return "No estimated net benefit from waiting"
    if policy == "Frozen model" and chance >= _D("0.55"):
        return "Estimated chance of worse resale at least 55%"
    return None


def review(policy: str, r: Reading, model: Model) -> dict[str, Any]:
    if policy not in POLICIES[:-1] or r.at not in REVIEWS or r.peak < r.mark:
        raise ValueError("invalid exit review")
    with localcontext(Context(prec=80)):
        target = _D("0.06") + min(_D("0.12"), max(_ZERO, r.move) * _D("0.70"))
        floor = None
        if r.peak >= _D("0.05"):
            floor = r.peak - max(_D("0.02"), _D("0.30") * r.peak)
        chance = model.predict(r.mark, r.move) if r.at != REVIEWS[-1] else None
        reason = _reason(policy, r, target, floor, chance)
        return dict(
            at=r.at,
            mark=format(r.mark, "f"),
            peak=format(r.peak, "f"),
            move=format(r.move, "f"),
            target=format(target, "f") if policy in ("Adaptive target", "Hybrid") else None,
            floor=format(floor, "f")
            if policy in ("Trailing", "Hybrid") and floor is not None
            else None,
            prob=format(chance, "f") if chance is not None else None,
            extra=format(r.extra, "f") if r.extra is not None else None,
            action="Sell" if reason else "Hold",
            reason=reason or "Exit condition not met",
        )
