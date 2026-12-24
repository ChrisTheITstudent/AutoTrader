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


def run(tmp_path, *polls, complete=True):
    rows = [{"stage": "start", "evidence": {"seconds": 60}}, *polls]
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
