"""FX shadow fault injection. No external access or order submission."""

import json
from copy import deepcopy
from decimal import Decimal

import pytest

from app.db import Base, make_engine
from app.market_data.archive import capture
from app.market_data.aud_quote import AudQuote, save_quote
from app.market_data.aud_venues import IR, PAIR, VENUES
from app.market_data.micro_models import AggregateTrade
from app.market_data.micro_storage import save_micro
from scripts.liquidity_replay import historical
from scripts.liquidity_shadow import PRIMARY, Comparison, compare, records

T = 1800000000000


def status(i=0):
    now = T + 2000 * i
    quote = dict(event_ms=now, received_ms=now, bid="1.5", ask="1.502", bid_qty="20", ask_qty="20")
    return dict(
        observed_ms=now,
        source=PRIMARY,
        pair=PAIR,
        basis="quote_midpoint",
        fresh=True,
        quote_fresh=True,
        quote_state="observing",
        quote=quote,
        quote_usable=True,
        book=dict(source=IR, quote=quote.copy(), state="observing", fresh=True),
        venues=[dict(source=v, fresh=False, trade=None) for v in VENUES],
        trade_fresh=False,
        rate=None,
        symbols=[
            dict(symbol=s, indicative_aud="10", price_event_ms=now) for s in ("BTCUSDT", "ETHUSDT")
        ],
    )


def test_independent_depth_stability_and_isolation():
    observations = [status(i) for i in range(4)]
    backup = deepcopy(observations)
    c = Comparison()
    assert [c.sample(r, False) for r in observations] == [
        "stabilising",
        "stabilising",
        "supported",
        "supported",
    ]
    assert c.report()["supported_without_trade"] == 2
    assert c.report()["baseline_trade"] == 0
    assert Decimal(c.report()["worst_screened_fx_round_trip_bps"]) > 20
    assert observations == backup


@pytest.mark.parametrize(
    "change,expected",
    [
        ({"bid_qty": "16.66"}, "thin"),
        ({"ask_qty": "0.1"}, "thin"),
        ({"bid_qty": "0"}, "invalid"),
        ({"bid": "1.503"}, "invalid"),
        ({"ask": "1.504"}, "invalid"),
        ({"bid": "1.502", "ask": "1.505"}, "combined_spread"),
        ({"bid": "1.52", "ask": "1.521"}, "range_veto"),
        ({"event_ms": T - 5001}, "time_skew"),
        ({"event_ms": T - 15001}, "invalid"),
        ({"received_ms": T + 1}, "missing_book"),
        ({"event_ms": T + 1}, "missing_book"),
    ],
)
def test_book_faults(change, expected):
    row = status()
    row["book"]["quote"].update(change)
    assert Comparison().sample(row, False) == expected


def test_conflict_and_recovery():
    c = Comparison()
    for i in range(3):
        c.sample(status(i), False)
    conflict = status(3) | {"basis": "disagreement", "quote_usable": False}
    assert c.sample(conflict, False) == "conflict_veto"
    assert [c.sample(status(i), False) for i in range(4, 7)] == [
        "stabilising",
        "stabilising",
        "supported",
    ]
    old = status(7)
    old["quote"]["event_ms"] = T + 10000
    assert c.sample(old, False) == "regression"
    assert c.sample(status(8), False) == "stabilising"


def test_quote_reuse_and_mutation():
    c = Comparison()
    for i in range(3):
        row = status(i)
        row["book"]["quote"] = status()["book"]["quote"]
        assert c.sample(row, False) == "stabilising"
    row = status(4)
    row["book"]["quote"] = status()["book"]["quote"] | {"bid_qty": "25"}
    assert c.sample(row, False) == "revision"


def test_bad_venue_and_trade_conflict():
    row = status()
    row["book"]["source"] = PRIMARY
    assert Comparison().sample(row, False) == "invalid"
    row = status()
    row["venues"][1] = row["venues"][0]
    assert Comparison().sample(row, False) == "invalid"
    row = status()
    row["book"]["state"] = "retry"
    assert Comparison().sample(row, False) == "missing_book"
    row = status()
    row["symbols"][0]["price_event_ms"] = T - 15001
    assert Comparison().sample(row, False) == "unaligned"
    row = status()
    row.update(
        basis="last_trade",
        trade_fresh=True,
        rate=dict(trade_ms=T, received_ms=T, aud_per_usdt="1.554"),
    )
    assert Comparison().sample(row, True) == "range_veto"
    row["rate"]["trade_ms"] = T - 300001
    assert Comparison().sample(row, True) == "invalid"


