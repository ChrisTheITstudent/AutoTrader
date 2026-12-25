"""Replay only synthetic status snapshots. No provider or database activity."""

import json

import pytest

from app.market_data.aud_venues import IR, PAIR, VENUES
from app.market_data.models import FeedError
from scripts.liquidity_shadow import PRIMARY
from scripts.review_quote_gaps import review


def poll(slot, state="fresh", *, retries=0, published=1, sampled=0, heartbeat=None):
    now = 1800000000000 + slot * 2000
    quote = dict(event_ms=now, received_ms=now, bid="1.50", ask="1.501", bid_qty="10", ask_qty="5")
    fresh = state == "fresh"
    raw = quote.copy()
    if state == "stale":
        raw.update(event_ms=now - 15001, received_ms=now - 15001)
    elif not fresh:
        raw = None
    frames = dict(
        heartbeat=slot if heartbeat is None else heartbeat,
        ack=1,
        published=published,
        sampled_out=sampled,
    )
    aud = dict(
        observed_ms=now,
        source=PRIMARY,
        pair=PAIR,
        basis="quote_midpoint",
        fresh=True,
        max_quote_age_ms=15000,
        quote=raw,
        quote_fresh=fresh,
        quote_state="observing" if raw else state,
        quote_source=PRIMARY if fresh else IR,
        quote_usable=True,
        book=dict(source=IR, quote=quote, state="observing", fresh=True),
        quote_diagnostics=dict(
            phase="backoff" if state == "retry" else "receiving",
            frames=frames,
            skipped_fresh=bool(sampled and state == "stale"),
        ),
        quote_recovery={"retries": retries},
        venues=[dict(source=v, fresh=False) for v in VENUES],
        trade_fresh=False,
        symbols=[],
    )
    return {"stage": "poll", "evidence": {"slot": slot, "trade": False, "aud": aud}}


def run(tmp_path, *polls, complete=True, seconds=60):
    rows = [{"stage": "start", "evidence": {"seconds": seconds}}, *polls]
    if complete:
        rows.append(
            {
                "stage": "final",
                "evidence": {"polls": len(polls), "trade": 0, "market_passed": False},
            }
        )
    path = tmp_path / "shadow.jsonl"
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    return review(path)


def test_expiry_activity_and_return_do_not_change_actual_eligibility(tmp_path):
    event = poll(2, "stale")
    event["evidence"]["aud"]["quote"]["received_ms"] += 1
    receipt = poll(3, "stale", sampled=1)
    receipt["evidence"]["aud"]["quote"]["event_ms"] += 1
    report = run(
        tmp_path, poll(0), poll(1, "stale"), event, receipt, poll(4, published=2, sampled=1)
    )
    assert report["observation_only"] and not report["market_passed"]
    assert report["quote_evidence"]["fresh"] == 2
    assert report["quote_evidence"]["backup_selected"] == 3
    assert report["stale_expiry_at_read"] == {"both": 1, "event_only": 1, "receipt_only": 1}
    assert report["stale_frame_activity"] == {
        "heartbeat_without_quote_progress": 2,
        "quote_progress": 1,
    }
    assert report["gaps"] == [
        dict(
            first_slot=1,
            last_slot=3,
            states=["stale"],
            sampled_out_fresh_polls=1,
            ending="same_subscription",
        )
    ]
    assert "bid" not in json.dumps(report)


def test_retry_and_delayed_snapshot_observed_separately(tmp_path):
    # One earlier connection failed before any subscription acknowledgement.
    wait = poll(3, "awaiting_update", retries=2)
    returned = poll(4, retries=2, published=2)
    for row in (wait, returned):
        row["evidence"]["aud"]["quote_diagnostics"]["frames"]["ack"] = 2
    report = run(
        tmp_path,
        poll(0, retries=1),
        poll(1, "stale", retries=1),
        poll(2, "retry", retries=2),
        wait,
        returned,
    )
    assert report["endings"] == {"retry_observed": 1}
    assert report["gaps"][0]["states"] == ["stale", "retry", "awaiting_update"]
    assert report["miss_phases"]["retry"] == {"backoff": 1}


