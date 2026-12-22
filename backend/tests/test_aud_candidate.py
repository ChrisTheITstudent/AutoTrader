"""Independent observations must stay outside price selection."""

import pytest

from app.market_data.models import FeedError
from scripts.aud_candidate import latest_stamp
from scripts.aud_evidence import AudEvidence, age_reason

NOW = 1800000000000
ROW = dict(
    coin="USDT", market="USDT/AUD", rate="1.54", amount=2, solddate="2027-01-15T08:00:00.000Z"
)


def test_candidate_time_only():
    data = dict(status="ok", buyorders=[ROW], sellorders=[ROW])
    assert latest_stamp(data, NOW) == NOW
    assert latest_stamp(dict(data, buyorders=[], sellorders=[]), NOW) is None
    with pytest.raises(FeedError):
        latest_stamp(data, NOW - 1)


@pytest.mark.parametrize(
    "change",
    [
        {"market": "USDT/USD"},
        {"coin": "BTC"},
        {"rate": 0},
        {"amount": -1},
        {"solddate": None},
        {"solddate": "2026-12-22"},
    ],
)
def test_reject_bad_candidate(change):
    with pytest.raises(FeedError):
        latest_stamp(dict(status="ok", buyorders=[ROW], sellorders=[ROW | change]), NOW)


@pytest.mark.parametrize(
    "trade, receipt, reason",
    [
        (300000, 65000, "within_age"),
        (300001, 0, "event_old"),
        (80000, 65001, "receipt_old"),
        (300001, 65001, "both_old"),
        (-5001, 0, "clock_skew"),
    ],
)
def test_age_boundaries(trade, receipt, reason):
    assert age_reason(dict(trade_ms=NOW - trade, received_ms=NOW - receipt), NOW) == reason


def test_diagnostics_do_not_grant_eligibility():
    evidence = AudEvidence()
    aud = dict(
        observed_ms=NOW,
        rate=dict(trade_ms=NOW, received_ms=NOW),
        trade_state="retry",
        stream_state="retry",
        trade_fresh=False,
        basis="unavailable",
        venues=[dict(source="coinjar", fresh=False, state="retry")],
    )
    evidence.sample(aud, False, 0)
    result = evidence.report()
    assert result["gap_age_counts"] == {
        "kraken_spot": {"within_age": 1},
        "coinjar": {"no_record": 1},
    }
    assert result["gap_open"] and result["outcomes"] == {"impaired_feed_none_fresh": 1}
