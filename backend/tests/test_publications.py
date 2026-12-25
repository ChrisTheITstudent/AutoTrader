"""Independent offline controls for publication order, age, identity and replay binding."""

import asyncio
import json
from dataclasses import replace
from decimal import Decimal
from uuid import UUID

import pytest
from provider_rig import BTC, SYMBOLS, Rig, T
from sqlalchemy import inspect, select

from app.db import make_engine
from app.market_data.archive import capture
from app.market_data.aud_quote import AudQuote, save_quote
from app.market_data.aud_reference import FX_SOURCE, AudRate
from app.market_data.aud_venues import IR, VenueTrade, save_trade
from app.paper.history import LimitDecision, encode
from app.paper.replay import Costs
from app.paper.venue import Limit
from app.risk import journal
from app.risk.engine import run
from app.risk.publications import PublicationRecorder, PublishedEvidence, scenario_pin
from app.risk.recording import Feeds, Recorder
from scripts.risk_demo import rules

BUY = LimitDecision("open", BTC, "buy", "0.06", T, Limit("100", "FOK"))
OPTIONS = dict(rules={s: rules(s) for s in SYMBOLS}, fx_tick=Decimal(".00001"))


@pytest.fixture
def trial():
    rig, db = Rig(), make_engine("sqlite://")
    try:
        feeds = Feeds(rig.candles, rig.reference, rig.aud, rig.depth)
        yield rig, PublicationRecorder(feeds), db
    finally:
        db.dispose()
        rig.close()


def tick(rig, rec, t=T):
    rig.tick(t)
    rec.trade(t, rig.aud.rate, "rest")
    rec.publish(t, rec.arrival(FX_SOURCE, rig.aud.quotes.quote))


def replay(db, raw, segments, orders=(BUY,), *, pin=None, **changes):
    options = {**OPTIONS, **changes}
    if pin is None:
        pin = scenario_pin(raw, segments, orders, **options)
    return run(db, segments, PublishedEvidence(raw, pin), orders, mode="new", **options)


def rows(db):
    with db.connect() as conn:
        query = select(journal.entries.c.record).order_by(journal.entries.c.sequence)
        return [json.loads(raw) for raw in conn.scalars(query)]


def refuse(db, *args, **kwargs):
    with pytest.raises(ValueError):
        replay(db, *args, **kwargs)
    assert not inspect(db).get_table_names()


@pytest.mark.parametrize("fault", [
    "historical", "version", "extra", "seq", "boolean", "transport", "snapshot",
    "missing_trade", "missing_arrival", "missing_publication", "missing_sample", "twice",
    "future", "trade_time", "identity", "spelling", "quantity", "inactive", "price",
    "quote_ref", "trade_ref", "arrival_ref", "quote_late", "trade_late", "backwards",
    "primary", "depth", "converted", "unpublished", "noncanonical", "duplicate_key",
    "both_quotes", "both_rates", "float_id",
])
def test_repinning_bad_evidence_cannot_create_a_ledger(trial, fault):
    rig, rec, db = trial
    for t in (T, T + 300):
        tick(rig, rec, t)
        rec.sample(t, orders_known=True)
    data = json.loads(rec.export())
    events = data["events"]
    trade, arrival, publication, sample = events[4:]
    frame = sample["frame"]
    selected = frame["symbols"][BTC]
    if fault.startswith("missing_"):
        events.remove(dict(trade=trade, arrival=arrival, publication=publication,
                           sample=sample)[fault[8:]])
    elif fault == "both_quotes":
        frame["aud"]["quote"]["ask_qty"] = arrival["quote"]["ask_qty"] = "101"
    elif fault == "both_rates":
        frame["aud"]["trade"]["aud_per_usdt"] = trade["rate"]["aud_per_usdt"] = "1.49950"
        for item in frame["symbols"].values():
            item["price"]["indicative_aud"] += "0"
    elif fault == "twice":
        events.insert(-1, publication.copy())
    elif fault == "quote_late":
        events[-2:] = [sample, publication]
        sample["quote_ref"] = 8
    elif fault == "trade_late":
        events[-4:] = [arrival, publication, sample, trade]
        publication["arrival"] = 5
        sample.update(trade_ref=8, quote_ref=6)
    elif fault == "unpublished":
        events.pop(-2)
        sample["quote_ref"] = 3
    else:
        changes = {
            "historical": (data, "source", "historical"),
            "version": (data, "version", "provider-decisions-v1"),
            "extra": (arrival, "untrusted", "private"),
            "float_id": (sample, "conflict_id", -1.0),
            "boolean": (sample, "rest_observing", 1),
            "transport": (trade, "transport", "unrecognised"),
            "snapshot": (trade, "snapshot", True),
            "future": (trade["rate"], "received_ms", T + 301),
            "trade_time": (trade["rate"], "trade_ms", T + 299),
            "identity": (frame["aud"]["trade"], "trade_id", 1),
            "spelling": (trade["rate"], "aud_per_usdt", "1.499500"),
            "quantity": (arrival["quote"], "bid_qty", "101"),
            "inactive": (sample, "rest_observing", False),
            "price": (trade["rate"], "aud_per_usdt", "1.4994"),
            "quote_ref": (sample, "quote_ref", 3),
            "trade_ref": (sample, "trade_ref", 1),
            "arrival_ref": (publication, "arrival", 2),
            "backwards": (trade, "at_ms", T - 1),
            "primary": (selected["selected"], "price", "99"),
            "depth": (selected["book"], "sha256", "0" * 64),
            "converted": (selected["price"], "indicative_aud", "149"),
        }
        if fault in changes:
            target, key, value = changes[fault]
            target[key] = value
    # Re-number after an edit so ordinal checks alone cannot detect the corruption.
    for i, event in enumerate(events, 1):
        event["seq"] = i
    if fault == "seq":
        sample["seq"] -= 1
    raw = encode(data).encode("ascii")
    if fault == "noncanonical":
        raw += b" "
    if fault == "duplicate_key":
        raw = b'{"source":"synthetic",' + raw[1:]
    refuse(db, raw, rig.segments())


