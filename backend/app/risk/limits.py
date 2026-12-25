"""D4-D6 transitions over verified offline valuations in recorded event order."""

from dataclasses import dataclass, replace
from decimal import Context, Decimal, localcontext

_START = Decimal("50.00")
_UNIT = Decimal("0.00000001")
_PRECISION = 160  # Same precision as the paper ledger.
_DAY_MS = 86_400_000
_BRISBANE_OFFSET_MS = 36_000_000  # Replay convention: UTC+10, no host clock.


def _timestamp(value: int) -> None:
    if type(value) is not int or not 0 <= value <= 4_102_444_800_000:
        raise ValueError("invalid risk event timestamp")


def next_boundary_ms(at_ms: int) -> int:
    """First Brisbane midnight strictly after a UTC millisecond timestamp."""
    _timestamp(at_ms)
    return at_ms + _DAY_MS - (at_ms + _BRISBANE_OFFSET_MS) % _DAY_MS


def _amount(value: Decimal) -> None:
    # Never silently round a malformed input across a suspension or stop threshold.
    with localcontext(Context(prec=_PRECISION)):
        if (
            type(value) is not Decimal
            or not value.is_finite()
            or value < 0
            or value.adjusted() >= _PRECISION - 8
            or value != value.quantize(_UNIT)
        ):
            raise ValueError("invalid AUD valuation")


@dataclass(frozen=True, slots=True)
class Limits:
    """Derived from the journal. A missing midnight needs a corrected replay."""

    at_ms: int | None = None
    opening: Decimal = _START
    peak: Decimal = _START
    equity: Decimal | None = _START
    suspended: bool = False
    boundary_missing: bool = False
    stopped: bool = False
    stop_reason: str | None = None

    @property
    def blocked(self) -> bool:
        """Data uncertainty only. Suspension and terminal stop apply independently."""
        return self.at_ms is None or self.equity is None or self.boundary_missing

    @property
    def daily_floor(self) -> Decimal:
        with localcontext(Context(prec=_PRECISION + 2)):
            return self.opening * Decimal("0.98")

    @property
    def drawdown_floor(self) -> Decimal:
        with localcontext(Context(prec=_PRECISION + 2)):
            return self.peak * Decimal("0.90")

    def __post_init__(self) -> None:
        if self.at_ms is not None:
            _timestamp(self.at_ms)
        _amount(self.opening)
        _amount(self.peak)
        if self.equity is not None:
            _amount(self.equity)
            if self.equity > self.peak:
                raise ValueError("valuation exceeds recorded peak")
            if self.equity <= self.drawdown_floor and not self.stopped:
                raise ValueError("missing drawdown stop")
            if not self.boundary_missing and self.equity <= self.daily_floor and not self.suspended:
                raise ValueError("missing daily suspension")
        if self.stop_reason == "drawdown" and (
            self.equity is None or self.equity > self.drawdown_floor
        ):
            raise ValueError("drawdown stop without supporting mark")
        if (
            any(type(v) is not bool for v in (self.suspended, self.boundary_missing, self.stopped))
            or self.stop_reason not in (None, "drawdown", "emergency")
            or self.stopped != (self.stop_reason is not None)
            or self.opening <= 0
            or self.peak < max(self.opening, _START)
            or self.at_ms is None
            and (
                self.opening != _START
                or self.peak != _START
                or self.equity != _START
                or self.suspended
                or self.boundary_missing
                or self.stopped
            )
        ):
            raise ValueError("inconsistent risk state")


def _mark(state: Limits, at_ms: int, equity: Decimal | None, emergency: bool) -> Limits:
    reason = "emergency" if emergency else None
    suspended, peak = state.suspended, state.peak
    if equity is not None:
        peak = max(peak, equity)
        if not state.boundary_missing and equity <= state.daily_floor:
            suspended = True
        if equity <= state.drawdown_floor and not emergency:
            reason = "drawdown"
    return replace(
        state,
        at_ms=at_ms,
        equity=equity,
        peak=peak,
        suspended=suspended,
        stopped=reason is not None,
        stop_reason=reason,
    )


def observe(
    state: Limits,
    at_ms: int,
    equity: Decimal | None,
    *,
    boundary_equity: Decimal | None = None,
    emergency: bool = False,
) -> Limits:
    """Consume an actual mark, never a projected fill or a wall-clock value.

    Only the caller can establish fresh evidence at midnight before the new
    day's first event. An unverified mark must be supplied as None.
    """
    if state.stopped:
        return state
    _timestamp(at_ms)
    if type(emergency) is not bool or state.at_ms is not None and at_ms < state.at_ms:
        raise ValueError("invalid risk transition")
    if equity is not None:
        _amount(equity)
    midnight = next_boundary_ms(state.at_ms) if state.at_ms is not None else None
    if midnight is not None and at_ms >= midnight:
        if boundary_equity is None or at_ms >= midnight + _DAY_MS:
            state = replace(state, boundary_missing=True)
        else:
            _amount(boundary_equity)
            # A drawdown at midnight must stop before a later recovery can hide it.
            state = _mark(state, midnight, boundary_equity, False)
            if state.stopped:
                return state
            if not state.boundary_missing:
                state = replace(state, opening=boundary_equity, suspended=False)
    elif boundary_equity is not None:
        raise ValueError("unexpected midnight valuation")
    return _mark(state, at_ms, equity, emergency)
