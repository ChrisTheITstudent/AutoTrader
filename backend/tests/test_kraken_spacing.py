"""Synthetic same-host clocks and verified Kraken messages. No network or database."""

import json
from decimal import Decimal
from zlib import crc32

import pytest
from test_kraken_comparison import T, journal, save, spacing_fixture
from test_review_quote_gaps import observed_gaps, paired_capture, poll, run

from app.market_data.aud_quote import MAX_AGE, AudQuote
from app.market_data.models import FeedError
from scripts.review_kraken_spacing import MS, Phase, Poll, review

BASE = T // MS


def probe(tmp_path, *, price=False):
    # A different size (or price) at 1.5 s is sampled out by the receipt filter.
    rows = list(journal())
    for row in rows[3:5]:
        data = row["evidence"]
        msg = json.loads(data["raw"])
        item = msg["data"][0]
        item["timestamp"] = "2027-01-15T08:00:01.500Z"
        if msg["channel"] == "ticker":
            msg["type"] = "update"
            item.update({"ask": 1.502} if price else {"bid_qty": 3})
            rows.insert(
                4,
                dict(
                    stage="frame",
                    recorded_ns=T + 1500 * MS,
                    evidence=dict(elapsed_ns=1500 * MS, raw=json.dumps(msg)),
                ),
            )
        else:
            if price:
                item["asks"][0]["price"] = 1.502
                item["checksum"] = crc32(b"15022151")
            else:
                item["bids"][0]["qty"] = 3
                item["checksum"] = crc32(b"15012153")
            data.update(elapsed_ns=1500 * MS, raw=json.dumps(msg))
            row["recorded_ns"] = T + 1500 * MS
    # Leave the latest checksum-verified book in place instead of the 16 s update.
    rows[7]["evidence"]["raw"] = json.dumps({"channel": "heartbeat"})
    rows[-1]["evidence"]["frames"] = len(rows) - 2
    return save(tmp_path, rows)


def unavailable(tmp_path, *, offset=0, early=False):
    polls = [poll(slot, "retry", retries=1) for slot in range(30)]
    for row in polls:
        aud = row["evidence"]["aud"]
        aud["observed_ms"] += offset
        row["recorded_ns"] = aud["observed_ms"] * MS - int(early)
        aud.update(quote_usable=False, quote_source=None, fresh=False, basis="unavailable")
        aud["book"].update(fresh=False, quote=None)
    polls[3]["evidence"]["aud"].update(basis="disagreement", conflict_key="veto")
    run(tmp_path, *polls)
    return tmp_path / "shadow.jsonl"


@pytest.mark.parametrize("price", [True, False])
def test_fixed_writes_use_newest_quote_and_separate_active_vetoes(tmp_path, price):
    result = review(unavailable(tmp_path), probe(tmp_path, price=price))
    assert result["observation_only"] and not result["market_passed"]
    assert result["venues"] == 1 and result["scheduled"] == 30
    assert [p["phase_ms"] for p in result["phases"]] == [0, 500, 1000, 1500]
    for p in result["phases"]:
        assert p["observed"] == p["active_unusable"] == 29
        assert p["active_vetoes"] == 1 and p["vetoed_matched_gain_slots"] == [3]
        assert p["unusable_matched_gain_slots"] == [2, 4, 5, 6, 7, 8]
        assert p["unusable_matched_loss_slots"] == []
        assert p["matched_prices_and_sizes"] == dict(first=0, fixed=7, gained=7, lost=0)
        # The 1.5 s arrival cannot appear on the 1.5 s permit. The 2 s permit
        # itself is invisible to the simultaneous collector read.
        delayed = int(p["phase_ms"] == 0)
        assert p["fixed_writes"] == 2 - delayed
        assert p["fresh"] == dict(first=7, fixed=8 - delayed, gained=1, lost=delayed)
    assert "bid" not in json.dumps(result)


def clock(phase, *times):
    return Phase(phase, [Poll(BASE + t, n, False, False) for n, t in enumerate(times)])


def advance(phase, c, ms):
    phase.drain(T, T + 60000 * MS, T + ms * MS, c)


def test_missed_write_permits_never_accumulate_and_aliases_do_not_extend_receipt():
    c, tick, base = spacing_fixture()
    p = clock(0, 2000, 2001, 4000, 4001, 16500, 16501)
    advance(p, c, 1500)
    c.frame(tick, base + 1500)
    advance(p, c, 3500)
    tick["data"][0]["bid"] = Decimal("1.5000")
    c.frame(tick, base + 3500)
    advance(p, c, 20000)
    assert p.writes == [T + 2000 * MS]
    assert p.fixed.received_ms == base + 1500
    assert p.report()["fresh"] == dict(first=4, fixed=4, lost=1, gained=1)


@pytest.mark.parametrize("field,value", [("ask", "1.502"), ("bid_qty", "8"), ("ask", "1.55")])
def test_dispute_or_wide_revokes_old_write_even_after_clean_update(field, value):
    c, tick, base = spacing_fixture()
    p = clock(500, 550, 800, 1800, 2600)
    advance(p, c, 600)
    change = tick["data"][0]
    change.update(timestamp="2027-01-15T08:00:00Z", **{field: Decimal(value)})
    c.frame(tick, base + 600)
    advance(p, c, 1000)
    change.update(timestamp="2027-01-15T08:00:01Z", ask=Decimal("1.501"), bid_qty=1)
    c.frame(tick, base + 1000)
    advance(p, c, 3000)
    assert p.report()["fresh"] == dict(
        first=3 if value == "1.55" else 1,
        fixed=2,
        gained=int(value != "1.55"),
        lost=int(value == "1.55"),
    )
    assert p.writes == [T + 500 * MS, T + 2500 * MS]


