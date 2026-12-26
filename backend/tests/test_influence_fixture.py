"""Check the invented events independently of the sampling and recovery reports."""

from dataclasses import FrozenInstanceError

import pytest

from app.influences.fixture import GAP_AT, SECONDS, START, Scenario, segments
from app.market_data import archive


def test_complete_tape_has_the_expected_clocks_and_source_identities():
    assert (START + 60_000) % 3_600_000 == 0
    assert (SECONDS, GAP_AT) == (120, 30)
    raw = segments(Scenario(0))
    assert raw == segments(Scenario(0, "trade", "BTCUSDT"))
    assert type(raw) is tuple
    for part, symbol in zip(raw, ("BTCUSDT", "ETHUSDT"), strict=True):
        assert type(part) is bytes
        info = archive.inspect(part)
        assert info["symbol"] == symbol
        assert (info["start_ms"], info["end_ms"]) == (START, START + 120_001)
        assert info["events"] == 240
        rows = list(archive.replay(part))
        for i, (trade, book) in enumerate(zip(rows[::2], rows[1::2], strict=True)):
            at = START + i * 1000
            assert (trade["kind"], book["kind"]) == ("trade", "depth")
            t, b = trade["data"], book["data"]
            assert t["symbol"] == b["symbol"] == symbol
            assert t["trade_id"] == t["first_id"] == t["last_id"] == b["update_id"] == i
            assert t["trade_ms"] == t["event_ms"] == b["event_ms"] == at
            assert t["received_ms"] == trade["available_ms"] == at + 10
            assert b["received_ms"] == at + 20
            assert b["sampled_ms"] == book["available_ms"] == at + 50
            assert len(b["bids"]) == len(b["asks"]) == 5
        for field in ("price", "quantity", "buyer_maker"):
            assert len({r["data"][field] for r in rows[::2]}) > 1
        for side in ("bids", "asks"):
            assert len({tuple(r["data"][side][0]) for r in rows[1::2]}) > 1


@pytest.mark.parametrize("duration,stream,symbol", [
    (1, "trade", "BTCUSDT"), (15, "depth", "both"), (30, "both", "both"),
    (89, "both", "ETHUSDT"), (90, "depth", "BTCUSDT"), (90, "both", "both"),
])
def test_gap_drops_only_the_targeted_events_without_rewriting_survivors(duration, stream, symbol):
    case = Scenario(duration, stream, symbol)
    raw = segments(case)
    assert raw == segments(case)
    for full, partial in zip(segments(Scenario(0)), raw, strict=True):
        expected = []
        for event in archive.replay(full):
            name, kind = event["data"]["symbol"], event["kind"]
            i = (event["data"]["event_ms"] - START) // 1000
            omitted = (
                stream in ("both", kind) and symbol in ("both", name) and 30 <= i < 30 + duration
            )
            assert case.omitted(name, kind, i) is omitted
            if not omitted:
                expected.append(event)
        assert list(archive.replay(partial)) == expected


def test_scenario_is_frozen_and_rejects_invalid_inputs():
    case = Scenario()
    assert case == Scenario(30, "both", "both")
    with pytest.raises(FrozenInstanceError):
        case.stream = "trade"
    for bad in (-1, 91, True, False, 1.0, "30", None):
        with pytest.raises(ValueError):
            Scenario(bad)
    for bad in ("trades", "ETHUSDT", "", [], None):
        with pytest.raises(ValueError):
            Scenario(stream=bad)
    for bad in ("ethusdt", "trade", "", [], None):
        with pytest.raises(ValueError):
            Scenario(symbol=bad)
    for args in (("both", "trade", 30), ("BTCUSDT", "both", 30), ("ETHUSDT", "depth", True),
                 ("BTCUSDT", "depth", -1), ("BTCUSDT", "trade", 120)):
        with pytest.raises(ValueError):
            case.omitted(*args)
    with pytest.raises(ValueError):
        segments({"gap_seconds": 30})