def test_missing_slots_break_gap_and_prevent_heartbeat_credit(tmp_path):
    report = run(tmp_path, poll(0), poll(1, "stale"), poll(3, "stale"), poll(4), poll(29, "stale"))
    assert report["missing_slots"] == 25
    assert report["endings"] == {"missing_slot": 1, "unknown_start": 1, "open_at_end": 1}
    assert report["stale_frame_activity"]["unknown"] == 2


def test_older_capture_has_unknown_heartbeat_and_sampling(tmp_path):
    rows = [poll(0), poll(1, "stale"), poll(2)]
    for row in rows:
        del row["evidence"]["aud"]["quote_diagnostics"]
    result = run(tmp_path, *rows)
    assert result["endings"] == {"no_retry_observed": 1}
    assert result["stale_frame_activity"] == {"unknown": 1}
    assert result["gaps"][0]["sampled_out_fresh_polls"] is None


@pytest.mark.parametrize(
    "change",
    [
        {"pair": "BTCUSDT"},
        {"source": IR},
        {"quote_source": PRIMARY},
        {"max_quote_age_ms": 15001},
        {"quote_recovery": {"retries": True}},
        {"quote_diagnostics": {"phase": "unrecognised", "skipped_fresh": False}},
        {
            "quote_diagnostics": {
                "phase": "receiving",
                "skipped_fresh": False,
                "frames": {"ack": -1},
            }
        },
    ],
)
def test_reject_invalid_evidence(tmp_path, change):
    row = poll(1, "stale")
    row["evidence"]["aud"].update(change)
    with pytest.raises((ValueError, FeedError)):
        run(tmp_path, poll(0), row)


def test_reject_reversed_counters_or_interrupted_capture(tmp_path):
    with pytest.raises(ValueError):
        run(tmp_path, poll(0, heartbeat=2), poll(1, "stale"))
    with pytest.raises(ValueError):
        run(tmp_path, poll(0), complete=False)


def test_claimed_return_requires_publication_and_retry_needs_new_ack(tmp_path):
    with pytest.raises(ValueError):
        run(tmp_path, poll(0), poll(1, "stale"), poll(2))
    with pytest.raises(ValueError):
        run(tmp_path, poll(0), poll(1, "retry", retries=1), poll(2, retries=1, published=2))


def paired_capture(tmp_path, *, variant="", start=1_800_000_000_000_000_000):
    from zlib import crc32

    from scripts.kraken_capture import BOOK, PAIR, SUBSCRIBE

    rows = [dict(stage="start", recorded_ns=start - 1, evidence={"seconds": 60})]

    def frame(ms, msg, wall=None):
        rows.append(
            dict(
                stage="frame",
                recorded_ns=start + (ms if wall is None else wall) * 1_000_000,
                evidence=dict(elapsed_ns=ms * 1_000_000, raw=json.dumps(msg)),
            )
        )

    for sub in [SUBSCRIBE, BOOK]:
        frame(0, dict(method="subscribe", result={**sub, "symbol": PAIR}, success=True))
    tick = dict(
        symbol=PAIR, timestamp="2027-01-15T08:00:02Z", bid=1.5, ask=1.501, bid_qty=1, ask_qty=2
    )
    frame(1800, dict(channel="ticker", type="snapshot", data=[tick]))
    book = dict(
        symbol=PAIR,
        timestamp=tick["timestamp"],
        bids=[dict(price=1.5, qty=1)],
        asks=[dict(price=1.501, qty=2)],
        checksum=crc32(b"15012151") + int(variant == "bad_checksum"),
    )
    # One clock can appear early. Both must precede the cutoff.
    frame(
        1800 if variant == "early_elapsed" else 2000,
        dict(channel="book", type="snapshot", data=[book]),
        1800 if variant == "early_wall" else 2000,
    )
    if variant == "ambiguous":
        frame(2300, dict(channel="ticker", type="update", data=[dict(tick, bid_qty=3)]))
    for second in [10, 20, 30, 40, 50]:
        frame(second * 1000, dict(channel="heartbeat"))
    if variant != "partial":
        rows.append(
            dict(
                stage="final",
                recorded_ns=start + 60_000_000_000,
                evidence={"frames": len(rows) - 1, "elapsed_ns": 60_000_000_000},
            )
        )
    path = tmp_path / "capture.jsonl"
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    return path


