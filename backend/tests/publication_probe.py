"""Exercise synthetic publication evidence on SQLite and disposable Compose PostgreSQL."""

import asyncio
import json
from dataclasses import replace
from decimal import Decimal
from itertools import pairwise

from paper_sql_probe import _interrupt_write
from provider_rig import BTC, ETH, SYMBOLS, Rig, T
from saved_risk_probe import ORDERS, TIMES, check_reference, disposable_schema, read_ledger
from sqlalchemy import event, inspect

from app.db import make_engine
from app.market_data.archive import capture
from app.market_data.aud_quote import AudQuote, save_quote
from app.market_data.aud_reference import FX_SOURCE, AudRate
from app.market_data.aud_venues import MAX_RECEIPT_AGE_MS
from app.paper.history import LimitDecision, encode
from app.paper.venue import Limit
from app.risk.engine import run
from app.risk.publications import PublicationRecorder, PublishedEvidence, scenario_pin
from app.risk.recording import Feeds, Recorder
from scripts.risk_demo import rules

OPTIONS = dict(rules={s: rules(s) for s in SYMBOLS}, fx_tick=Decimal("0.00001"))


def record(*, snapshot=False, cuts=None):
    rig = Rig()
    try:
        aud = rig.aud
        feeds = Feeds(rig.candles, rig.reference, aud, rig.depth)
        current, legacy = PublicationRecorder(feeds), Recorder(feeds)
        start = TIMES[0] - MAX_RECEIPT_AGE_MS - 1000
        first = AudRate(1, start, start, "1.4995")
        asyncio.run(aud.accept(first, "stream", snapshot))
        aud.stream_state = "observing"
        current.trade(start, first, "stream", snapshot=snapshot)
        # The archived receipt is expired at every decision. Reconfirmation
        # changes the spelling and receipt but cannot restart the trade clock.
        later = replace(first, received_ms=TIMES[0], aud_per_usdt="1.499500")
        asyncio.run(aud.accept(later, "rest"))
        aud.state = "observing"
        current.trade(TIMES[0], later, "rest")
        for i, t in enumerate(TIMES):
            rig.tick(t, ask={5: 90, 9: 160, 10: 160, 12: 210}.get(i, 100), include_aud=False)
            if i == 10:
                rig.candles.prices.pop(BTC)
            quote = AudQuote(t, t, "1.499", "1.500", "100", "100")
            arrival = current.arrival(FX_SOURCE, quote)
            aud.quotes.quote = save_quote(rig.db, quote)
            aud.quotes.state = "observing"
            current.publish(t, arrival)
            current.sample(t, orders_known=i != 2)
            legacy.sample(t, orders_known=i != 2)
        segments = [
            capture(rig.db, symbol, left, right)
            for symbol in SYMBOLS
            for left, right in pairwise((start, *(cuts or {}).get(symbol, ()), TIMES[-1] + 1))
        ]
        return current.export(), legacy.export(), segments
    finally:
        rig.close()


def partial_case(cancel, capacity):
    rig = Rig(best_ask_qty="0.06", fx_ask_qty=capacity)
    try:
        rec = PublicationRecorder(Feeds(rig.candles, rig.reference, rig.aud, rig.depth))
        rig.tick(T)
        rec.trade(T, rig.aud.rate, "rest")
        rec.publish(T, rec.arrival(FX_SOURCE, rig.aud.quotes.quote))
        rec.sample(T, orders_known=True)
        for t in (T + 300, T + 600):
            rig.tick(t, include_aud=False)
            # A reconfirmed trade does not replenish the conversion quote.
            asyncio.run(rig.aud.accept(replace(rig.aud.rate, received_ms=t), "rest"))
            rec.trade(t, rig.aud.rate, "rest")
            rec.sample(t, orders_known=True)
        raw, segments = rec.export(), rig.segments()
    finally:
        rig.close()
    orders = (
        LimitDecision("first", BTC, "buy", "0.061", T, Limit("100", "IOC", T + cancel)),
        LimitDecision("next", ETH, "buy", "0.06", T + 300, Limit("100", "FOK")),
    )
    # Keep every possible IOC lot above the stressed exit minimum.
    venue = replace(OPTIONS["rules"][BTC], min_qty=Decimal("0.051"))
    options = {**OPTIONS, "rules": {**OPTIONS["rules"], BTC: venue}}
    return raw, segments, orders, options


