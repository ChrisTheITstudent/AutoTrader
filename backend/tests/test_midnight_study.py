"""Cross-check both cuts against fixed outcomes and the unchanged point-only control."""

import json
from decimal import Decimal, localcontext
from itertools import product

import pytest

from app.backtest.design import BTC, DAY, ETH, START
from app.midnight.restart import recover
from app.midnight.study import review
from app.midnight.tape import CHANNELS, FIRST, LAST, PATHS, STEP, Plan, record
from scripts.midnight_demo import demo

# Independently checked cash plus conservative proceeds on each final bid.
CLOSES = {
    (BTC, False): ("50.04687459", "49.80807890"),
    (BTC, True): ("50.02879165", "49.79023494"),
    (ETH, False): ("49.86735417", "50.07556313"),
    (ETH, True): ("49.84945089", "50.05745149"),
}


def test_eight_matched_controls_do_not_get_reclassified() -> None:
    result = demo()
    assert result["initial_aud"] == "50.00" and result["qualification_credit"] is False
    cases = result["cases"]
    assert len(cases) == len({case["opening_journal"] for case in cases}) == 8
    assert len({case["transcript_tip"] for case in cases}) == 8
    for case in cases:
        plan = Plan(**case["plan"])
        control, shadow = case["point_control"], case["shadow"]
        assert control["return_pct"] is None and control["reason"] == "unverified_midnight"
        assert control["previous_mark"] == shadow["closes"][0]
        assert case["quantity"] == "0.060"
        assert case["cancelled"] == ("0.001" if plan.partial else "0.000")
        assert Decimal(case["realised_aud"]) == 0
        assert shadow["status"] == "verified" and not shadow["qualified"]
        assert shadow["closes"] == CLOSES[plan.asset, plan.stress]
        first, second = shadow["days"]
        assert (first["until_ms"], second["until_ms"]) == (FIRST, LAST)
        assert first["opening_aud"] == "50.00"
        assert first["closing_aud"] == second["opening_aud"] == control["previous_mark"]
        net = Decimal(second["closing_aud"]) - Decimal("50")
        assert net == Decimal(shadow["net_aud"])
        assert net == Decimal(first["net_aud"]) + Decimal(second["net_aud"])
        assert Decimal(shadow["return_pct"]) == net * 2
        for day in (first, second):
            expected = Decimal(day["net_aud"]) * 100 / Decimal(day["opening_aud"])
            assert day["return_pct"] == format(expected, ".12f")
    assert all(x["return_pct"] is None for x in result["refusals"].values())


@pytest.mark.parametrize("asset", (BTC, ETH))
@pytest.mark.parametrize("stress", (True, False))
def test_first_new_price_cannot_reprice_the_previous_close(asset: str, stress: bool) -> None:
    runs = []
    for path in ("ordinary", "reversal"):
        plan = Plan(asset, True, stress, path)
        rows = record(plan)
        # The sixth record is the first closed-before barrier. A reader of
        # this prefix has received no data from the next trading day.
        prefix = review(plan, rows[:6])
        assert prefix.status == "withheld" and prefix.days == () and prefix.net_aud is None
        assert prefix.closes == (CLOSES[asset, stress][0],)
        assert review(plan, rows[:5]).closes == ()
        full = review(plan, rows)
        assert full.days[0].closing_aud == prefix.closes[0]
        assert Decimal(full.peak_aud) >= Decimal(prefix.peak_aud)
        runs.append(full)
    assert runs[0].peak_aud != runs[1].peak_aud
    assert runs[0].days == runs[1].days


@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize("stress", (True, False))
def test_rollback_and_lost_reply_preserve_full_result(path: str, stress: bool) -> None:
    plan = Plan(ETH, True, stress, path)
    rows = record(plan)
    expected = review(plan, rows)
    assert expected.source == "synthetic" and expected.qualified is False
    assert expected.credited_trades == expected.credited_learning_days == 0
    assert expected.credited_paper_days == 0
    if path in ("ordinary", "reversal"):
        assert expected.status == "verified"
        assert len(expected.days) == 2
    else:
        assert expected.status == "withheld" and expected.days == ()
        assert expected.return_pct is expected.net_aud is None
        if path == "suspension":
            assert expected.suspended and expected.reason == "daily_suspension"
        else:
            assert expected.stop_reason == path and expected.reason == "terminal_stop"
            assert len(expected.closes) == 1
            if path == "drawdown":
                assert Decimal(expected.peak_aud) > 58
    for cut in (5, 6, 7, 10, 11):
        recovered = recover(rows, cut)
        assert review(plan, recovered) == expected
        assert review(plan, recovered[:cut]) == review(plan, rows[:cut])


def test_complete_synthetic_schedule_includes_each_slot_in_sequence() -> None:
    rows = record(Plan())
    cursor = START + 3000
    next_id = 7
    cuts = []
    for raw in rows[1:]:
        row = json.loads(raw)
        assert row["at"] == cursor
        if row["kind"] == "closed_before":
            assert row["through"] == dict.fromkeys(CHANNELS, next_id-1)
            cuts.append(cursor)
            continue
        # Expand the compact schedule independently. Each slot has an ordered
        # emission from all six sources, including both assets for a single lot.
        assert [f["channel"] for f in row["feeds"]] == list(CHANNELS)
        for phase, feed in enumerate(row["feeds"], 1):
            assert feed["phase"] == phase and feed["step_ms"] == 500
            assert feed["event_ms"] == feed["received_ms"] == cursor
            assert feed["first"] == next_id
            assert feed["last"] - next_id + 1 == feed["count"]
            assert feed["count"] == len(range(cursor, row["until"], 500))
        for stamp in range(cursor, row["until"], 500):
            assert stamp == START + (next_id - 1)*STEP
            next_id += 1
        cursor = row["until"]
    assert cuts == [START + DAY, START + 2 * DAY]
    assert next_id == 345601


def test_recovered_missing_barrier_gives_no_return_at_any_cut() -> None:
    plan = Plan()
    rows = record(plan)
    missing = (*rows[:5], *rows[6:])
    for i in range(1, len(missing)+1):
        result = review(plan, recover(missing, i))
        assert result.status == "withheld" and result.return_pct is None
        assert result.days == () and not result.qualified


def test_caller_decimal_precision_cannot_change_results() -> None:
    for asset, partial, stress in product((BTC, ETH), (True, False), (True, False)):
        plan = Plan(asset, partial, stress)
        reference = review(plan, record(plan))
        with localcontext() as ctx:
            ctx.prec = 6
            assert review(plan, record(plan)) == reference


@pytest.mark.parametrize("path", ("suspension", "drawdown", "emergency"))
def test_late_garbage_never_hides_an_earlier_suspension_peak_or_stop(path: str) -> None:
    plan = Plan(path=path)
    rows = record(plan)
    expected = review(plan, rows)
    assert expected.suspended or expected.stop_reason
    for garbage in ((b"",), (b"x"*16385,), (b"ignored",)*40):
        assert review(plan, rows[:-1] + garbage) == expected


def test_malformed_last_row_cannot_erase_verified_first_close() -> None:
    plan = Plan()
    rows = record(plan)
    refused = review(plan, (*rows[:-1], b""))
    assert refused.closes == (CLOSES[BTC, False][0],)
    assert refused.net_aud is None and refused.days == ()