def observed_gaps(tmp_path, *, early=False):
    polls = [poll(slot, "retry", retries=1) for slot in (1, 2, 8, 9)]
    for row in polls:
        row["recorded_ns"] = row["evidence"]["aud"]["observed_ms"] * 1_000_000 - int(early)
    run(tmp_path, *polls)
    return tmp_path / "shadow.jsonl"


@pytest.mark.parametrize("variant", ["early_elapsed", "early_wall", ""])
def test_same_host_probe_never_credits_a_frame_on_the_boundary(tmp_path, variant):
    from scripts.review_kraken_overlap import review as overlap

    result = overlap(observed_gaps(tmp_path), paired_capture(tmp_path, variant=variant))
    assert result["observation_only"] and result["venues"] == 1 and not result["market_passed"]
    assert [w["guard_ms"] for w in result["windows"]] == [0, 250, 1000]
    for window in result["windows"]:
        assert window["availability"] == {"neither": 2, "probe_only": 2}
        assert window["probe_only_slots"] == [2, 8]
        assert window["probe_only_states"] == {"retry": 2}
        assert window["probe_only_phases"] == {"backoff": 2}
        assert window["observed"] == 4  # No credit for unobserved slots.
    assert "bid" not in json.dumps(result)


def test_ambiguous_size_and_expired_quotes_do_not_count(tmp_path):
    from scripts.review_kraken_overlap import review as overlap

    result = overlap(observed_gaps(tmp_path), paired_capture(tmp_path, variant="ambiguous"))
    for window in result["windows"]:
        assert window["probe_only_slots"] == []
        assert window["probe_status"] == {"missing": 2, "ambiguous": 2}


@pytest.mark.parametrize("fault", ["bad_checksum", "partial", "early", "no_overlap"])
def test_overlap_rejects_untrustworthy_or_disjoint_logs(tmp_path, fault):
    from scripts.review_kraken_overlap import review as overlap

    start = 1_800_000_000_000_000_000 + (100_000_000_000 if fault == "no_overlap" else 0)
    with pytest.raises((ValueError, FeedError)):
        overlap(
            observed_gaps(tmp_path, early=fault == "early"),
            paired_capture(tmp_path, variant=fault, start=start),
        )


@pytest.mark.parametrize("finish_offset_ms", [-500, -200])
def test_guarded_overlap_stops_at_earlier_wall_end(tmp_path, finish_offset_ms):
    from scripts.review_kraken_overlap import review as overlap

    capture = paired_capture(tmp_path)
    rows = [json.loads(r) for r in capture.read_text().splitlines()]
    end = rows[-1]["recorded_ns"] + finish_offset_ms * 1_000_000
    rows[-1]["recorded_ns"] = end
    # A guarded lookback can make the evaluation run before the end is known.
    rows.insert(-1, json.loads(json.dumps(rows[-2])))
    rows[-1]["evidence"]["frames"] += 1
    rows[-2]["recorded_ns"] = end - 20_000_000
    rows[-2]["evidence"]["elapsed_ns"] = 59_800_000_000
    capture.write_text("".join(json.dumps(r) + "\n" for r in rows))
    first, outside = poll(1, "retry"), poll(29, "retry")
    outside["evidence"]["aud"]["observed_ms"] = 1_800_000_059_800
    for item in [first, outside]:
        item["recorded_ns"] = item["evidence"]["aud"]["observed_ms"] * 1_000_000
    run(tmp_path, first, outside)
    result = overlap(tmp_path / "shadow.jsonl", capture)
    assert all(w["observed"] == 1 for w in result["windows"])
    run(tmp_path, outside)
    with pytest.raises(ValueError):
        overlap(tmp_path / "shadow.jsonl", capture)