@pytest.mark.parametrize("change", [
    "archives", "recording", "stop", "order", "tick", "costs", "rules",
])
def test_pin_covers_each_input_even_when_new_scenario_would_be_valid(trial, change):
    rig, rec, db = trial
    tick(rig, rec)
    rec.sample(T, orders_known=True)
    raw, segments, orders = rec.export(), rig.segments(), (BUY,)
    pin = scenario_pin(raw, segments, orders, **OPTIONS)
    if change == "archives":
        segments.reverse()
    if change == "recording":
        raw = raw.replace(b'"orders_known":true', b'"orders_known":false')
    if change == "order":
        orders = (replace(BUY, order_id="changed"),)
    options = {
        "stop": dict(stop_ms=T), "tick": dict(fx_tick=Decimal(".0001")),
        "costs": dict(costs=Costs(latency_ms=251)),
        "rules": dict(rules={**OPTIONS["rules"], BTC: replace(rules(BTC), minimum=Decimal("6"))}),
    }.get(change, {})
    assert pin != scenario_pin(raw, segments, orders, **{**OPTIONS, **options})
    refuse(db, raw, segments, orders, pin=pin, **options)


def test_v1_and_v2_cannot_substitute_for_each_other(trial):
    rig, rec, db = trial
    tick(rig, rec)
    old = Recorder(Feeds(rig.candles, rig.reference, rig.aud, rig.depth))
    for recorder in (old, rec):
        recorder.sample(T, orders_known=True)
    segments = rig.segments()
    refuse(db, old.export(), segments)
    with pytest.raises(ValueError):
        run(db, segments, rec.export(), (BUY,), mode="new", **OPTIONS)
    assert not inspect(db).get_table_names()


@pytest.mark.parametrize("gap", ["request", "quote", "late", "on_time"])
def test_nearby_decision_cannot_cover_a_missing_instant(trial, gap):
    rig, rec, db = trial
    tick(rig, rec)
    rec.sample(T, orders_known=True)
    if gap != "request":
        quote = save_quote(rig.db, replace(rig.aud.quotes.quote, received_ms=T + 1, event_ms=T + 1))
        arrival = rec.arrival(FX_SOURCE, quote)
        if gap == "late":
            rec.sample(T + 1, orders_known=True)
        rig.aud.quotes.quote = quote
        rec.publish(T + (2 if gap == "late" else 1), arrival)
        if gap == "on_time":
            rec.sample(T + 1, orders_known=True)
    tick(rig, rec, T + 3)
    rec.sample(T + 3, orders_known=True)
    orders = (replace(BUY, decision_ms=T + 1),) if gap == "request" else ()
    if gap == "on_time":
        replay(db, rec.export(), rig.segments(), orders)
        assert [r["at_ms"] for r in rows(db)] == [T, T + 1, T + 3]
    else:
        refuse(db, rec.export(), rig.segments(), orders)


