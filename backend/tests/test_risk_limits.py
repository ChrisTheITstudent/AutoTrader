"""D4-D6 examples with no broker, data collector or wall clock."""

from dataclasses import asdict, replace
from datetime import UTC, datetime
from decimal import Decimal as D
from decimal import localcontext

import pytest

from app.risk.limits import Limits, next_boundary_ms, observe

DAY = 86_400_000
MIDNIGHT = int(datetime(2026, 12, 25, 14, tzinfo=UTC).timestamp()) * 1000
T = MIDNIGHT - 1000


@pytest.mark.parametrize(
    "value,breach", [("49.00000001", False), ("49", True), ("48.99999999", True)]
)
def test_suspension_is_inclusive_and_survives_intraday_recovery(value, breach):
    start = Limits()
    assert start.blocked and start.opening == start.peak == D("50")
    mark = observe(start, T, D(value))
    assert not mark.stopped and not mark.blocked and mark.suspended is breach
    assert observe(mark, T, D(value)) == mark
    recovered = observe(Limits(**asdict(mark)), T + 1, D("51"))
    assert recovered.suspended is breach and recovered.peak == D("51")
    assert start == Limits()


@pytest.mark.parametrize(
    "value,breach", [("54.00000001", False), ("54", True), ("53.99999999", True)]
)
def test_peak_survives_rollover_and_restart_and_stop_is_terminal(value, breach):
    high = observe(Limits(), T, D("60"))
    day = observe(high, MIDNIGHT, D("55"), boundary_equity=D("55"))
    assert day.peak == D("60") and day.opening == D("55")
    assert not day.suspended and not day.stopped
    result = observe(Limits(**asdict(day)), MIDNIGHT + 1, D(value))
    assert result.stopped is breach
    assert result.stop_reason == ("drawdown" if breach else None)
    if breach:
        assert observe(result, MIDNIGHT + DAY, D("61"), boundary_equity=D("61")) == result
        assert observe(result, MIDNIGHT + 2, None, emergency=True) == result


def test_boundary_is_pre_event_and_only_daily_suspension_clears():
    suspended = observe(Limits(), T, D("49"))
    assert next_boundary_ms(T) == MIDNIGHT
    assert next_boundary_ms(MIDNIGHT) == MIDNIGHT + DAY
    before = observe(suspended, MIDNIGHT - 1, D("52"))
    assert before.suspended
    fresh = observe(before, MIDNIGHT, D("51"), boundary_equity=D("52"))
    assert fresh.opening == fresh.peak == D("52") and not fresh.suspended
    # A different event in the same millisecond must not reset the day twice.
    lost = observe(fresh, MIDNIGHT, D("50.96"))
    assert lost.suspended and not lost.stopped
    later = observe(lost, MIDNIGHT + 36_000_000, D("53"))  # UTC midnight
    assert later.opening == D("52") and later.suspended
    with pytest.raises(ValueError):
        observe(lost, MIDNIGHT, D("55"), boundary_equity=D("55"))


def test_new_day_first_mark_cannot_be_substituted_for_the_opening():
    state = observe(Limits(), T, D("50"))
    marked = observe(state, MIDNIGHT + 400, D("49"), boundary_equity=D("50"))
    assert marked.opening == D("50") and marked.suspended
    absent = observe(state, MIDNIGHT + 400, None, boundary_equity=D("50"))
    assert absent.blocked and absent.equity is None and not absent.boundary_missing
    assert observe(absent, MIDNIGHT + 500, D("49")).suspended


def test_midnight_drawdown_cannot_be_hidden_by_next_mark():
    state = observe(Limits(), T, D("60"))
    stop = observe(state, MIDNIGHT + 500, D("65"), boundary_equity=D("54"))
    assert stop.stop_reason == "drawdown" and stop.stopped
    assert stop.at_ms == MIDNIGHT and stop.equity == D("54") and stop.peak == D("60")
    higher = observe(state, MIDNIGHT, D("63"), boundary_equity=D("70"))
    assert higher.peak == D("70") and higher.stopped


