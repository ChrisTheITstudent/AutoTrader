"""Check the synthetic clock and reconcile M4 against both original M2 archives."""

import json
import socket
from dataclasses import replace
from decimal import Context, localcontext

import pytest

from app.backtest.design import BASE, FX_TICK, instruments
from app.backtest.tape import Tick, build
from app.influences import evaluate
from app.market_data import archive
from app.paper.history import History
from app.risk.publications import PublishedEvidence, reconcile_published, scenario_pin

T = 1_800_000_000_000


def reconcile(segments, raw):
    options = dict(rules=instruments(), fx_tick=FX_TICK, costs=BASE, stop_ms=None)
    pin = scenario_pin(raw, list(segments), (), **options)
    return reconcile_published(
        PublishedEvidence(raw, pin), list(segments), History(list(segments)), (), **options,
    )


def test_repeatable_offline_clock_depth_gap_and_recovery(monkeypatch):
    def refuse(*args, **kwargs):
        pytest.fail("unexpected transport")

    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    ticks = (
        Tick(T, "99.99", "199.02", "0.061"),
        Tick(T + 500, depth=False),
        Tick(T + 1000, orders_known=False),
        Tick(T + 1500),
    )
    segments, raw = build(ticks)
    with localcontext(Context(prec=3)):
        assert build(ticks) == (segments, raw)
    assert len(segments) == 2
    data = json.loads(raw)
    assert data["source"] == "synthetic" and data["version"] == "provider-decisions-v2"
    frames = reconcile(segments, raw)
    assert tuple(f.at_ms for f in frames) == tuple(t.at_ms for t in ticks)
    assert [f.orders_known for f in frames] == [True, True, False, True]
    assert [f.sample_seq for f in frames] == [4, 8, 12, 16]
    for f in frames:
        assert f.trade_ref == f.sample_seq - 3 and f.quote_ref == f.sample_seq - 1
        assert f.qualified_until_ms == f.at_ms
        assert f.aligned_symbols == ("BTCUSDT", "ETHUSDT")
        assert set(f.reference_reasons.values()) == {"primary_only"}
    assert frames[1].references == {}
    assert {r.update_id for r in frames[2].references.values()} == {3}
    for segment, bid, ask in zip(segments, ["99.98", "199.01"], ["99.99", "199.02"], strict=True):
        rows = list(archive.replay(segment))
        books = [r["data"] for r in rows if r["kind"] == "depth"]
        assert [b["update_id"] for b in books] == [1, 3, 4]
        assert books[0]["asks"][0] == [ask, "0.061"] and books[0]["bids"][0] == [bid, "1"]
        assert len(books[0]["asks"]) == len(books[0]["bids"]) == 20
        assert sum(r["kind"] == "trade" for r in rows) == 4
    # Even with a fresh pin, a valid but different book cannot replace the one recorded.
    other, _ = build((replace(ticks[0], ask_qty="0.062"), *ticks[1:]))
    with pytest.raises(ValueError, match="invalid offline publication evidence"):
        reconcile(other, raw)


def test_partitioned_hours_cover_exactly_the_original_window():
    hour = 3_600_000
    ticks = tuple(Tick(T + n * hour) for n in range(25))
    segments, raw = build(ticks)
    assert len(segments) == 50
    assert len(reconcile(segments, raw)) == len(ticks)
    times = (T, T + hour, T + hour + 1, ticks[-1].at_ms)
    rows = json.loads(evaluate(segments, times, source="synthetic"))["rows"]
    for row in rows:
        if row["key"] == "mid_price":
            # At the segment boundary, the new book ties and the previous book is stale.
            expected = "99.995" if row["at_ms"] == T + hour + 1 else None
            assert row["value"] == expected


@pytest.mark.parametrize("change", [
    {"at_ms": False}, {"at_ms": -1}, {"at_ms": 4_102_444_800_000},
    {"btc": "19.00"}, {"btc": "100.001"}, {"btc": "NaN"}, {"eth": "Infinity"},
    {"eth": "1e6"}, {"eth": 100}, {"ask_qty": "0"}, {"ask_qty": "-1"},
    {"orders_known": 1}, {"depth": 0},
])
def test_invalid_ticks_fail_closed(change):
    with pytest.raises(ValueError):
        replace(Tick(T), **change)


@pytest.mark.parametrize("ticks", [
    (), [Tick(T)], (Tick(T), object()), (Tick(T), Tick(T)), (Tick(T + 1), Tick(T)),
    (Tick(T), Tick(T + 86_401_001)), tuple(Tick(T + i) for i in range(257)),
])
def test_invalid_timeline(ticks):
    with pytest.raises(ValueError, match="invalid synthetic timeline"):
        build(ticks)


def test_empty_archive_hour_never_generates_a_price():
    with pytest.raises(ValueError, match="No symbol observations"):
        build((Tick(T), Tick(T + 7_200_000)))
