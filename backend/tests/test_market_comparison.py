"""M12 closed-world clock, provenance, gap and replay checks."""

import socket
from dataclasses import replace
from decimal import Decimal, localcontext
from pathlib import Path

import pytest

from app.markets.comparison import bundle, compare
from app.markets.evidence import MONDAY, in_session
from app.markets.example import example
from app.markets.models import CATALOGUE
from scripts.market_comparison import check

TAPE = example()
OPEN = TAPE[0]
PIN = "15f1196a517706bbaf2d154d49c9d55bae9e31765733b83bad48d1507c0cba1b"


def change(n, ident, **updates):
    sample = TAPE[n]
    assert any(b.key == ident for b in sample.books)
    changed = tuple(replace(b, **updates) if b.key == ident else b for b in sample.books)
    return TAPE[:n] + (replace(sample, books=changed),) + TAPE[n + 1 :]


def by_id(n, tape=TAPE):
    return {row["id"]: row for row in compare(tape)["frames"][n]["rows"]}


def test_exact_dashboard_and_no_network_or_generated_files(monkeypatch, tmp_path):
    def reject(*args, **kwargs):
        pytest.fail("network access")

    monkeypatch.setattr(socket, "socket", reject)
    monkeypatch.setattr(socket, "getaddrinfo", reject)
    monkeypatch.chdir(tmp_path)
    with localcontext() as ctx:
        ctx.prec = 3
        assert check() == {
            "status": "verified",
            "scope": "m12_synthetic_comparison",
            "frames": 7,
            "rows": 49,
            "initial_aud": "50.00",
            "orders": 0,
            "credit": 0,
            "sha256": PIN,
            "counts": {"limited": 6, "observed": 19, "gap": 9, "closed": 15},
        }
    assert not list(tmp_path.iterdir())


def test_changed_bundle_or_interrupted_write_rejected(monkeypatch):
    data = bundle(TAPE).encode("ascii")
    for text in (data[:-1], data + b" ", data.replace(b'"orders":0', b'"orders":1')):
        monkeypatch.setattr(Path, "read_bytes", lambda self, payload=text: payload)
        with pytest.raises(ValueError, match="mismatch"):
            check()
    monkeypatch.setattr(Path, "read_bytes", lambda self: data.replace(b"\n", b"\r\n"))
    assert check()["sha256"] == PIN


def test_stable_order_and_no_cross_market_aliases():
    categories = ["crypto", "us_equities", "asx", "etf", "forex", "commodities"]
    seen = set()
    for frame in compare(TAPE)["frames"]:
        assert list(dict.fromkeys(row["market"] for row in frame["rows"])) == categories
        assert len(set(r["id"] for r in frame["rows"])) == len(CATALOGUE)
        for row in frame["rows"]:
            priced = row["status"] in ("observed", "limited")
            assert priced == (row["pricing"] is not None)
            assert bool(row["reasons"]) == (row["status"] != "observed")
            if priced:
                seen.add(row["id"])
                p = row["pricing"]
                assert p["observedAt"] <= frame["at"]
                assert (p["fxAt"] is None) == (row["quote"] == "AUD")
                assert Decimal(p["entry"]) - Decimal(p["exit"]) == Decimal(p["cost"])
                assert Decimal(p["stress"]) >= Decimal(p["cost"]) >= Decimal(p["fees"])
    assert seen == {i.id for i in CATALOGUE}
    a, b = by_id(0)["au-share"], by_id(3)["us-share"]
    assert a["symbol"] == b["symbol"] and a["venue"] != b["venue"]
    assert a["lot"] == "1" and b["lot"] == "0.1"
    assert a["pricing"]["entry"] == "30.03000000"
    assert by_id(0)["fund"]["pricing"]["cost"] == "0.03998000"
    assert by_id(3)["coin-a"]["pricing"]["fxAsk"] == "1.4960"
    assert b["pricing"]["fxAsk"] == "1.5010"


def test_no_retroactive_prices_or_carry_when_evidence_recovers():
    interrupted = by_id(1)
    assert all(row["pricing"] is None for row in interrupted.values())
    assert interrupted["coin-a"]["reasons"] == ["Price missing"]
    assert interrupted["coin-b"]["reasons"] == ["Price stale"]
    assert interrupted["fund"]["reasons"] == ["Stressed exit below venue minimum"]
    assert interrupted["au-share"]["reasons"] == ["Insufficient market depth"]
    assert interrupted["metal"]["reasons"] == ["USD/AUD rate missing"]
    assert by_id(0)["coin-a"]["pricing"]["bid"] != by_id(2)["coin-a"]["pricing"]["bid"]
    delayed = by_id(4)
    assert {k for k, v in delayed.items() if v["status"] == "gap"} == {
        "us-share",
        "currency",
        "metal",
    }
    assert delayed["coin-a"]["status"] == "observed"
    assert by_id(5)["us-share"]["status"] == "closed"
    assert by_id(5)["currency"]["pricing"]
    assert {k for k, v in by_id(6).items() if v["pricing"]} == {"coin-a", "coin-b"}


