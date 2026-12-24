"""Synthetic simultaneous frame journal, without external connections."""

import asyncio
import json
from decimal import Decimal
from zlib import crc32

import pytest

from app.market_data.models import FeedError
from scripts import kraken_capture
from scripts.kraken_capture import BOOK, PAIR, SUBSCRIBE
from scripts.review_kraken import NS, review

T = 1_800_000_000 * NS


def frames():
    for params in [SUBSCRIBE, BOOK]:
        yield 0, {"method": "subscribe", "result": {**params, "symbol": PAIR}, "success": True}
    tick = dict(
        symbol=PAIR, timestamp="2027-01-15T08:00:00Z", bid=1.5, ask=1.501, bid_qty=1, ask_qty=2
    )
    yield 0, {"channel": "ticker", "type": "snapshot", "data": [tick]}
    book = dict(
        symbol=PAIR,
        timestamp=tick["timestamp"],
        bids=[dict(price=1.5, qty=1)],
        asks=[dict(price=1.501, qty=2)],
        checksum=crc32(b"15012151"),
    )
    yield 0, {"channel": "book", "type": "snapshot", "data": [book]}
    yield 10, {"channel": "heartbeat"}
    # The frame recorded exactly at second 16 cannot affect the preceding interval.
    yield (
        16,
        {
            "channel": "book",
            "type": "update",
            "data": [
                dict(
                    symbol=PAIR,
                    timestamp="2027-01-15T08:00:16Z",
                    bids=[dict(price=1.5, qty=3)],
                    checksum=crc32(b"15012153"),
                )
            ],
        },
    )
    for t in [20, 30, 40, 50]:
        yield t, {"channel": "heartbeat"}


def journal():
    yield dict(stage="start", recorded_ns=T - NS, evidence={"seconds": 60})
    items = list(frames())
    for t, msg in items:
        yield dict(
            stage="frame",
            recorded_ns=T + t * NS,
            evidence={"elapsed_ns": t * NS, "raw": json.dumps(msg)},
        )
    yield dict(
        stage="final",
        recorded_ns=T + 60 * NS,
        evidence={"elapsed_ns": 60 * NS, "frames": len(items)},
    )


def save(tmp_path, rows):
    path = tmp_path / "paired.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return path


def test_conservative_replay_and_expiration(tmp_path):
    result = review(save(tmp_path, journal()))
    assert result["outcomes"] == {"both_same_prices": 7, "neither": 16, "book_only": 7}
    assert result["polls"] == 30 and result["observation_only"]


@pytest.mark.parametrize("fault", ["partial", "count", "clock", "ack", "extra", "pause", "crc"])
def test_discard_bad_capture(tmp_path, fault):
    rows = list(journal())
    if fault == "partial":
        rows.pop()
    elif fault == "count":
        rows[-1]["evidence"]["frames"] += 1
    elif fault == "clock":
        rows[6]["evidence"]["elapsed_ns"] = 0
    elif fault == "ack":
        rows[1]["evidence"]["raw"] = rows[2]["evidence"]["raw"]
    elif fault == "extra":
        rows.append(rows[-1])
    elif fault == "pause":
        rows.pop(-2)
        rows[-1]["evidence"]["frames"] -= 1
    else:
        row = rows[4]["evidence"]
        msg = json.loads(row["raw"])
        msg["data"][0]["checksum"] += 1
        row["raw"] = json.dumps(msg)
    with pytest.raises((FeedError, ValueError)):
        review(save(tmp_path, rows))


def test_capture_offline_aborts_without_success(tmp_path, monkeypatch):
    subscriptions = []

    class Socket:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def send(self, raw):
            subscriptions.append(json.loads(raw)["params"])

        async def recv(self):
            return '{"channel":"status","data":[{"system":"offline","connection_id":123}]}'

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(kraken_capture, "connect", lambda *a, **kw: Socket())
    with pytest.raises(ValueError):
        asyncio.run(kraken_capture.capture(60))
    assert subscriptions == [{**params, "symbol": [PAIR]} for params in (SUBSCRIBE, BOOK)]
    [path] = tmp_path.glob("logs/kraken-shadow/*.jsonl")
    assert json.loads(path.read_text())["stage"] == "start"


@pytest.mark.parametrize("early_clock", ["recorded_ns", "elapsed_ns"])
def test_frame_must_precede_slot_on_both_clocks(tmp_path, early_clock):
    rows = list(journal())
    if early_clock == "recorded_ns":
        rows[6]["recorded_ns"] -= 500_000
    else:
        rows[6]["evidence"]["elapsed_ns"] -= 500_000
    assert review(save(tmp_path, rows))["outcomes"]["book_only"] == 7