def accept(rig, rec, rate, transport, when):
    asyncio.run(rig.aud.accept(rate, transport))
    if transport == "rest":
        rig.aud.state = "observing"
    else:
        rig.aud.stream_state = "observing"
    rec.trade(when, rate, transport)


def quote_at(rig, rec, t):
    quote = save_quote(rig.db, AudQuote(t, t, "1.499", "1.500", "100", "100"))
    rig.aud.quotes.quote, rig.aud.quotes.state = quote, "observing"
    rec.publish(t, rec.arrival(FX_SOURCE, quote))


@pytest.mark.parametrize("first", ["rest", "stream"])
def test_equal_receipts_prefer_rest_and_cannot_look_ahead_within_a_millisecond(trial, first):
    rig, rec, db = trial
    rig.tick(T, include_aud=False)
    rate = AudRate(1, T, T, "1.4995")
    for transport in (first, "stream" if first == "rest" else "rest"):
        current = rate if transport == "rest" else replace(rate, aud_per_usdt="1.49950")
        accept(rig, rec, current, transport, T)
    quote_at(rig, rec, T)
    rec.sample(T, orders_known=True)
    # A new equal-value spelling after this decision cannot change its reference.
    accept(rig, rec, replace(rate, aud_per_usdt="1.499500"), "rest", T)
    rig.tick(T + 300, include_aud=False)
    rec.sample(T + 300, orders_known=True)
    raw = rec.export()
    samples = [e for e in json.loads(raw)["events"] if e["kind"] == "sample"]
    assert [e["trade_ref"] for e in samples] == [1 if first == "rest" else 2, 6]
    assert [e["frame"]["aud"]["trade"]["aud_per_usdt"] for e in samples] == [
        "1.4995", "1.499500",
    ]
    replay(db, raw, rig.segments())
    assert rows(db)[1]["outcome"]["status"] == "filled"


@pytest.mark.parametrize("limit", [65_000, 300_000])
def test_delayed_confirmation_does_not_move_receipt_or_trade_age_limit(trial, limit):
    rig, rec, db = trial
    tick(rig, rec)
    rec.sample(T, orders_known=True)
    received = T + (1_000 if limit == 65_000 else 299_000)
    accepted = received + 100
    accept(rig, rec, replace(rig.aud.rate, received_ms=received), "rest", accepted)
    last = received + limit if limit == 65_000 else T + limit
    for now in (last, last + 1):
        rig.tick(now, include_aud=False)
        quote_at(rig, rec, now)
        rec.sample(now, orders_known=True)
    replay(db, rec.export(), rig.segments(), (replace(BUY, decision_ms=last + 1),))
    _, exact, expired = rows(db)
    assert not exact["evidence_errors"] and exact["observation"]["trade_id"] == 1
    assert expired["observation"]["conversion_basis"] == "quote_midpoint"
    assert "unqualified_conversion" in expired["decision"]["reasons"]


@pytest.mark.parametrize(("fault", "reason"), [
    ("identity", "aud_disagreement"), ("venues", "aud_disagreement"),
    ("unknown", "unknown_orders"), ("midpoint", "unqualified_conversion"),
])
def test_complete_history_preserves_provider_vetoes_at_fill(trial, fault, reason):
    rig, rec, db = trial
    tick(rig, rec)
    rec.sample(T, orders_known=True)
    t = T + 300
    tick(rig, rec, t)
    if fault == "identity":
        rig.aud.conflict_id = rig.aud.highest.trade_id
    if fault == "venues":
        book = replace(rig.aud.quotes.quote, bid="1.59", ask="1.591")
        rig.aud.book.state = "observing"
        rig.aud.book.quote = save_quote(rig.db, book, IR)
        rec.publish(t, rec.arrival(IR, book))
    if fault == "midpoint":
        rig.aud.state = "reconnecting"
    rec.sample(t, orders_known=fault != "unknown")
    if fault in ("identity", "venues"):
        wrong = json.loads(rec.export())
        wrong["events"][-1]["frame"]["aud"]["conflict"] = "low=invalid,high=invalid"
        refuse(db, encode(wrong).encode("ascii"), rig.segments())
    result = replay(db, rec.export(), rig.segments())
    before, after = rows(db)
    assert before["decision"]["status"] == "reserved"
    assert reason in after["outcome"]["reasons"]
    assert result["state"]["account"] == before["before"]


