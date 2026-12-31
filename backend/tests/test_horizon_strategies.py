"""Exercise the independent strategies through the verified reader on invented journals."""

from contextlib import closing
from copy import deepcopy
from decimal import Decimal as D

import pytest
from provider_rig import BTC
from test_forward_accounts import T, tape
from test_horizon_reader import PIN, append, files

from app.forward.store import Journal
from app.horizons.lab import PROFILES, Lab
from app.watch_replay.comparison import ACCOUNTS
from scripts.windows_forward import _pin

IDS = {"bottom", "peak", "trailing", "adaptive_exit"}
DIP = [104, 103, 99, 100, 101]
RISE = [97, 98, 99, 100, 101]


@pytest.fixture
def journal(tmp_path):
    (tmp_path/"RUN.lock").write_bytes(_pin(PIN))
    with closing(Journal(tmp_path, PIN, T)) as source:
        source.begin()
        for name in ("market.db", "depth.db"):
            (tmp_path/name).write_bytes(b"fixture")
        yield source


def read(lab, now):
    while not lab.advance(now):
        assert lab.reader.seq < lab.reader.tail
    result = {}
    for name in PROFILES:
        snapshot = lab.snapshot(name, "cash", now)
        assert snapshot["credit"] == 0
        rows = snapshot["strategies"]
        assert len(rows) == 4 and {r["id"] for r in rows} == IDS
        result[name] = {r["id"]: r for r in rows}
    return result


def test_research_does_not_modify_writer_accounts_or_consume_future_evidence(journal):
    prices = tape(RISE+[101, 111, 105, 105, 104, 103, 103])
    lab = Lab(journal.root, T, PIN)
    append(journal, prices[0])
    first = read(lab, prices[0]["at_ms"])
    for profile in first.values():
        for row in profile.values():
            assert D(row["point"]["cash"]) == 50 and not row["summary"]["pending"]
            assert not row["triggers"] and not row["loss_breaches"]
    for raw in prices[1:6]:
        append(journal, raw)
    prefix = read(lab, prices[5]["at_ms"])
    frozen = deepcopy(prefix)
    for raw in prices[6:]:
        append(journal, raw)
    before = files(journal)
    now = prices[-1]["at_ms"]
    final = read(lab, now)
    assert prefix == frozen
    for name in PROFILES:
        # Same fill, different exits. The first drop crosses the trailing
        # floor. Peak Exit waits for two consecutive declines after the pause.
        assert prefix[name]["peak"]["point"] == prefix[name]["trailing"]["point"]
        early, late = final[name]["trailing"], final[name]["peak"]
        assert early["summary"]["wins"] == late["summary"]["wins"] == 1
        assert D(early["summary"]["realised_aud"]) > D(late["summary"]["realised_aud"]) > 0
    # Replay the entire journal with the later ticks already on disk. Observe the
    # same prefix from the reader callback before the next tick is consumed.
    replay = Lab(journal.root, T, PIN)
    original = replay.reader.sink
    seen = {}

    def record(run, ev, result):
        original(run, ev, result)
        if run.count == 6:
            for p in run.profiles:
                state = replay.studies[p.name].report(p, "cash")
                seen[p.name] = {r["id"]: deepcopy(r) for r in state["strategies"]}

    replay.reader.sink = record
    assert read(replay, now) == final and seen == frozen
    assert replay.reader.head == lab.reader.head == journal.head
    for profile, source in zip(replay.reader.run.profiles, journal.run.profiles, strict=True):
        assert len(source.accounts) == 12 and set(source.accounts) == set(ACCOUNTS)
        assert not IDS.intersection(source.accounts)
        assert profile.view({}) == source.view({})
        other = lab.snapshot(profile.name, "btc", now)
        assert {r["id"]: r for r in other["strategies"]} == final[profile.name]
    assert files(journal) == before


def test_same_quotes_can_open_only_the_lower_cost_accounts(journal):
    # A small advance clears the decision margin for Baseline alone.
    rows = tape([150, 150, 149, 150, 151, 151])
    for raw in rows:
        append(journal, raw)
    accounts = read(Lab(journal.root, T, PIN), rows[-1]["at_ms"])
    for key in ("peak", "trailing"):
        bought = accounts["Baseline"][key]
        assert bought["point"]["action"] == "buy" and D(bought["summary"]["fees_aud"]) > 0
    for row in accounts["Stress"].values():
        assert row["point"]["action"] == "wait" and D(row["summary"]["fees_aud"]) == 0
        assert D(row["point"]["available_aud"]) == 50 and row["budget_aud"] is None