def late_quote(raw):
    # A publication in the same millisecond but after the second fill's
    # sample must invalidate the entire input before the first ledger write.
    log = json.loads(raw)
    events = log["events"]
    i = next(i for i, e in enumerate(events) if e["kind"] == "sample" and e["at_ms"] == TIMES[4])
    publication, sample = events[i - 1], events[i]
    assert publication["kind"] == "publish" and publication["at_ms"] == sample["at_ms"]
    events[i - 1], events[i] = sample, publication
    sample["seq"], publication["seq"] = publication["seq"], sample["seq"]
    sample["quote_ref"] = publication["seq"]
    return encode(log).encode("ascii")


def pinned(raw, segments, orders):
    return PublishedEvidence(raw, scenario_pin(raw, segments, orders, **OPTIONS))


def refused(db, segments, evidence, orders, mode):
    # A rolled-back mutation could otherwise pass the final state comparison.
    def reject_writes(conn, cursor, statement, parameters, context, many):
        if context.isddl or context.isinsert or context.isupdate or context.isdelete:
            raise AssertionError("attempted a ledger write with unverified evidence")

    event.listen(db, "before_cursor_execute", reject_writes)
    try:
        run(db, segments, evidence, orders, mode=mode, **OPTIONS)
    except ValueError as exc:
        return str(exc)
    finally:
        event.remove(db, "before_cursor_execute", reject_writes)
    raise AssertionError("invalid publication replay succeeded")


def compare_publications(root, database=None):
    raw, legacy, segments = record()
    changed, same_legacy, same_segments = record(snapshot=True)
    assert segments == same_segments and legacy == same_legacy and raw != changed
    pin = scenario_pin(raw, segments, ORDERS, **OPTIONS)
    saved = root / "publications.json"
    saved.write_bytes(raw)

    def replay(db, mode):
        return run(db, segments, PublishedEvidence(saved.read_bytes(), pin),
                   ORDERS, mode=mode, **OPTIONS)

    baseline = make_engine(f"sqlite:///{root / 'publication-baseline.db'}")
    try:
        result = replay(baseline, "new")
        reference = read_ledger(baseline)
        check_reference(result, reference[1])
        manifest = json.loads(reference[0].manifest)
        assert manifest["scenario_sha256"] == pin and manifest["source"] == "synthetic"
        assert manifest["policy"].endswith("/provider-decisions-v2")
        samples = [e for e in json.loads(raw)["events"] if e["kind"] == "sample"]
        for i, row in enumerate(reference[1]):
            observation = json.loads(row.record)["observation"]
            assert observation["sample_seq"] == samples[i]["seq"]
            assert observation["trade_ref"] == samples[i]["trade_ref"] == 2
            assert observation["quote_ref"] == samples[i]["quote_ref"]
        assert replay(baseline, "verify") == result
    finally:
        baseline.dispose()

    def recover(db):
        # Neither a v1 recording of the same samples nor a newly pinned plan
        # with a request between samples may even create a ledger.
        gap = (replace(ORDERS[0], decision_ms=TIMES[0] + 1), *ORDERS[1:])
        assert refused(db, segments, legacy, ORDERS, "new") == "inconsistent provider evidence"
        refused(db, segments, pinned(late_quote(raw), segments, ORDERS), ORDERS, "new")
        refused(db, segments, pinned(raw, segments, gap), gap, "new")
        refused(db, segments, PublishedEvidence(changed, pin), ORDERS, "new")
        schema = db.get_execution_options().get("schema_translate_map", {}).get(None)
        assert inspect(db).get_table_names(schema=schema) == []

        _interrupt_write(db, lambda: replay(db, "new"), 2, after_commit=False)
        before = read_ledger(db)
        assert before[1] == reference[1][:1]
        assert json.loads(before[0].state)["pending"]["debit"] == "9.01800900"
        # The snapshot flag alone changed. Even a valid replacement pin must
        # not substitute this log once the original reservation is committed.
        refused(db, segments, PublishedEvidence(changed, pin), ORDERS, "resume")
        reason = refused(db, segments, pinned(changed, segments, ORDERS), ORDERS, "resume")
        assert reason == "risk ledger input mismatch"
        assert read_ledger(db) == before
        _interrupt_write(db, lambda: replay(db, "resume"), 2, after_commit=True)
        assert read_ledger(db)[1] == reference[1][:2]
        assert replay(db, "resume") == result
        assert replay(db, "verify") == result
        assert read_ledger(db) == reference
        print(db.dialect.name, "publication refusals, fill recovery and sealed replay verified")

    recovery = make_engine(f"sqlite:///{root / 'publication-recovery.db'}")
    try:
        recover(recovery)
    finally:
        recovery.dispose()
    if database is not None:
        recover(disposable_schema(database))
