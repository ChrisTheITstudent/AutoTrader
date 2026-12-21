"""Offline paper execution and accounting regression cases."""

import json
from dataclasses import replace
from decimal import Decimal as D

import pytest

from app.market_data.aud_quote import AudQuote
from app.paper.replay import Balance, Costs, Intent, Sample, replay


def sample(i=1, side="buy", qty="0.1"):
    t = i * 1000
    return Sample(
        Intent(str(i), side, qty, t, "100"),
        dict(
            symbol="BTCUSDT",
            update_id=i,
            received_ms=t + 300,
            event_ms=t + 250,
            bids=[[str(D(999 - j) / 10), "1"] for j in range(20)],
            asks=[[str(100 + j), "1"] for j in range(20)],
        ),
        AudQuote(t, t, "1.499", "1.500", "500", "500"),
        "kraken_spot",
    )


def test_round_trip():
    rows = [sample(), sample(2, "sell")]
    run = replay("BTCUSDT", rows)
    assert run == replay("BTCUSDT", rows)
    buy, sell = map(json.loads, run.journal)
    assert buy["status"] == sell["status"] == "filled"
    assert D(buy["after"]["basis_aud"]) == D("15.030015")
    assert D(buy["spread_usdt"]) == D("0.1")
    assert D(sell["fx_aud"]) == D("1.499")
    proceeds = D("9.99") * D("0.999") * D("1.499") * D("0.999")
    assert run.balance.cash_aud == D("34.969985") + proceeds.quantize(
        D("0.00000001"), rounding="ROUND_FLOOR"
    )
    assert run.balance.quantity == run.balance.basis_aud == 0
    assert run.balance.realized_aud == run.balance.cash_aud - 50 < 0
    assert run.balance.fees_aud > 0
    assert buy["after"] == sell["before"]


def test_walk_and_partial_disposal():
    buy = sample(qty="0.14")
    buy.book["asks"][0][1] = "0.07"
    result = replay("BTCUSDT", [buy, sample(2, "sell", "0.07")])
    first, last = map(json.loads, result.journal)
    assert D(first["vwap_usdt"]) == D("100.5")
    assert D(first["impact_usdt"]) == D("0.07")
    assert result.balance.quantity == D("0.07")
    assert result.balance.basis_aud == D("10.57361556")  # residual stays with open units
    closed = replay("BTCUSDT", [buy, sample(2, "sell", "0.07"), sample(3, "sell", "0.07")])
    assert closed.balance.basis_aud == closed.balance.quantity == 0
    assert closed.balance.realized_aud == closed.balance.cash_aud - 50
    assert last["status"] == "filled"
    assert result.balance.cash_aud + result.balance.basis_aud == 50 + result.balance.realized_aud


@pytest.mark.parametrize(
    "qty,reason",
    [
        ("0.2", "exposure_limit"),
        ("1", "insufficient_cash"),
        ("21", "insufficient_depth"),
        ("0.01", "minimum_notional"),
        ("0.100001", "quantity_step"),
        ("NaN", "invalid_decimal"),
        ("0", "nonpositive_price"),
    ],
)
def test_rejected_no_fee(qty, reason):
    run = replay("BTCUSDT", [sample(qty=qty)])
    assert json.loads(run.journal[0])["reason"] == reason
    assert run.balance == Balance()


@pytest.mark.parametrize(
    "changes,reason",
    [
        (dict(event_ms=1249), "outside_execution_window"),
        (dict(event_ms=1301), "outside_execution_window"),
        (dict(received_ms=16251), "outside_execution_window"),
        (dict(symbol="ETHUSDT"), "invalid_instrument_or_side"),
        (dict(bids=[]), "invalid_book"),
        (dict(update_id=True), "invalid_identifier"),
    ],
)
def test_bad_book(changes, reason):
    row = sample()
    row.book.update(changes)
    assert json.loads(replay("BTCUSDT", [row]).journal[0])["reason"] == reason


def test_fail_closed():
    row = sample()
    for case, reason in [
        (sample(side="sell"), "short_sale"),
        (replace(row, fx=replace(row.fx, ask_qty="10")), "insufficient_fx_depth"),
        (replace(row, fx=replace(row.fx, received_ms=1301)), "unusable_fx"),
        (replace(row, fx_source="unknown"), "unusable_fx"),
        (replace(row, intent=replace(row.intent, decision_price_usdt="98")), "excessive_slippage"),
        (replace(sample(20), fx=row.fx), "unusable_fx"),
    ]:
        run = replay("BTCUSDT", [case])
        assert json.loads(run.journal[0])["reason"] == reason
        assert run.balance == Balance()


def test_duplicate_and_old_book():
    row = sample()
    old = sample(2)
    old.book["update_id"] = 1
    run = replay("BTCUSDT", [row, row, old])
    assert run.balance == replay("BTCUSDT", [row]).balance
    assert [json.loads(s)["reason"] for s in run.journal[1:]] == ["duplicate_order", "out_of_order"]


def test_cost_and_delay():
    assert replay("BTCUSDT", [sample()], Costs(taker_bps=25)).balance.cash_aud < D("34.969985")
    assert replay("BTCUSDT", [sample()], Costs(latency_ms=300)).balance == Balance()
    with pytest.raises(ValueError):
        Costs(fx_bps=-1)
    with pytest.raises(ValueError):
        replay("OTHER", [])


def test_unordered_and_crossed():
    row = sample()
    row.book["bids"].reverse()
    assert replay("BTCUSDT", [row]).balance == Balance()
    row = sample()
    row.book["bids"][0][0] = "100"
    assert replay("BTCUSDT", [row]).balance == Balance()


def test_same_fx_event_has_finite_capacity():
    first = sample(qty="0.06")
    first = replace(first, fx=replace(first.fx, ask_qty="10"))
    second = replace(sample(2, qty="0.06"), fx=first.fx)
    run = replay("BTCUSDT", [first, second])
    assert json.loads(run.journal[-1])["reason"] == "insufficient_fx_depth"
    assert run.balance.quantity == D("0.06")


def test_demo(tmp_path, monkeypatch, capsys):
    from scripts import paper_demo

    monkeypatch.setattr(paper_demo, "__file__", str(tmp_path / "scripts" / "paper_demo.py"))
    paper_demo.main()
    summary = json.loads(capsys.readouterr().out)
    assert summary["outcomes"] == ["exposure_limit", "filled", "filled"]
    lines = (tmp_path / "logs" / summary["journal"]).read_text().splitlines()
    assert len(lines) == 3 and json.loads(lines[-1])["after"] == summary["balance"]
    assert D(summary["balance"]["realized_aud"]) < 0