def test_future_event_is_not_written_early_and_stale_receipt_loses_credit():
    c, tick, base = spacing_fixture()
    p = clock(0, 2001, 4001, 16500, 16501)
    advance(p, c, 1500)
    tick["data"][0]["timestamp"] = "2027-01-15T08:00:03Z"
    c.frame(tick, base + 1500)
    advance(p, c, 18000)
    assert p.writes == [T + 4000 * MS]
    assert [s.freshness for s in p.samples] == ["lost", "both", "gained", "neither"]


def test_age_fresh_ambiguity_is_not_expiry_or_coverage(tmp_path):
    result = review(unavailable(tmp_path), paired_capture(tmp_path, variant="ambiguous"))
    # The first poll precedes the correction. Only the next seven readings
    # are still within both age limits at that same disputed timestamp.
    assert result["first_arrival_diagnostics"] == dict(
        raw_age_fresh=8,
        age_fresh_suppressed_by_conflict=7,
        suppressed_at_latest_disputed_stamp=7,
        suppressed_before_latest_disputed_stamp=0,
        expired=21,
        absent=0,
        outside_cutoff=0,
    )
    for phase in result["phases"]:
        assert phase["fresh"]["first"] == 1
        assert phase["matched_prices_and_sizes"]["first"] == 0


def test_separate_older_estimate_blocked_by_later_conflict_from_expiry():
    c, tick, base = spacing_fixture()
    p = clock(0, 1510, 1700, 15000, 15001)
    advance(p, c, 1500)
    c.frame(tick, base + 1500)
    advance(p, c, 1600)
    tick["data"][0]["bid_qty"] = 3
    c.frame(tick, base + 1600)
    advance(p, c, 16000)
    diagnostics = p.first_arrival_diagnostics()
    assert diagnostics["raw_age_fresh"] == 3
    assert diagnostics["age_fresh_suppressed_by_conflict"] == 2
    assert diagnostics["suppressed_before_latest_disputed_stamp"] == 2
    assert diagnostics["suppressed_at_latest_disputed_stamp"] == 0
    assert diagnostics["expired"] == 1
    assert p.report()["fresh"]["first"] == 1


def test_absent_and_future_ticker_do_not_enter_raw_age_fresh_count():
    c, _, base = spacing_fixture()
    p = clock(0, 100, 200, 300)
    c.spaced = None
    advance(p, c, 150)
    c.spaced = AudQuote(base + 300, base + 150, "1.5", "1.501", "1", "2")
    advance(p, c, 350)
    diagnostics = p.first_arrival_diagnostics()
    assert diagnostics["absent"] == diagnostics["outside_cutoff"] == 1
    assert diagnostics["raw_age_fresh"] == 1
    assert diagnostics["expired"] == diagnostics["age_fresh_suppressed_by_conflict"] == 0


@pytest.mark.parametrize("age", [MAX_AGE - 1999, MAX_AGE])
def test_expired_event_cannot_be_written_at_first_permit(age):
    c, _, base = spacing_fixture()
    c.ticker = AudQuote(base - age, base, "1.5", "1.501", "1", "2")
    p = clock(0, 2001)
    advance(p, c, 10000)
    assert not p.writes and p.fixed is None


@pytest.mark.parametrize("early", ["elapsed_ns", "recorded_ns", None])
def test_both_clocks_must_precede_fixed_write(tmp_path, early):
    rows = [json.loads(r) for r in paired_capture(tmp_path).read_text().splitlines()]
    tick = rows[3]
    tick["recorded_ns"] = T + 2000 * MS - (MS if early == "recorded_ns" else 0)
    tick["evidence"]["elapsed_ns"] = 2000 * MS - (MS if early == "elapsed_ns" else 0)
    result = review(unavailable(tmp_path), save(tmp_path, rows))
    zero = result["phases"][0]
    assert zero["matched_prices_and_sizes"] == dict(first=7, fixed=6, gained=0, lost=1)
    assert zero["unusable_matched_loss_slots"] == [2]
    assert result["phases"][1]["matched_prices_and_sizes"]["lost"] == 0


@pytest.mark.parametrize(
    "fault", ["partial", "bad_checksum", "shadow", "outside", "early", "skipped"]
)
def test_invalid_or_nonoverlapping_journal_has_no_result(tmp_path, fault):
    capture = paired_capture(tmp_path, variant=fault)
    shadow = unavailable(
        tmp_path, offset=60000 if fault == "outside" else 0, early=fault == "early"
    )
    if fault == "shadow":
        shadow.write_text("\n".join(shadow.read_text().splitlines()[:-1]) + "\n")
    elif fault == "skipped":
        shadow = observed_gaps(tmp_path)
    with pytest.raises((ValueError, FeedError)):
        review(shadow, capture)
