"""Public trade study invariants. All fixtures are synthetic."""

import asyncio
import json
from dataclasses import asdict, replace
from types import SimpleNamespace

import pytest

from app.market_data.models import FeedError
from scripts import reference_shadow as capture_module
from scripts.reference_shadow import (
    PAIRS,
    SYMBOLS,
    VENUES,
    Latest,
    Trade,
    ack,
    gate_trade,
    verify_gate,
)
from scripts.review_reference_shadow import compare, recent, review

T = 1_800_000_000_000


def message():
    return {
        "channel": "spot.trades", "event": "update",
        "result": {
            "currency_pair": "ETH_USDT", "id": 100, "trade_mode": 0, "side": "buy",
            "amount": "0.25", "price": "1500", "stock": "ETH", "money": "USDT",
            "create_time_ms": str(T) + ".999999", "create_time": T // 1000,
        },
    }


def test_pair_and_subscription():
    meta = dict(id="ETH_USDT", base="ETH", quote="USDT", type="normal",
                trade_status="tradable", st_tag=False)
    verify_gate("ETH_USDT", meta)
    for change in ({"id": "BTC_USDT"}, {"quote": "USD"}, {"type": "swap"},
                   {"st_tag": 0}, {"trade_status": "untradable"}):
        with pytest.raises(ValueError):
            verify_gate("ETH_USDT", meta | change)
    response = dict(channel="spot.trades", event="subscribe", payload=list(PAIRS),
                    result={"status": "success"})
    ack(response)
    for change in ({"payload": ["ETH_USDT"]}, {"event": "update"}, {"error": {"code": 2}}):
        with pytest.raises(ValueError):
            ack(response | change)