@pytest.mark.parametrize("quote_source", [FX_SOURCE, IR])
def test_backup_trade_requires_a_second_venue_even_with_a_new_receipt(trial, quote_source):
    rig, rec, db = trial
    venue = next(worker for worker in rig.aud.venues if worker.source == IR)
    for t in (T, T + 300):
        rig.tick(t, backup_quote=quote_source == IR)
        rec.trade(t, rig.aud.rate, "rest")
        rig.aud.state = "reconnecting"
        venue.trade = VenueTrade(IR, "USDTAUD", str(UUID(int=T)), T, t, "1.4994", "10")
        save_trade(rig.db, venue.trade)
        venue.state = "observing"
        rec.trade(t, venue.trade, "rest")
        feed = rig.aud.quotes if quote_source == FX_SOURCE else rig.aud.book
        rec.publish(t, rec.arrival(quote_source, feed.quote))
        rec.sample(t, orders_known=True)
    replay(db, rec.export(), rig.segments())
    first, second = rows(db)
    if quote_source == IR:
        assert first["observation"]["conversion_basis"] == "quote_midpoint"
        assert first["decision"]["status"] == "rejected"
    else:
        assert second["observation"]["trade_source"] == IR
        assert second["outcome"]["status"] == "filled"


@pytest.mark.parametrize("fault", [
    "reused", "unlogged", "order", "policy", "stream_repeat", "cleared_conflict",
])
def test_failed_capture_cannot_export_its_earlier_good_prefix(trial, fault):
    rig, rec, _ = trial
    tick(rig, rec)
    if fault == "cleared_conflict":
        rig.aud.conflict_id = rig.aud.highest.trade_id
    rec.sample(T, orders_known=True)
    with pytest.raises(ValueError):
        if fault == "cleared_conflict":
            rig.aud.conflict_id = -1
            rec.sample(T + 1, orders_known=True)
        elif fault == "reused":
            rec.publish(T, 2)
        elif fault == "unlogged":
            rig.aud.rate = replace(rig.aud.rate, received_ms=T + 1)
            rec.sample(T + 1, orders_known=True)
        elif fault == "order":
            rec.sample(T, orders_known=True)
        elif fault == "policy":
            rig.aud.quotes.enabled = False
            rec.sample(T + 1, orders_known=True)
        else:
            rec.trade(T, rig.aud.rate, "stream")
            rec.trade(T, rig.aud.rate, "stream")
    with pytest.raises(ValueError):
        rec.export()


def test_conflicting_identity_stays_blocked_until_a_higher_trade(trial):
    rig, rec, db = trial
    tick(rig, rec)
    rig.aud.conflict_id = rig.aud.highest.trade_id
    rec.sample(T, orders_known=True)
    rec.sample(T + 1, orders_known=True)
    tick(rig, rec, T + 300)
    rec.sample(T + 300, orders_known=True)
    orders = (BUY, replace(BUY, order_id="recovered", decision_ms=T + 300))
    data = json.loads(rec.export())
    data["events"][-1]["conflict_id"] = -1
    refuse(db, encode(data).encode("ascii"), rig.segments(), orders)
    replay(db, rec.export(), rig.segments(), orders)
    conflict, repeated, recovered = rows(db)
    assert "aud_disagreement" in conflict["decision"]["reasons"]
    assert "aud_disagreement" in repeated["evidence_errors"]
    assert recovered["decision"]["status"] == "reserved"


def test_disconnected_high_trade_prevents_using_a_reconfirmed_older_trade(trial):
    rig, rec, db = trial
    tick(rig, rec)
    rec.sample(T, orders_known=True)
    t = T + 300
    rig.tick(t, include_aud=False)
    accept(rig, rec, AudRate(2, t, t, "1.4995"), "stream", t)
    rig.aud.stream_state = "retry"
    accept(rig, rec, replace(rig.aud.rate, received_ms=t), "rest", t)
    rec.sample(t, orders_known=True)
    replay(db, rec.export(), rig.segments())
    after = rows(db)[1]
    assert after["observation"]["trade_ref"] is None
    assert "unqualified_conversion" in after["outcome"]["reasons"]