def test_wide_ticker_invalidates_previous_quote_until_new_event():
    from scripts.review_kraken import Comparison

    c = Comparison()
    items = list(frames())
    for _, msg in items[:3]:
        c.frame(json.loads(json.dumps(msg), parse_float=Decimal), T // 1_000_000)
    msg = items[2][1]
    msg["type"] = "update"
    msg["data"][0].update(ask=1.55, timestamp="2027-01-15T08:00:01Z")
    c.frame(msg, T // 1_000_000 + 1000)
    assert c.ticker is None
    msg["data"][0].update(ask=1.501)
    c.frame(msg, T // 1_000_000 + 1000)
    assert c.ticker is None
    msg["data"][0].update(timestamp="2027-01-15T08:00:02Z")
    c.frame(msg, T // 1_000_000 + 2000)
    assert c.ticker is not None
    msg["data"][0].update(ask=1.49)
    with pytest.raises(FeedError):
        c.frame(msg, T // 1_000_000 + 2000)


def test_ordered_candidate_cannot_change_the_past_or_extend_freshness():
    from scripts.review_kraken import Comparison

    c = Comparison()
    items = list(frames())
    for _, msg in items[:4]:
        c.frame(json.loads(json.dumps(msg), parse_float=Decimal), T // 1_000_000)
    base = T // 1_000_000
    c.sample(base + 2000)
    correction = items[2][1]
    correction["type"] = "update"
    correction["data"][0]["ask"] = 1.502
    c.frame(correction, base + 3000)
    c.sample(base + 4000)
    # A later correction can make agreement worse, even in a coherent journal.
    assert c.samples == {"both_same_prices": 2}
    assert c.ordered_samples == {"both_same_prices": 1, "both_different_prices": 1}
    correction["data"][0]["ask"] = 1.501
    c.frame(correction, base + 5000)
    c.sample(base + 6000)
    assert c.ordered_samples["both_same_prices"] == 2
    assert c.conflict_groups == 1
    c.sample(base + 15001)
    assert c.ordered_samples["neither"] == c.samples["neither"] == 1
    assert c.ticker.received_ms == base


def test_ordered_candidate_cannot_refresh_on_a_future_event():
    from scripts.review_kraken import Comparison

    c = Comparison()
    base = T // 1_000_000
    items = list(frames())
    c.frame(items[0][1], base)
    tick = items[2][1]
    tick["data"][0]["timestamp"] = "2027-01-15T08:00:05Z"
    c.frame(tick, base)
    c.sample(base + 4000)
    tick["type"] = "update"
    tick["data"][0]["ask"] = 1.502
    c.frame(tick, base + 5000)
    c.sample(base + 8000)
    c.sample(base + 16000)
    assert c.ordered_samples == c.samples == {"neither": 2, "ticker_only": 1}


def test_receipt_clock_drift_cannot_hide_monotonic_timeout(tmp_path):
    rows = list(journal())
    rows[7]["recorded_ns"] = T + 28 * NS
    rows[7]["evidence"]["elapsed_ns"] = 28 * NS + 1
    with pytest.raises(ValueError):
        review(save(tmp_path, rows))


def spacing_fixture():
    from scripts.review_kraken import Comparison

    c = Comparison()
    items = list(frames())
    for _, msg in items[:4]:
        c.frame(json.loads(json.dumps(msg), parse_float=Decimal), T // 1_000_000)
    tick = json.loads(json.dumps(items[2][1]), parse_float=Decimal)
    tick["type"] = "update"
    tick["data"][0]["timestamp"] = "2027-01-15T08:00:01.500Z"
    return c, tick, T // 1_000_000


def test_receipt_spacing_separates_skipped_frames_from_missed_polls():
    c, tick, base = spacing_fixture()
    c.frame(tick, base + 1500)
    assert c.sampled_out == 1
    c.sample(base + 15000)
    c.sample(base + 15001)
    c.sample(base + 16501)
    assert c.spacing == {"both": 1, "unspaced_only": 1, "neither": 1}
    assert c.additional == {"book_absent": 1}
    c, tick, base = spacing_fixture()
    c.frame(tick, base + 2000)
    c.sample(base + 16000)
    assert c.sampled_out == 0 and c.spacing == {"both": 1}


def test_repeated_size_corrections_do_not_grant_age_or_change_prior_samples():
    c, tick, base = spacing_fixture()
    c.frame(tick, base + 1500)
    c.sample(base + 15001)
    for size in (3, 4, 1):
        tick["data"][0]["bid_qty"] = size
        c.frame(tick, base + 15002)
    c.sample(base + 15500)
    assert c.size_conflicts == 1 and c.conflict_groups == 0
    assert c.additional == {"book_absent": 1, "ambiguous_stamp": 1}
    c.sample(base + 16501)
    assert c.spacing["neither"] == 1


@pytest.mark.parametrize(
    ("bid", "qty", "expected"),
    [("1.5", "1", "same_prices_and_sizes"), ("1.5", "3", "size_differs"),
     ("1.499", "1", "price_differs")],
)
def test_spacing_evidence_compares_both_prices_and_sizes(bid, qty, expected):
    from app.market_data.aud_quote import AudQuote

    c, tick, base = spacing_fixture()
    c.frame(tick, base + 1500)
    c.book.quote = AudQuote(base + 1500, base + 1500, bid, "1.501", qty, "2")
    c.sample(base + 16000)
    assert c.additional == {expected: 1}
    tick["data"][0]["timestamp"] = "2027-01-15T08:00:16Z"
    tick["data"][0]["ask"] = Decimal("1.55")
    c.frame(tick, base + 16001)
    c.sample(base + 16002)
    assert c.spacing["neither"] == 1 and c.spaced is None


def test_future_dated_event_does_not_invalidate_measured_spacing_totals():
    c, tick, base = spacing_fixture()
    tick["data"][0]["timestamp"] = "2027-01-15T08:00:04Z"
    c.frame(tick, base + 1500)
    c.sample(base + 2000)
    assert c.spacing == {"spaced_only": 1}
    assert not c.additional