def test_interruption_and_journal_mismatch(tmp_path):
    data = [dict(stage="start", evidence=dict(seconds=60))]
    for i in (0, 1, 3):
        data.append(dict(stage="poll", evidence=dict(slot=i, trade=False, aud=status(i))))
    path = tmp_path / "test.jsonl"
    path.write_text("".join(json.dumps(row) + "\n" for row in data))
    report = compare(records(path))
    assert not report["complete"] and report["supported_without_trade"] == 0
    data.append(dict(stage="final", evidence=dict(polls=3, trade=0, market_passed=False)))
    assert compare(iter(data))["market_passed"] is False
    with pytest.raises(ValueError):
        compare(iter(data + [data[-1]]))
    data[-1]["evidence"]["trade"] = 1
    with pytest.raises(ValueError):
        compare(iter(data))


def test_archive_no_lookahead_and_corruption(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'shadow.db'}")
    Base.metadata.create_all(engine)
    try:
        save_micro(
            engine, [AggregateTrade("BTCUSDT", 1, T, "10", "1", False, 1, 1, T, None, "rest")], []
        )
        for offset in (0, 2000, 4000):
            for name, delay in ((PRIMARY, 0), (IR, 4001)):
                save_quote(
                    engine,
                    AudQuote(T + offset, T + offset + delay, "1.5", "1.502", "20", "20"),
                    name,
                )
        save_quote(engine, AudQuote(T + 6000, T + 8000, "1.5", "1.502", "20", "20"), PRIMARY)
        raw = capture(engine, "BTCUSDT", T, T + 12000)
    finally:
        engine.dispose()
    report = historical(raw)
    assert report == historical(raw)
    assert report["polls"] == 6 and report["reasons"]["missing_book"] == 3
    assert report["supported_without_trade"] == 1
    with pytest.raises(ValueError):
        historical(raw[:-1])


def test_accelerated_day_of_outages_and_recovery():
    """720 two-minute cycles. An outage never becomes a quote-supported observation."""
    c = Comparison()
    for i in range(43200):
        row = status(i)
        phase = i % 60
        if phase == 0:
            row["basis"] = "disagreement"
        elif phase == 1:
            row["quote_state"] = "retry"
        elif phase == 2:
            row["book"]["quote"]["ask_qty"] = "1"
        elif phase == 3:
            row["book"]["quote"]["event_ms"] -= 16000
        elif phase == 4:
            row["book"]["state"] = "retry"
        result = c.sample(row, False)
        assert (result == "supported") == (phase >= 7)
    report = c.report()
    assert report["polls"] == sum(report["reasons"].values()) == 43200
    assert report["baseline_trade"] == 0
    assert report["supported_without_trade"] == 720 * 53
    assert report["reasons"]["conflict_veto"] == 720


def test_cost_is_friction_not_profit():
    c = Comparison()
    for i in range(3):
        c.sample(status(i), False)
    # Independent fixed-price conversion calculation for one USDT.
    outlay = Decimal("1.502") + Decimal("0.001502")
    proceeds = Decimal("1.5") - Decimal("0.0015")
    assert c.report()["worst_screened_fx_round_trip_bps"] == format(
        (outlay - proceeds) * 10000 / outlay, ".4f"
    )


def test_disjoint_books_and_baseline_miss_attribution():
    c = Comparison()
    row = status()
    row["book"]["quote"].update(bid="1.5021", ask="1.503")
    assert c.sample(row, False) == "no_overlap"
    row = status(1)
    row["basis"] = "last_trade"
    row["symbols"][0]["indicative_aud"] = None
    assert c.sample(row, False) == "unaligned"
    row = status(2)
    row["basis"] = "disagreement"
    assert c.sample(row, False) == "conflict_veto"
    assert c.report()["baseline_misses"] == {"midpoint": 1, "unaligned_trade": 1, "disagreement": 1}
    assert c.report()["supported_without_trade"] == 0


def test_post_observation_liquidity_requires_updated_prices_on_both_venues():
    c = Comparison()
    for i in range(4):
        c.sample(status(i), False)
    assert c.report()["next_poll"] == {"retained": 1, "pending": 1}
    row = status(4)
    row["quote"] = status(3)["quote"]
    c.sample(row, False)
    row = status(5)
    row["quote"]["ask"] = "1.5021"
    c.sample(row, False)
    c.sample(status(7), False)
    assert c.report()["next_poll"] == {
        "pending": 0,
        "retained": 1,
        "unconfirmed": 1,
        "price_worsened": 1,
        "lost_support": 1,
    }
    assert c.report()["supported_without_trade"] == 4