def test_same_ms_pending_secondary_quote_is_a_gap_even_if_kraken_wins(trial):
    rig, rec, db = trial
    tick(rig, rec)
    quote = save_quote(rig.db, rig.aud.quotes.quote, IR)
    arriving = rec.arrival(IR, quote)
    rec.sample(T, orders_known=True)
    rig.aud.book.state, rig.aud.book.quote = "observing", quote
    rec.publish(T, arriving)
    refuse(db, rec.export(), rig.segments())


@pytest.mark.parametrize("during_close", [False, True])
def test_disconnected_quote_stays_unavailable_until_a_new_publication(trial, during_close):
    rig, rec, db = trial
    tick(rig, rec)
    rec.sample(T, orders_known=True)
    feed = rig.aud.quotes
    feed.quote = None
    if not during_close:
        feed.state = "retry"
    rec.sample(T + 1, orders_known=True)
    tick(rig, rec, T + 300)
    rec.sample(T + 300, orders_known=True)
    raw = rec.export()
    data = json.loads(raw)
    # Forge a return to observing with the old quote before a new publication.
    previous = data["events"][3]
    again = {**previous, "seq": 6, "at_ms": T + 2,
             "frame": {**previous["frame"], "at_ms": T + 2}}
    data["events"].insert(5, again)
    for event in data["events"][6:]:
        event["seq"] += 1
        for key in ("arrival", "trade_ref", "quote_ref"):
            if key in event:
                event[key] += 1
    refuse(db, encode(data).encode("ascii"), rig.segments())
    replay(db, raw, rig.segments(), ())
    first, down, back = rows(db)
    assert "unqualified_conversion" in down["evidence_errors"]
    assert down["observation"]["quote_ref"] is None
    assert back["observation"]["quote_ref"] > first["observation"]["quote_ref"]
    assert not back["evidence_errors"]


def test_one_archive_cannot_supply_the_other_archives_missing_aud_rows(trial):
    rig, rec, db = trial
    rig.tick(T, include_aud=False)
    incomplete = capture(rig.db, BTC, T, T + 1)
    accept(rig, rec, AudRate(1, T, T, "1.4995"), "rest", T)
    quote_at(rig, rec, T)
    rec.sample(T, orders_known=True)
    segments = rig.segments()
    refuse(db, rec.export(), [incomplete, segments[1]])
    replay(db, rec.export(), segments)
    assert rows(db)[0]["decision"]["status"] == "reserved"


def test_confirmation_cannot_regress_on_the_same_transport(trial):
    rig, rec, _ = trial
    tick(rig, rec)
    rec.sample(T, orders_known=True)
    rec.trade(T + 2, replace(rig.aud.rate, received_ms=T + 2), "rest")
    with pytest.raises(ValueError):
        rec.trade(T + 3, replace(rig.aud.rate, received_ms=T + 1), "rest")
    with pytest.raises(ValueError):
        rec.export()


def test_rest_reconnection_needs_a_new_confirmation_even_when_old_trade_is_fresh(trial):
    rig, rec, db = trial
    tick(rig, rec)
    rec.sample(T, orders_known=True)
    rig.aud.state = "reconnecting"
    rec.sample(T + 1, orders_known=True)
    # A successful poll can publish before the observing audit finishes.
    current = replace(rig.aud.rate, received_ms=T + 2)
    asyncio.run(rig.aud.accept(current, "rest"))
    rec.trade(T + 2, current, "rest")
    rec.sample(T + 2, orders_known=True)
    rig.aud.state = "observing"
    rec.sample(T + 3, orders_known=True)
    rig.tick(T + 300, include_aud=False)
    rec.sample(T + 300, orders_known=True)
    orders = (replace(BUY, decision_ms=T + 3),)
    data = json.loads(rec.export())
    data["events"].pop(5)
    for event in data["events"][5:]:
        event["seq"] -= 1
        if event["trade_ref"]:
            event["trade_ref"] = 1
            event["frame"]["aud"]["trade"]["received_ms"] = T
    refuse(db, encode(data).encode("ascii"), rig.segments(), orders)
    replay(db, rec.export(), rig.segments(), orders)
    assert rows(db)[-1]["outcome"]["status"] == "filled"
