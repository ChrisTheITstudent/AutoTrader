"""Check the independent arithmetic, clocks and offline boundary of the M5 example."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

from app.influences import evaluate
from scripts import influence_demo
from scripts.influence_demo import START, SYMBOLS, example


def test_delayed_trade_and_age_boundaries():
    segments, times = example()
    rows = json.loads(evaluate(segments, times, source="synthetic"))["rows"]
    results = {(r["symbol"], r["at_ms"] - START, r["key"]): r for r in rows}
    assert len(rows) == len(results) == 144
    for symbol, midpoint, final in (("BTCUSDT", "100", "101"), ("ETHUSDT", "200", "199")):
        for offset in (999, 1000):
            assert results[symbol, offset, "last_price"]["value"] == midpoint
            assert results[symbol, offset, "volume_3"]["value"] is None
        assert results[symbol, 1001, "last_price"]["value"] == final
        for offset in (14_999, 15_000):
            assert results[symbol, offset, "mid_price"]["value"] == midpoint
            assert results[symbol, offset, "volume_3"]["value"] == "4"
        # At +15001 the book and first trade expire independently of the third trade.
        assert results[symbol, 15_001, "mid_price"]["value"] is None
        assert results[symbol, 15_001, "volume_3"]["value"] is None
        assert results[symbol, 15_001, "last_price"]["value"] == final
    for (_, offset, _), row in results.items():
        if offset in (0, 15_601):
            assert row["value"] is None and row["reason"]

    # At +1001 the book is 99/101 or 199/201. Aggressor sizes are +2, -1, +1
    # for BTC and the opposite for ETH. Trade identifiers overlap across symbols.
    for key, values in {
        "mid_price": ("100", "200"), "spread_bps": ("200", "100"),
        "book_imbalance": ("0.5", "-0.5"), "bid_depth_5": ("7", "5"),
        "book_delay_ms": ("50", "50"), "return_bps": ("100", "-50"),
        "volume_3": ("4", "4"), "flow_3": ("0.5", "-0.5"),
    }.items():
        assert tuple(results[s, 1001, key]["value"] for s in SYMBOLS) == values


def test_reproducible_cli_without_network_or_persistent_database():
    code = """
import runpy, sys
def offline(event, args):
    if event in ("socket.connect", "socket.getaddrinfo", "socket.sendto"):
        raise AssertionError("network operation")
    if event == "sqlite3.connect" and args[0] != ":memory:":
        raise AssertionError("persistent database")
sys.addaudithook(offline)
runpy.run_module("scripts.influence_demo", run_name="__main__")
assert not {"app.main", "app.risk", "app.paper"}.intersection(sys.modules)
"""
    backend = Path(__file__).resolve().parents[1]

    def run():
        return subprocess.check_output(
            [sys.executable, "-B", "-c", code], cwd=backend, timeout=30,
        )

    first = run()
    assert first == run()
    output = json.loads(first)
    assert output["scope"] == "m5_synthetic_offline" and output["verified"] is True
    assert output["measurements"] == 144 and output["available"] == 86
    assert output["third_trade_received_offset_ms"] == 1000
    assert output["report_sha256"] == hashlib.sha256(
        evaluate(*example(), source="synthetic")
    ).hexdigest()
    rows = output["last_price_usdt"]["BTCUSDT"]
    assert [r["offset_ms"] for r in rows] == [0, 999, 1000, 1001, 15_601]
    assert [r["value"] for r in rows] == [None, "100", "100", "101", None]


def test_no_success_summary_when_replay_diverges(monkeypatch, capsys):
    segments, times = example()
    inputs = iter(((segments, times), (segments, times[:-1])))
    monkeypatch.setattr(influence_demo, "example", lambda: next(inputs))
    with pytest.raises(ValueError):
        influence_demo.main()
    assert not capsys.readouterr().out
