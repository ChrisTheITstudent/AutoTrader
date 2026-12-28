"""Replay the causal, private study using invented prices and original recording fixtures."""

import json
from dataclasses import replace
from decimal import Decimal as D
from pathlib import Path
from typing import Any

import pytest
from test_watch_evidence import recording

from app.market_data.aud_quote import AudQuote
from app.market_data.micro_models import BookQuote
from app.observer.session import SLOTS
from app.risk.limits import next_boundary_ms
from app.watch_replay.comparison import ACCOUNTS, Comparison
from app.watch_replay.report import aggregate, compare, render, run
from app.watch_replay.types import Frame

T = 1_800_000_000_000
Row = dict[str, Any]


def tick(slot: int, ask: int = 100, start: int = T, age: int = 100) -> Frame:
    at = start+slot*2000+100
    return Frame(
        slot, at, BookQuote("BTCUSDT", slot, f"{ask-1}.99", "1", str(ask), "1", at-age),
        BookQuote("ETHUSDT", slot, "2999.99", "1", "3000", "1", at-age),
        AudQuote(at-200, at-100, "1.499", "1.500", "100", "100"), "kraken_spot",
    )


def finish(comp: Comparison) -> Row:
    return comp.finish(dict(start_ms=comp.start, samples=comp.count, scheduled=SLOTS,
                            eligible=comp.eligible, status="complete"))


def account(report: Row, key: str = "btc", profile: int = 0) -> Row:
    return next(a for a in report["profiles"][profile]["accounts"] if a["id"] == key)


def test_original_writer_private_read_only_new_report(tmp_path: Path) -> None:
    root = recording(tmp_path/"market-watch", asks=[100]*4+[101]*8)
    before = {p: p.read_bytes() for p in root.iterdir()}
    out = tmp_path/"out.html"
    data = run(root, out)
    report = compare(root)
    assert data == aggregate(report)
    assert data["eligible"] == 12 and data["credit"] == 0
    assert "sha256" not in json.dumps(data) and str(tmp_path) not in out.read_text("utf-8")
    assert out.read_bytes() == render(report)
    assert set(data["profiles"]["Stress"]) == set(ACCOUNTS)
    assert len(ACCOUNTS) == 12
    assert account(report, "cash")["summary"]["net_aud"] == "0.00"
    a = account(report, "momentum")
    buy, sale = a["trades"]
    assert (buy["decision_slot"], buy["slot"], sale["slot"]) == (4, 5, 10)
    assert a["summary"]["net_aud"] == sale["realised_aud"] == "-0.04514601"
    assert a["summary"]["fees_aud"] == "0.03789082307"
    assert not a["summary"]["comparable"]
    assert account(report)["summary"]["unrealised_aud"] == "0.04935113"
    assert D(account(report)["summary"]["realised_aud"]) == 0
    with pytest.raises(FileExistsError):
        run(root, out)
    with pytest.raises(ValueError):
        run(root, root/"bad.html")
    assert {p: p.read_bytes() for p in root.iterdir()} == before


def test_inert_local_template() -> None:
    payload = '</script><img src=x onerror=alert(1)>'
    raw = render({"payload": payload}).decode()
    assert payload not in raw and "connect-src 'none'" in raw
    assert "script-src 'sha256-" in raw and "style-src 'sha256-" in raw
    assert json.loads(raw.split('type="application/json">')[1].split("</script>")[0]) == {
        "payload": payload}


def test_full_common_window_fees_capital_and_sizing() -> None:
    comp = Comparison(T)
    for i in range(SLOTS):
        comp.step(tick(i, 90000))
    report = finish(comp)
    for profile in report["profiles"]:
        for a in profile["accounts"]:
            assert a["points"][0]["cash"] == "50.00"
            assert a["summary"]["comparable"]
            if a["id"] in ("btc", "eth"):
                buy, = a["trades"]
                assert D("-10") <= D(buy["cash_change_aud"]) < 0
                assert D(buy["fees_aud"]) > 0
                assert D(a["summary"]["net_aud"]) < 0
                assert a["summary"]["closed"] == 0
        assert all(m["scored"] == 2*(SLOTS-22) for m in profile["models"])
    with pytest.raises(ValueError):
        finish(comp)


def test_pending_gaps_and_refusals_do_not_turn_into_sales() -> None:
    c = Comparison(T)
    c.step(tick(0))
    a = account(finish(c))
    assert a["summary"]["pending"] and a["summary"]["net_aud"] is None
    c = Comparison(T)
    c.step(tick(0))
    c.step(tick(2))
    c.step(tick(3))
    c.step(replace(tick(4), fx=None))
    c.step(tick(5))
    a = account(finish(c))
    assert [p["action"] for p in a["points"]] == [
        "request_buy", "refused", "request_buy", "gap", "request_buy"]
    assert a["trades"] == [] and a["summary"]["net_aud"] is None


def test_missing_marks_and_no_extrapolation() -> None:
    c = Comparison(T)
    c.step(tick(0))
    c.step(tick(1))
    f = tick(2)
    assert f.btc
    c.step(replace(f, btc=replace(f.btc, bid_quantity="0.00001")))
    r = finish(c)
    a = account(r)
    assert a["points"][-1]["equity"] is None and a["summary"]["net_aud"] is None
    assert account(r, "eth")["summary"]["net_aud"] is not None
    empty = Comparison(T)
    empty.step(replace(tick(0), eth=None))
    assert account(finish(empty))["summary"]["net_aud"] is None


def test_independent_profile_latency_and_minimum() -> None:
    c = Comparison(T)
    c.step(tick(0))
    c.step(tick(1, age=1500))
    r = finish(c)
    assert len(account(r)["trades"]) == 1 and not account(r, profile=1)["trades"]
    c = Comparison(T)
    c.step(tick(0, 800000))
    c.step(tick(1, 800000))
    assert not account(finish(c))["trades"]


