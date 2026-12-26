"""Hand-checked measurements over synthetic marks, including denied comparisons."""

import json
from dataclasses import asdict
from decimal import Decimal, localcontext

import pytest

from app.backtest.returns import measure
from app.paper.history import encode
from app.risk.limits import Limits, observe

START = 1_800_021_600_000  # Brisbane midnight
END = START + 86_400_000 - 1


def journal(*samples):
    """Use M4's actual limit transitions and canonical decimal serialisation."""
    limits = Limits()
    result = []
    for n, (at, value, *fill) in enumerate(samples, 1):
        limits = observe(limits, at, None if value is None else Decimal(value))
        event = dict(at_ms=at, sequence=n, limits=asdict(limits), evidence_errors=[],
                     mark_error="unknown_equity" if value is None else None)
        if fill:
            status, after = fill
            limits = observe(limits, at, None if after is None else Decimal(after))
            event["outcome"] = dict(status=status, post_mark_error=(
                "awaiting_new_bid_depth" if after is None else None
            ))
        state = dict(limits=asdict(limits), pending=None)
        result.append((json.loads(encode(event)), json.loads(encode(state))))
    return result


def score(rows, status="complete", end=END):
    return measure(rows, start_ms=START, end_ms=end, status=status)


@pytest.mark.parametrize("closing,net,pct,loss", [
    ("49.99999999", "-0.00000001", "-0.000000020000", 1),
    ("50.00", "0.00", "0.000000000000", 0),
    ("51", "1.00", "2.000000000000", 0),
])
def test_signed_daily_result_after_conservative_marks(closing, net, pct, loss):
    rows = journal((START, "50"), (END, closing))
    with localcontext() as context:
        context.prec = 3
        report = score(rows)
    assert report["complete"] and not report["reasons"]
    assert report["return_pct"] == pct and report["net_aud"] == net
    assert report["loss_days"] == loss
    assert report["days"] == [dict(start_ms=START, end_ms=END, opening_aud="50.00",
                                   closing_aud=closing, net_aud=net, return_pct=pct)]
    assert report["ticks"] == 2 and report["max_interval_ms"] == END - START
    assert report["coverage"] == "synthetic_sample_times_only"


def test_pre_fill_peak_and_post_fill_low_count_even_when_the_next_tick_recovers():
    rows = journal((START, "50"), (START + 500, "51", "filled", "50.9"), (END, "52"))
    assert score(rows)["max_drawdown_pct"] == "0.196078431373"
    assert score(rows)["loss_days"] == 0


def test_a_short_window_does_not_create_a_daily_observation():
    report = score(journal((START, "50"), (START + 1000, "49.50")), end=START + 1000)
    assert report["complete"] and report["return_pct"] == "-1.000000000000"
    assert report["days"] == [] and report["loss_days"] is None


def assert_withheld(report, reason):
    assert not report["complete"] and reason in report["reasons"]
    assert report["days"] == []
    for field in ("net_aud", "return_pct", "max_drawdown_pct", "loss_days"):
        assert report[field] is None


@pytest.mark.parametrize("sample,phase,reason", [
    ((START + 500, None), "before", "unknown_equity"),
    ((START + 500, "51", "partial", None), "after", "awaiting_new_bid_depth"),
])
def test_a_recovered_mark_cannot_erase_a_gap(sample, phase, reason):
    report = score(journal((START, "50"), sample, (END, "51")))
    assert_withheld(report, "missing_mark")
    assert report["missing_marks"] == [dict(at_ms=START + 500, phase=phase, reason=reason)]
    assert report["last_equity_aud"] == "51"


def test_unpriced_inventory_is_neither_cash_nor_the_previous_mark():
    report = score(journal((START, "50"), (END, None)))
    assert_withheld(report, "missing_mark")
    assert report["last_equity_aud"] is None


def test_unknown_orders_block_comparison_even_when_all_cash():
    rows = journal((START, "50"), (END, "50"))
    rows[0][0]["evidence_errors"] = ["unknown_orders", "aud_disagreement"]
    report = score(rows)
    assert_withheld(report, "evidence_errors")
    assert report["evidence_error_ticks"] == 1


def test_one_millisecond_beyond_the_day_has_no_verified_rollover():
    report = score(journal((START, "50"), (END, "51"), (END + 1, "52")), end=END + 1)
    assert_withheld(report, "unverified_midnight")
    assert report["boundary_missing"]


def test_early_stop_keeps_observed_drawdown_without_a_completed_day():
    report = score(journal((START, "50"), (START + 500, "45")), "stopped")
    assert_withheld(report, "stopped")
    assert "incomplete_window" in report["reasons"]
    assert report["observed_max_drawdown_pct"] == "10.000000000000"
    assert report["last_ms"] == START + 500


@pytest.mark.parametrize("status", ["complete", "unresolved"])
def test_an_outstanding_reservation_blocks_scoring(status):
    rows = journal((START, "50"), (END, "50"))
    rows[-1][1]["pending"] = {"debit": "9.00"}
    assert_withheld(score(rows, status), "unresolved")


def test_bad_sequence_and_a_truncated_journal_cannot_pass():
    rows = journal((START, "50"), (START + 5, "50"), (END, "51"))
    assert_withheld(score(rows[:-1]), "incomplete_window")
    for bad in ([], rows[::2], rows[::-1], rows + rows):
        with pytest.raises(ValueError):
            score(bad)