def fault_capture(tmp_path, count=30, disconnected=False):
    rows = [dict(stage="start", evidence=dict(seconds=60))]
    for i in range(count):
        aud = status(i)
        if disconnected:
            aud["book"]["state"] = "retry"
        rows.append(dict(stage="poll", evidence=dict(slot=i, trade=False, aud=aud)))
    rows.append(dict(stage="final", evidence=dict(polls=count, trade=0, market_passed=False)))
    path = tmp_path / "capture.jsonl"
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    return path


def test_offline_interventions_preserve_market_verdict_and_bytes(tmp_path):
    from scripts.liquidity_faults import audit

    path = fault_capture(tmp_path)
    raw = path.read_bytes()
    result = audit(path)
    assert result["fault_checks_passed"] and not result["market_passed"]
    assert result["targets"] == 28 and result["injections"] == 140
    assert result["recovery_checks"] == 265 and result["missing_followups"] == 15
    assert result["complete_recovery_windows"] == 26
    assert result["rejection_reasons"]["thin"] == {"thin": 28}
    assert path.read_bytes() == raw


def test_offline_interventions_require_complete_data_and_targets(tmp_path):
    from scripts.liquidity_faults import audit

    with pytest.raises(ValueError):
        audit(fault_capture(tmp_path, count=29))
    assert not audit(fault_capture(tmp_path, disconnected=True))["fault_checks_passed"]
    path = fault_capture(tmp_path)
    path.write_bytes(b"\n".join(path.read_bytes().splitlines()[:-1]) + b"\n")
    with pytest.raises(ValueError):
        audit(path)


def test_offline_interventions_detect_ineffective_injection(tmp_path, monkeypatch):
    from scripts import liquidity_faults

    monkeypatch.setattr(liquidity_faults, "inject", lambda original, fault: original)
    result = liquidity_faults.audit(fault_capture(tmp_path))
    assert result["violations"] > 0 and not result["fault_checks_passed"]


def test_gap_followups_exclude_trade_backed_targets(tmp_path):
    from scripts.liquidity_faults import audit

    path = fault_capture(tmp_path)
    rows = [json.loads(line) for line in path.read_bytes().splitlines()]
    for row in rows[1:28]:
        d = row["evidence"]
        d["trade"] = True
        a = d["aud"]
        now = a["observed_ms"]
        a.update(
            basis="last_trade",
            trade_fresh=True,
            rate=dict(trade_ms=now, received_ms=now, aud_per_usdt="1.501"),
        )
    rows[-1]["evidence"]["trade"] = 27
    rows[-2]["evidence"]["aud"]["book"]["state"] = "retry"
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    result = audit(path)
    assert result["gap_outcomes"] == {"supported": 2, "missing_book": 1}
    assert result["supported_gap_next_poll"] == {"retained": 1, "lost_support": 1, "pending": 0}


def test_kraken_gap_evidence_separates_veto_backup_and_slot_loss(tmp_path):
    from scripts.quote_evidence import replay

    path = tmp_path / "shadow.jsonl"
    rows = [{"stage": "start", "evidence": {"seconds": 60}}]
    for slot in (0, 1, 2, 4, 5):
        aud = status(slot)
        aud.update(quote_source=PRIMARY, quote_diagnostics={"skipped_fresh": False})
        if slot == 1:
            aud.update(basis="disagreement", quote_source=None, quote_usable=False)
        if slot >= 2:
            aud.update(quote_source=IR, quote_fresh=False)
            if slot == 2:
                aud.update(quote_diagnostics={"skipped_fresh": True})
            else:
                aud.update(quote_state="retry", quote=None)
        rows.append({"stage": "poll", "evidence": {"slot": slot, "trade": False, "aud": aud}})
    rows.append({"stage": "final", "evidence": {"polls": 5, "trade": 0, "market_passed": False}})

    def write(data):
        path.write_text("".join(json.dumps(row) + "\n" for row in data))

    write(rows)
    summary = replay(path)
    overlap = summary.pop("overlap")
    assert overlap["neither_fresh"] == overlap["backup_only_vetoed"] == 0
    assert summary == {
        "polls": 5, "fresh": 2, "fresh_but_vetoed": 1, "backup_selected": 3,
        "misses_by_state": {"stale": 1, "retry": 2}, "gap_sequences": 2,
        "longest_gap_polls": 2, "trailing_gap_polls": 2, "instrumented_polls": 5,
        "misses_with_fresh_sampled_out_frame": 1, "missed_slots": 25,
    }
    del rows[1]["evidence"]["aud"]["quote_diagnostics"]
    write(rows)
    assert replay(path)["misses_with_fresh_sampled_out_frame"] is None
    write(rows[:-1])
    with pytest.raises(ValueError):
        replay(path)
    rows[3]["evidence"]["aud"]["quote_source"] = PRIMARY
    write(rows)
    with pytest.raises(ValueError):
        replay(path)