def test_replay_immediately_after_interrupted_read_has_no_mutable_cursor():
    clean = bundle(TAPE)
    with pytest.raises(ValueError):
        compare(TAPE[:-1])
    with pytest.raises(ValueError):
        compare(TAPE[::-1])
    with pytest.raises(ValueError):
        compare((replace(OPEN, at=OPEN.at + 1), *TAPE[1:]))
    edited = compare(TAPE)
    edited["frames"][1]["rows"].clear()
    assert bundle(example()) == clean
    # A correction to unavailable evidence changes its fingerprint but no earlier prices.
    corrected = compare(change(4, "USD/AUD", bid=Decimal("1.4999")))
    original = compare(TAPE)
    assert corrected["frames"][:4] == original["frames"][:4]
    assert corrected["frames"][4]["rows"] == original["frames"][4]["rows"]
    assert corrected["frames"][4]["evidence"] != original["frames"][4]["evidence"]


@pytest.mark.parametrize(
    "key,updates",
    [
        ("coin-a", dict(source="SIM-2")),
        ("USD/AUD", dict(source="SIM-USDT")),
        ("coin-b", dict(seq=True)),
        ("coin-b", dict(event_ms=OPEN.at + 1)),
        ("fund", dict(bid=Decimal("1.005"))),
        ("fund", dict(bid=Decimal("10"))),
        ("USD/AUD", dict(ask=Decimal("1.4999"))),
        ("USD/AUD", dict(bid=Decimal("1.49876"))),
        ("coin-a", dict(ask_qty=Decimal("NaN"))),
        ("coin-b", dict(bid_qty=Decimal("1e-9"))),
        ("coin-a", dict(bid_qty=Decimal("-1"))),
        ("coin-b", dict(ask=15.99)),
        ("fund", dict(received_ms=0)),
        ("fund", dict(ask=Decimal("1e9"))),
        ("coin-a", dict(ask=Decimal("Infinity"))),
        ("coin-b", dict(ask=Decimal("0"))),
    ],
)
def test_invalid_data_refuses_entire_comparison(key, updates):
    with pytest.raises(ValueError):
        compare(change(0, key, **updates))


def test_duplicates_reordering_unsupported_symbol_and_missing_conversion():
    for key in ["coin-b", "AUD/USD", "BTCUSDT"]:
        with pytest.raises(ValueError):
            compare(change(0, "coin-a", **{"key": key}))
    for changes in [dict(seq=1), dict(event_ms=OPEN.at - 100)]:
        with pytest.raises(ValueError):
            compare(change(2, "coin-a", **changes))
    missing = replace(OPEN, books=tuple(b for b in OPEN.books if b.key != "USDT/AUD"))
    rows = by_id(0, (missing, *TAPE[1:]))
    assert rows["coin-a"]["reasons"] == ["USDT/AUD rate missing"]
    assert rows["currency"]["pricing"] and rows["coin-b"]["pricing"]


@pytest.mark.parametrize("venue,start,end", [("SIM-AU", 0, 6), ("SIM-US", 14, 21)])
def test_session_boundaries(venue, start, end):
    item = next(i for i in CATALOGUE if i.venue == venue)
    first, last = MONDAY + start * 3600000, MONDAY + end * 3600000
    assert not in_session(item, first - 1)
    assert in_session(item, first) and in_session(item, last - 1)
    assert not in_session(item, last) and not in_session(item, first + 5 * 86400000)


def test_receipt_age_and_skew_boundaries_are_inclusive():
    at = OPEN.at
    assert by_id(0, change(0, "coin-b", event_ms=at - 1000))["coin-b"]["pricing"]
    assert by_id(0, change(0, "coin-b", event_ms=at - 1001))["coin-b"]["pricing"] is None
    for leg in ("coin-a", "USDT/AUD"):
        assert by_id(0, change(0, leg, received_ms=at))["coin-a"]["pricing"]
        assert not by_id(0, change(0, leg, received_ms=at + 1))["coin-a"]["pricing"]
    assert by_id(0, change(0, "USD/AUD", event_ms=at - 350))["currency"]["pricing"]
    assert not by_id(0, change(0, "USD/AUD", event_ms=at - 351))["currency"]["pricing"]
    assert not by_id(0, change(0, "USD/AUD", event_ms=at - 1001))["currency"]["pricing"]