def test_recheck_risk_and_liquidity_before_filling() -> None:
    f = tick(1)
    assert f.fx and f.btc
    for change in (replace(f, btc=replace(f.btc, bid="90")),
                   replace(f, btc=replace(f.btc, ask_quantity="0.001")),
                   replace(f, fx=replace(f.fx, ask_qty="0.001")), tick(1, 101)):
        c = Comparison(T)
        c.step(tick(0))
        c.step(change)
        a = account(finish(c))
        assert not a["trades"] and a["points"][1]["action"] == "refused"


def test_no_day_reset_or_new_purchase_across_unverified_boundary() -> None:
    start = next_boundary_ms(T)-2000
    c = Comparison(start)
    for i in range(4):
        c.step(tick(i, start=start))
    a = account(finish(c))
    assert not a["trades"] and a["points"][-1]["stop"] == "missing midnight evidence"


def test_stops_and_suspensions_persist_in_one_account_only() -> None:
    c = Comparison(T)
    for i, price in enumerate((100, 100, 85, 100, 200, 100, 200)):
        c.step(tick(i, price))
    result = finish(c)
    a = account(result)
    assert a["points"][3]["stop"] == "daily loss suspension"
    assert a["points"][5]["stop"] == a["points"][6]["stop"] == "drawdown"
    assert a["points"][6]["equity"] is None
    assert not account(result, "eth")["points"][6]["stop"]
    c = Comparison(T)
    c.step(tick(0))
    c.step(tick(1), emergency=True)
    with pytest.raises(ValueError):
        c.step(tick(2))
    assert not account(finish(c))["trades"]


def test_prefix_consistency_and_no_retained_reference() -> None:
    a, b = Comparison(T), Comparison(T)
    for i in range(65):
        f = tick(i, 100+(i//3)%4)
        snapshot = a.step(f)
        assert snapshot == b.step(f)
        snapshot["profiles"][0]["accounts"]["btc"]["cash"] = "-10"
    prefix = finish(a)
    for i in range(65, 80):
        b.step(tick(i, 103))
    longer = finish(b)
    for key in ACCOUNTS:
        points = account(prefix, key)["points"]
        assert points == account(longer, key)["points"][:65]
        assert all(D(p["cash"]) >= 0 for p in points)


@pytest.mark.parametrize("fault", ["duplicate", "future", "crossed", "stale", "changed", "slot"])
def test_input_failure_retires_session(fault: str) -> None:
    c = Comparison(T)
    c.step(tick(0))
    f = tick(1)
    assert f.btc
    invalid = {
        "duplicate": tick(0), "future": tick(1, age=0), "stale": tick(1, age=2001),
        "crossed": replace(f, btc=replace(f.btc, bid="100")),
        "changed": replace(f, btc=replace(f.btc, update_id=0)),
        "slot": replace(f, slot=2),
    }
    with pytest.raises(ValueError):
        c.step(invalid[fault])
    with pytest.raises(ValueError):
        finish(c)


def test_fx_change_cannot_spend_beyond_the_reservation() -> None:
    c = Comparison(T)
    c.step(tick(0))
    f = tick(1)
    assert f.fx
    c.step(replace(f, fx=replace(f.fx, bid="1.500", ask="1.501")))
    a = account(finish(c))
    assert not a["trades"] and a["points"][-1]["cash"] == "50.00"
    assert a["points"][-1]["reason"] == "reservation_exceeded"


@pytest.mark.parametrize("outage", ["missing", "off_tick"])
def test_held_peak_survives_an_unrelated_gap(outage: str) -> None:
    c = Comparison(T)
    c.step(tick(0))
    c.step(tick(1))
    high = tick(2, 200)
    assert high.eth
    eth = replace(high.eth, bid="2999.995") if outage == "off_tick" else None
    c.step(replace(high, eth=eth))
    c.step(tick(3))
    r = finish(c)
    assert r["evidence"]["eligible"] == 3
    a = account(r)
    assert a["points"][2]["action"] == "gap" and D(a["points"][2]["equity"]) > 59
    assert a["points"][3]["stop"] == "drawdown"
    assert account(r, "eth")["points"][2]["equity"] is None


def test_glance_chart_reconciles_available_reserved_and_net_asset_values() -> None:
    c = Comparison(T)
    for i, price in enumerate([100]*4+[101]*7):
        c.step(tick(i, price))
    a = account(finish(c), "momentum")
    for p in a["points"]:
        assert D(p["available_aud"]) + D(p["reserved_aud"]) == D(p["cash"])
        assert D(p["cash"]) + D(p["asset_aud"]) == D(p["equity"])
        assert min(D(p[k]) for k in ("available_aud", "reserved_aud", "asset_aud")) >= 0
    start, requested, filled, selling, closed = [a["points"][i] for i in (0, 4, 5, 9, 10)]
    assert start["available_aud"] == start["equity"] == "50.00"
    assert D(requested["available_aud"]) < 50 and D(requested["asset_aud"]) == 0
    assert D(filled["asset_aud"]) > 0 and D(selling["reserved_aud"]) == 0
    assert D(closed["asset_aud"]) == 0 and closed["available_aud"] == closed["equity"]


def test_unpriced_position_does_not_disappear_or_reuse_the_last_value() -> None:
    c = Comparison(T)
    c.step(tick(0))
    c.step(tick(1))
    snapshot = c.step(replace(tick(2), btc=None))
    row = snapshot["profiles"][0]["accounts"]["btc"]
    assert row["asset_aud"] is None and row["equity"] is None
    assert D(row["available_aud"]) > 0 and D(row["qty"]) > 0