@pytest.mark.parametrize("prior", ["49", "50"])
def test_unreconciled_midnight_never_releases_on_a_later_day(prior):
    old = observe(Limits(), T, D(prior))
    missing = observe(old, MIDNIGHT, D("51"))
    assert missing.boundary_missing and missing.blocked
    assert missing.opening == old.opening and missing.suspended == old.suspended
    retry = observe(Limits(**asdict(missing)), MIDNIGHT + 1, D("52"))
    later = observe(retry, MIDNIGHT + DAY, D("53"), boundary_equity=D("52"))
    assert later.boundary_missing and later.blocked and later.peak == D("53")
    assert later.opening == old.opening and later.suspended == old.suspended
    # Missing daily evidence must never suppress peak-based protection.
    assert observe(later, MIDNIGHT + DAY + 1, D("47.7")).stopped


def test_one_boundary_value_cannot_bridge_multiple_missing_days():
    old = observe(Limits(), T, D("49"))
    gap = observe(old, MIDNIGHT + DAY, D("51"), boundary_equity=D("50"))
    assert gap.boundary_missing and gap.blocked and gap.suspended
    assert gap.opening == old.opening


def test_missing_equity_is_not_a_zero_mark_or_a_new_peak():
    high = observe(Limits(), T, D("60"))
    gap = observe(high, T + 1, None)
    assert gap.blocked and gap.equity is None and gap.peak == D("60")
    assert not gap.stopped and not gap.suspended
    assert not observe(gap, T + 2, D("60")).blocked
    assert observe(gap, T + 2, D("54")).stopped
    assert observe(high, T + 1, D("0")).stopped


def test_manual_stop_during_price_loss_needs_no_new_valuation():
    unavailable = observe(Limits(), T, None)
    stop = observe(unavailable, MIDNIGHT, None, emergency=True)
    assert stop.stopped and stop.stop_reason == "emergency" and stop.boundary_missing
    restored = Limits(**asdict(stop))
    assert observe(restored, MIDNIGHT + 1, D("60")) == stop
    assert observe(restored, MIDNIGHT, None, emergency=True) == stop


def test_fractional_thresholds_are_exact_despite_ambient_decimal_context():
    with localcontext() as context:
        context.prec = 3
        before = observe(Limits(), T, D("50.00000001"))
        state = observe(before, MIDNIGHT, D("49.00000001"), boundary_equity=D("50.00000001"))
        assert state.daily_floor == D("49.0000000098")
        assert state.drawdown_floor == D("45.000000009")
        assert not state.suspended
        assert observe(state, MIDNIGHT + 1, D("49")).suspended
        assert observe(state, MIDNIGHT + 1, D("45")).stopped


@pytest.mark.parametrize(
    "equity",
    [False, 50, 49.1, "50", D("NaN"), D("Infinity"), D("-1"), D("49.000000001"), D("1e999999")],
)
def test_invalid_valuations_rejected(equity):
    with pytest.raises(ValueError):
        observe(Limits(), T, equity)
    with pytest.raises(ValueError):
        observe(observe(Limits(), T, D("50")), MIDNIGHT, D("52"), boundary_equity=equity)


@pytest.mark.parametrize("stamp", [False, -1, 1.0, 4_102_444_800_001, T - 1])
def test_bad_time_or_regression_cannot_reset_risk(stamp):
    with pytest.raises(ValueError):
        observe(observe(Limits(), T, D("49")), stamp, D("51"))


def test_corrupt_state_and_ambiguous_requests_are_refused():
    marked = observe(Limits(), T, D("55"))
    for fields in (dict(peak=D("54")), dict(stopped=True), dict(suspended=1), dict(opening=D(0))):
        with pytest.raises(ValueError):
            replace(marked, **fields)
    with pytest.raises(ValueError):
        observe(marked, T, D("55"), emergency=1)
    with pytest.raises(ValueError):
        observe(Limits(), T, D("55"), boundary_equity=D("55"))


def test_restore_cannot_erase_breaches_or_invent_drawdown():
    suspended = observe(Limits(), T, D("49"))
    stopped = observe(suspended, T + 1, D("45"))
    with pytest.raises(ValueError, match="suspension"):
        replace(suspended, suspended=False)
    with pytest.raises(ValueError, match="missing drawdown"):
        replace(stopped, stopped=False, stop_reason=None)
    with pytest.raises(ValueError, match="supporting mark"):
        replace(suspended, stopped=True, stop_reason="drawdown")
