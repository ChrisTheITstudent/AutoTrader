"""Two-feature logistic regression for a bounded synthetic experiment."""

import hashlib
import json
import re
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Context, Decimal, localcontext

Vector = tuple[str, str]
_ZERO = "0.000000000000"
_RATE = Decimal("0.25")
_MAX_ROWS = 10_000


def _fixed(value: Decimal) -> str:
    text = format(value, ".12f")
    return _ZERO if text == "-" + _ZERO else text


def _number(text: str) -> Decimal:
    if type(text) is not str or not re.fullmatch(r"-?(?:0|[1-9][0-9]{0,3})\.[0-9]{12}", text):
        raise ValueError("expected a fixed-point model value")
    return Decimal(text)


def _pair(x: Vector, limit: Decimal) -> tuple[Decimal, Decimal]:
    if type(x) is not tuple or len(x) != 2:
        raise ValueError("expected two model values")
    a, b = _number(x[0]), _number(x[1])
    if max(a.copy_abs(), b.copy_abs()) > limit:
        raise ValueError("model value outside bounds")
    return a, b


@dataclass(frozen=True, slots=True)
class Model:
    """A single immutable fit. The caller owns ordering and label maturity."""

    seen: int = 0
    wins: int = 0
    bias: str = _ZERO
    slopes: Vector = (_ZERO, _ZERO)

    def __post_init__(self) -> None:
        if (type(self.seen) is not int or type(self.wins) is not int
                or not 0 <= self.wins <= self.seen <= _MAX_ROWS):
            raise ValueError("invalid model counts")
        # Each residual is in [-1, 1] and each feature is in [-2, 2].
        with localcontext(Context(prec=48, rounding=ROUND_HALF_EVEN)):
            bias = _number(self.bias)
            _pair(self.slopes, 2 * _RATE * self.seen)
            if (not _RATE * (self.wins - self.seen) <= bias <= _RATE * self.wins
                    or "-" + _ZERO in (self.bias, *self.slopes)):
                raise ValueError("invalid model weights")

    def prior(self) -> str:
        """Estimate the positive rate with one extra success and one extra failure."""
        with localcontext(Context(prec=48, rounding=ROUND_HALF_EVEN)):
            return _fixed(Decimal(self.wins + 1) / (self.seen + 2))

    def predict(self, x: Vector) -> str:
        first, second = _pair(x, Decimal(2))
        with localcontext(Context(prec=48, rounding=ROUND_HALF_EVEN)):
            a, b = map(Decimal, self.slopes)
            score = Decimal(self.bias) + a * first + b * second
            return _fixed(1 / (1 + (-score).exp()))

    def update(self, x: Vector, won: bool) -> "Model":
        """Take one log-loss gradient step using the recorded probability."""
        if type(won) is not bool or self.seen == _MAX_ROWS:
            raise ValueError("invalid training update")
        with localcontext(Context(prec=48, rounding=ROUND_HALF_EVEN)):
            step = _RATE * (int(won) - Decimal(self.predict(x)))
            a, b = map(Decimal, self.slopes)
            return Model(
                self.seen + 1, self.wins + int(won), _fixed(Decimal(self.bias) + step),
                (_fixed(a + step * Decimal(x[0])), _fixed(b + step * Decimal(x[1]))),
            )

    def snapshot(self) -> bytes:
        return json.dumps({
            "format": "autotrader.learning.logistic.v1", "source": "synthetic",
            "rate": str(_RATE), "seen": self.seen, "wins": self.wins,
            "bias": self.bias, "slopes": self.slopes,
        }, sort_keys=True, separators=(",", ":")).encode("ascii")


def restore(raw: bytes, expected: str) -> Model:
    """Recover only canonical model bytes matching a separately retained digest."""
    if (type(raw) is not bytes or not 0 < len(raw) <= 512 or type(expected) is not str
            or hashlib.sha256(raw).hexdigest() != expected):
        raise ValueError("model digest mismatch")
    try:
        data = json.loads(raw)
        model = Model(data["seen"], data["wins"], data["bias"], tuple(data["slopes"]))
        if model.snapshot() != raw:
            raise ValueError
        return model
    except (TypeError, ValueError, KeyError, RecursionError) as exc:
        raise ValueError("invalid model snapshot") from exc