def test_guard_checks_exchange_clock_and_poll_age():
    from types import SimpleNamespace

    from app.market_data.aud_quote import AudQuote
    from scripts.review_kraken_overlap import matching_pair

    quote = AudQuote(10_100, 10_000, "1.5", "1.501", "2", "1")
    data = SimpleNamespace(
        ticker=quote, book=SimpleNamespace(quote=quote), changed_size=False, changed_at_event=False
    )
    assert matching_pair(data, 10_500, 10_000) == "missing"
    assert matching_pair(data, 10_500, 10_250) == "matched"
    assert matching_pair(data, 25_001, 24_001) == "missing"


def test_reported_fresh_price_expired_by_read_time_gets_no_overlap_credit(tmp_path):
    from scripts.review_kraken_overlap import review as overlap

    sample = poll(2)
    aud = sample["evidence"]["aud"]
    aud["quote"]["event_ms"] -= 90_000
    aud["quote"]["received_ms"] -= 90_000
    sample["recorded_ns"] = aud["observed_ms"] * 1_000_000
    run(tmp_path, sample)
    result = overlap(tmp_path / "shadow.jsonl", paired_capture(tmp_path))
    for window in result["windows"]:
        assert window["availability"] == {"active_expired_at_read": 1}
        assert window["probe_only_slots"] == []


def test_active_only_probe_reasons_are_as_of_the_guard_and_keep_vetoes(tmp_path):
    from scripts.review_kraken_overlap import review as overlap

    rows = [poll(slot) for slot in (1, 2, 3, 9)]
    for row in rows:
        aud = row["evidence"]["aud"]
        row["recorded_ns"] = aud["observed_ms"] * 1_000_000
        aud["quote"]["event_ms"] -= 300
        aud["quote"]["received_ms"] -= 250
    rows[1]["evidence"]["aud"].update(basis="disagreement", quote_usable=False, quote_source=None)
    run(tmp_path, *rows)
    report = overlap(tmp_path / "shadow.jsonl", paired_capture(tmp_path, variant="ambiguous"))
    unguarded, short, long = report["windows"]
    for window in report["windows"]:
        assert window["availability"] == {"active_only": 4}
        assert window["active_only_slots"] == [1, 2, 3, 9]
        assert window["active_only_vetoes"] == 1
        assert window["active_only_reasons"]["same_ms_size"] == 2
        assert window["active_only_reasons"]["ticker_expired_book_expired"] == 1
    assert unguarded["active_only_reasons"]["ticker_fresh_book_absent"] == 1
    assert unguarded["active_only_outside_cutoff"] == 0
    for window in (short, long):
        assert window["active_only_reasons"]["ticker_absent_book_absent"] == 1
        assert window["active_only_outside_cutoff"] == 4
    assert "bid" not in json.dumps(report)


def test_future_active_event_gets_no_overlap_credit_even_within_feed_clock_tolerance(tmp_path):
    from scripts.review_kraken_overlap import review as overlap

    row = poll(2)
    aud = row["evidence"]["aud"]
    aud["quote"]["event_ms"] += 1
    row["recorded_ns"] = aud["observed_ms"] * 1_000_000
    run(tmp_path, row)
    result = overlap(tmp_path / "shadow.jsonl", paired_capture(tmp_path))
    for window in result["windows"]:
        assert window["availability"] == {"active_ahead_at_read": 1}
        assert window["probe_status"] == {"matched": 1}
        assert window["active_only_slots"] == window["probe_only_slots"] == []
        assert window["active_only_reasons"] == {}