@pytest.mark.parametrize("change", [
    {"create_time": T // 1000 + 1}, {"create_time_ms": float(T)},
    {"create_time_ms": str(T) + "e0"}, {"stock": "BTC"}, {"money": "USD"},
    {"currency_pair": "ETH_USD"}, {"id": True}, {"trade_mode": False},
    {"trade_mode": 1}, {"amount": "0"}, {"price": "0"}, {"side": "other"},
])
def test_parse_rejects_bad_instrument_time_and_identity(change):
    data = message()
    data["result"].update(change)
    with pytest.raises((ValueError, FeedError)):
        gate_trade(data, T)


def test_replay_preserves_first_receipt_and_age_boundaries():
    row = gate_trade(message(), T)
    assert row == Trade("gate", "ETHUSDT", 100, T, T, "1500")
    latest = Latest()
    latest.observe(row)
    latest.observe(replace(row, received_ms=T + 15001, price="1500.00"))
    assert list(latest.rows.values()) == [row]
    assert recent(row, T + 15000)
    assert not recent(row, T + 15001)
    assert recent(replace(row, trade_ms=T - 30000), T)
    assert not recent(replace(row, trade_ms=T - 30001), T)
    assert not recent(replace(row, trade_ms=T + 1), T)
    for change in ({"price": "1501"}, {"trade_ms": T + 1}, {"trade_id": 99},
                   {"trade_id": 101, "trade_ms": T - 1}):
        with pytest.raises(ValueError):
            latest.observe(replace(row, **change))


def record(stage, at, **values):
    return dict(stage=stage, recorded_ns=at * 1_000_000, evidence=values)


def capture():
    header = record("start", T, version=1, seconds=60, wall_ms=T)
    rows = [header]
    for slot in range(30):
        elapsed = 10_000 + slot * 2000
        now = T + elapsed
        trades = [asdict(Trade(venue, s, slot + 1, now, now, "100"))
                  for s in SYMBOLS for venue in VENUES]
        rows.append(record("sample", now, slot=slot, elapsed_ms=elapsed, at_ms=now, trades=trades))
    rows.append(record("complete", T + 70_000, slots=30, elapsed_ms=70_000, at_ms=T + 70_000))
    return rows


def test_simultaneous_support_and_vetoes(tmp_path):
    data = capture()
    for row in data[2:-1]:
        row["evidence"]["trades"][1] = data[1]["evidence"]["trades"][1]
    data[9]["evidence"]["trades"][2]["price"] = "101.000000000000000001"
    data[10]["evidence"]["trades"][2]["price"] = "101"
    data[12]["evidence"]["trades"][3]["trade_ms"] += 1
    path = tmp_path / "private.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in data))
    result = review(path)
    assert result["observation_only"] is True
    assert result["comparisons"]["BTCUSDT"] == {
        "both_match": 8, "price_conflict": 1, "gate_only_match": 21,
    }
    assert result["longest_gate_only_slots"]["BTCUSDT"] == 21
    assert result["comparisons"]["ETHUSDT"] == {"both_match": 29, "primary_missing_or_old": 1}
    for bad in (b'{"x":1,"x":2}\n', b'{"x":NaN}\n', path.read_bytes()[:-1]):
        path.write_bytes(bad)
        with pytest.raises(ValueError):
            review(path)


@pytest.mark.parametrize("case", [
    "unfinished", "resumed", "duplicate", "missed", "clock", "wrong_wall", "early",
    "source", "disappeared", "omitted", "replayed", "late_receipt", "regressed",
])
def test_malformed_evidence(case):
    data = capture()
    slot = data[2]["evidence"]
    rows = slot["trades"]
    if case == "unfinished":
        data.pop()
    elif case == "resumed":
        data.extend(capture())
    elif case == "duplicate":
        rows[1] = rows[0]
    elif case == "missed":
        slot["slot"] += 1
    elif case == "clock":
        data[-1]["recorded_ns"] = T
    elif case == "wrong_wall":
        slot["at_ms"] += 600
    elif case == "early":
        slot["elapsed_ms"] -= 1
    elif case == "source":
        rows[0]["venue"] = "other"
    elif case == "disappeared":
        rows.pop()
    elif case == "omitted":
        for row in data[1:-1]:
            row["evidence"]["trades"].pop()
    elif case == "replayed":
        rows[0] = data[1]["evidence"]["trades"][0] | {"received_ms": slot["at_ms"]}
    elif case == "late_receipt":
        rows[0]["received_ms"] = slot["at_ms"] + 1
    elif case == "regressed":
        rows[0]["trade_ms"] -= 3000
    with pytest.raises((ValueError, FeedError)):
        compare(data)


def test_separated_event_times_and_future_receipts():
    rows = capture()
    rows[0]["evidence"]["version"] = 2
    for sample in rows[1:-1]:
        for trade in sample["evidence"]["trades"]:
            if trade["venue"] == "okx":
                trade["trade_ms"] -= 15_001
    assert compare(rows)["comparisons"]["BTCUSDT"] == {"time_skew": 30}
    rows[3]["evidence"]["trades"][0]["received_ms"] -= 2001
    with pytest.raises(ValueError):
        compare(rows)


def test_both_alternatives_expire_without_refresh():
    rows = capture()
    for row in rows[2:-1]:
        for idx in (1, 2):
            row["evidence"]["trades"][idx] = rows[1]["evidence"]["trades"][idx]
    counts = compare(rows)["comparisons"]["BTCUSDT"]
    assert counts == {"both_match": 8, "neither_recent": 22}


@pytest.mark.parametrize(
    "fault", ["none", "disconnect", "missed", "late_last_source", "refresh_ok", "refresh_failed"]
)
def test_capture_workers_leave_no_complete_file_on_fault(tmp_path, monkeypatch, fault):
    monkeypatch.chdir(tmp_path)
    elapsed = 0
    checks = []
    stopped = set()
    real_sleep = asyncio.sleep

    async def advance(seconds):
        nonlocal elapsed
        elapsed += round(seconds * 1000)
        if fault == "missed" and elapsed == 10_000:
            elapsed += 2000
        await real_sleep(0)

    async def stream(venue, latest, symbols):
        try:
            for symbol in symbols:
                if fault == "late_last_source" and venue == "gate" and symbol == "ETHUSDT":
                    while elapsed < 70_000:
                        await real_sleep(0)
                latest.observe(Trade(venue, symbol, 1, T, T, "100"))
            if fault == "disconnect" and venue == "gate":
                raise ConnectionError("synthetic failure")
            await asyncio.Future()
        finally:
            stopped.add((venue, symbols))

    async def discover():
        checks.append(elapsed)
        if len(checks) == 2 and fault == "refresh_failed":
            raise TimeoutError("synthetic metadata timeout")

    def clock():
        return (T + elapsed) * 1_000_000

    # Keep the event loop clock and network untouched.
    monkeypatch.setattr(capture_module, "discover", discover)
    for venue in ("gate", "binance"):
        monkeypatch.setattr(
            capture_module, venue, lambda latest, v=venue: stream(v, latest, SYMBOLS)
        )
    monkeypatch.setattr(capture_module, "okx", lambda latest, s: stream("okx", latest, (s,)))
    monkeypatch.setattr(capture_module, "time", SimpleNamespace(monotonic_ns=clock))
    monkeypatch.setattr(capture_module, "now_ms", lambda: T + elapsed)
    monkeypatch.setattr(asyncio, "sleep", advance)
    monkeypatch.setattr("scripts.aud_evidence.time", SimpleNamespace(time_ns=clock))
    seconds = 1502 if fault.startswith("refresh") else 60
    completed = fault in {"none", "refresh_ok"}
    if completed:
        asyncio.run(capture_module.capture(seconds))
    else:
        with pytest.raises(ExceptionGroup) as group:
            asyncio.run(capture_module.capture(seconds))
        errors = {"disconnect": ConnectionError, "refresh_failed": TimeoutError}
        error = errors.get(fault, ValueError)
        assert isinstance(group.value.exceptions[0], error)
    assert checks == ([0, 1_210_000] if seconds > 1500 else [0])
    assert len(stopped) == 4
    journal, = (tmp_path / "logs" / "reference-shadow").glob("*.jsonl")
    if completed:
        report = review(journal)
        assert report["capture_version"] == 2 and report["slots"] == seconds // 2
        assert report["recent_counts"]["BTCUSDT"]["gate_recent"] == 3
    else:
        assert b'"stage": "complete"' not in journal.read_bytes()
        with pytest.raises(ValueError):
            review(journal)



def test_reversed_writes_in_one_millisecond_are_rejected():
    rows = capture()
    now = rows[2]["recorded_ns"]
    rows[1]["recorded_ns"] = now + 1
    with pytest.raises(ValueError):
        compare(rows)