@pytest.mark.parametrize(("signal", "keys"), [
    (DIP, ("bottom",)), (RISE, ("peak", "trailing")),
    (list(range(92, 122)), ("adaptive_exit",)),
])
def test_fee_inclusive_entry_and_loss_exit_through_both_paper_ledgers(journal, signal, keys):
    # A constant next ask permits the purchase. The first later bid gaps below
    # the protective floor. A second event at that bid permits an actual sale.
    price = signal[-1]
    rows = tape(signal+[price, price-4, price-4])
    lab = Lab(journal.root, T, PIN)
    for raw in rows[:-4]:
        append(journal, raw)
    states = []
    for raw in rows[-4:]:
        append(journal, raw)
        states.append(read(lab, raw["at_ms"]))
    # Fixed cash flows from the fixture's one-cent book spread, 1.500/1.499
    # conversion and exchange plus FX fees on each side, including rounding.
    expected = {
        101: {"Baseline": ("9.49528714", "0.03714109327", "-0.41944608"),
              "Stress": ("8.99420705", "0.05271924374", "-0.41448794")},
        121: {"Baseline": ("9.49507672", "0.03726449195", "-0.35741570"),
              "Stress": ("8.99483894", "0.05289925928", "-0.35588089")},
    }
    for name in PROFILES:
        debit, fees, loss = map(D, expected[price][name])
        for key in keys:
            request, buy, trigger, sale = (s[name][key] for s in states)
            assert [s[name][key]["point"]["action"] for s in states] == [
                "request_buy", "buy", "request_sell", "sell",
            ]
            assert D(request["point"]["fees"]) == 0 and request["summary"]["pending"]
            assert D(buy["point"]["cash"]) == 50-debit
            assert buy["horizon_s"] == (60 if key in ("peak", "trailing") else 10)
            assert D(buy["budget_aud"]) == D(".25")
            assert D(buy["position_net_aud"]) == D(buy["point"]["equity"])-50 < 0
            assert D(trigger["position_net_aud"]) == loss < -D(buy["budget_aud"])
            assert trigger["exit_reason"] and trigger["summary"]["pending"]
            assert trigger["triggers"] == 1 and trigger["summary"]["closed"] == 0
            assert sale["summary"]["closed"] == sale["summary"]["losses"] == 1
            assert sale["loss_breaches"] == 1 and D(sale["worst_overrun_aud"]) == -loss-D(".25")
            assert D(sale["summary"]["fees_aud"]) == fees
            assert D(sale["summary"]["realised_aud"]) == D(sale["summary"]["net_aud"]) == loss
            assert D(sale["point"]["cash"]) == 50+loss and sale["point"]["asset"] is None


def test_missing_slot_cancels_pending_purchase_and_breaks_the_signal_window(journal):
    rows = tape(DIP+[101, 101, 102, 103])
    lab = Lab(journal.root, T, PIN)
    for raw in rows[:5]:
        append(journal, raw)
    pending = read(lab, rows[4]["at_ms"])
    for name in PROFILES:
        assert pending[name]["bottom"]["summary"]["pending"]
    for raw in rows[6:]:
        append(journal, raw)
        for profile in read(lab, raw["at_ms"]).values():
            for row in profile.values():
                assert not row["summary"]["pending"] and row["point"]["asset"] is None
                assert D(row["point"]["cash"]) == 50 and D(row["point"]["fees"]) == 0


def test_unpriced_position_and_broken_ledger_cannot_supply_strategy_evidence(journal):
    prices = tape(DIP+[101, 95])
    missing = prices[-1]
    missing["depth"][BTC] = None
    missing["frame"]["symbols"][BTC]["book"] = None
    for raw in prices:
        append(journal, raw)
    now = missing["at_ms"]
    lab = Lab(journal.root, T, PIN)
    for profile in read(lab, now).values():
        held = profile["bottom"]
        assert held["point"]["asset"] == BTC and held["point"]["action"] == "gap"
        assert held["position_net_aud"] is held["summary"]["net_aud"] is None
        assert not held["summary"]["closed"] and not held["triggers"]
    journal.db.execute("UPDATE events SET data=? WHERE seq=?", (b"invalid", journal.seq))
    before = files(journal)
    with pytest.raises(ValueError):
        lab.advance(now)
    assert lab.reader.failed
    for name in PROFILES:
        with pytest.raises(ValueError):
            lab.snapshot(name, "cash", now)
    assert files(journal) == before