@pytest.mark.parametrize(
    ("price", "size", "conflict", "expected"),
    [
        (True, True, True, ("ambiguous", "same_ms_price_and_size")),
        (True, False, True, ("ambiguous", "same_ms_price")),
        (True, True, False, ("different", "price_and_size_differ")),
        (False, True, False, ("different", "size_differs")),
        (True, False, False, ("different", "price_differs")),
    ],
)
def test_ambiguity_precedes_comparison_and_does_not_double_count(price, size, conflict, expected):
    from types import SimpleNamespace

    from app.market_data.aud_quote import AudQuote
    from scripts.review_kraken_overlap import inspect_pair

    tick = AudQuote(1000, 1050, "1.5", "1.501", "2", "1")
    book = AudQuote(1000, 1050, "1.5", "1.502" if price else "1.501", "3" if size else "2", "1")
    pair = SimpleNamespace(
        ticker=tick,
        book=SimpleNamespace(quote=book),
        changed_size=conflict and size,
        changed_at_event=conflict and price,
    )
    assert inspect_pair(pair, 2000, 1800) == expected
    assert inspect_pair(pair, 2000, 1050) == (
        "missing", "ticker_outside_cutoff_book_outside_cutoff"
    )


def simultaneous_miss(slot, *, error="nonadvancing_aud_book", age_ms=15000):
    row = poll(slot, "stale")
    aud = row["evidence"]["aud"]
    aud.update(quote_source=None, quote_usable=False, basis="unavailable", fresh=False)
    book = aud["book"]
    book.update(state="retry", error=error, fresh=False)
    if age_ms is None:
        book["quote"] = None
    else:
        for key in ("event_ms", "received_ms"):
            book["quote"][key] -= age_ms
    return row


def test_retained_backup_age_does_not_override_a_retry(tmp_path):
    result = run(
        tmp_path, simultaneous_miss(0), simultaneous_miss(1, age_ms=14000),
        simultaneous_miss(2, age_ms=15001), simultaneous_miss(3, error="ReadTimeout", age_ms=None),
    )
    assert result["quote_evidence"]["overlap"]["neither_fresh"] == 4
    assert result["quote_evidence"]["backup_selected"] == 0
    assert result["missing_slots"] == 26
    assert result["neither_fresh_details"] == [
        dict(kraken_state="stale", book_state="retry", book_error="ReadTimeout",
             retained_book_at_read="absent", polls=1),
        dict(kraken_state="stale", book_state="retry", book_error="nonadvancing_aud_book",
             retained_book_at_read="expired", polls=1),
        dict(kraken_state="stale", book_state="retry", book_error="nonadvancing_aud_book",
             retained_book_at_read="within_age_limits", polls=2),
    ]


def test_no_error_text_or_disagreement_only_rows_in_joint_misses(tmp_path):
    veto = poll(1)
    veto["evidence"]["aud"].update(
        basis="disagreement", quote_usable=False, quote_source=None, fresh=False
    )
    result = run(tmp_path, simultaneous_miss(0, error="private failure"), veto)
    assert result["quote_evidence"]["fresh_but_vetoed"] == 1
    assert result["neither_fresh_details"][0]["book_error"] == "other"
    assert sum(row["polls"] for row in result["neither_fresh_details"]) == 1
    assert "private" not in json.dumps(result)


def test_invalid_retained_book_receipt_is_rejected(tmp_path):
    with pytest.raises(ValueError):
        run(tmp_path, simultaneous_miss(0, age_ms=-1))


def test_age_at_read_checks_the_event_and_the_receipt(tmp_path):
    row = simultaneous_miss(0, error=None)
    row["evidence"]["aud"]["book"]["quote"]["event_ms"] -= 1
    item, = run(tmp_path, row)["neither_fresh_details"]
    assert item["retained_book_at_read"] == "expired"
    assert item["book_error"] == "none_recorded"


def test_invalid_backup_state_does_not_reach_report(tmp_path):
    row = simultaneous_miss(0)
    row["evidence"]["aud"]["book"]["state"] = "unknown"
    with pytest.raises(ValueError):
        run(tmp_path, row)


def test_observing_recent_backup_cannot_be_claimed_unavailable(tmp_path):
    row = simultaneous_miss(0, error=None)
    book = row["evidence"]["aud"]["book"]
    book["state"] = "observing"
    with pytest.raises(ValueError):
        run(tmp_path, row)
    book["quote"]["event_ms"] -= 1
    item, = run(tmp_path, row)["neither_fresh_details"]
    assert item["retained_book_at_read"] == "expired"
