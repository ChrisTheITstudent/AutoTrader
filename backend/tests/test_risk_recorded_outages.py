"""Offline replay of simultaneous primary and OKX loss on both instruments."""

import asyncio
import json
from decimal import Decimal

import pytest
from paper_sql_probe import _interrupt_write
from provider_rig import SYMBOLS, Rig, T
from saved_risk_probe import read_ledger

from app.db import make_engine
from app.market_data.aud_reference import FX_SOURCE
from app.market_data.reference_models import (
    PAIRS,
    PRIMARY,
    SECONDARY,
    TERTIARY,
    PriceObservation,
)
from app.market_data.reference_storage import save_reference
from app.paper.history import LimitDecision
from app.paper.venue import Limit
from app.risk.engine import run
from app.risk.publications import PublicationRecorder, PublishedEvidence, scenario_pin
from app.risk.recording import Feeds, Recorder
from scripts.risk_demo import rules


def record_outage(rig, kraken, published):
    feeds = Feeds(rig.candles, rig.reference, rig.aud, rig.depth)
    recorder = PublicationRecorder(feeds) if published else Recorder(feeds)

    def tick(t):
        rig.tick(t)
        if published:
            recorder.trade(t, rig.aud.rate, "rest")
            recorder.publish(t, recorder.arrival(FX_SOURCE, rig.aud.quotes.quote))

    for symbol in SYMBOLS:
        base, pair, *_ = PAIRS[symbol]
        okx = rig.reference.tertiary_workers[symbol]
        okx.state = "observing"
        okx.observation = PriceObservation(
            TERTIARY, symbol, f"{base}-USDT", base, "USDT", "aggregate_trade", 1, T, T, "100"
        )
        save_reference(rig.db, okx.observation)
        if kraken:
            worker = rig.reference.workers[symbol]
            worker.state = "observing"
            worker.metadata_until = float("inf")
            worker.observation = PriceObservation(
                SECONDARY, symbol, pair, base, "USDT", "trade", 1, T, T, "100"
            )
            save_reference(rig.db, worker.observation)
    tick(T)
    recorder.sample(T, orders_known=True)

    # Keep valid execution depth and conversion prices while losing both trade feeds.
    tick(T + 300)
    rig.micro.state = "reconnecting"
    for worker in rig.reference.tertiary_workers.values():
        worker.state = "reconnecting"
    for offset in (300, 15_000, 15_001):
        asyncio.run(rig.reference.step(T + offset))
        recorder.sample(T + offset, orders_known=True)

    # Primary returns at +16s. Check the last blocked millisecond and first permitted one.
    for offset in (16_000, 20_999, 21_000, 21_300):
        tick(T + offset)
        recorder.sample(T + offset, orders_known=True)
    return recorder.export()


def check_restart(path, args, options, reference, expected):
    db = make_engine(f"sqlite:///{path}")

    def replay(mode):
        return run(db, *args, mode=mode, **options)

    try:
        # Roll back both the aborted fill and the new refusal at +300 ms.
        _interrupt_write(db, lambda: replay("new"), 2, after_commit=False)
        assert read_ledger(db)[1] == reference[1][:1]
        # Lose the reply on the final blocked millisecond of primary recovery.
        _interrupt_write(db, lambda: replay("resume"), 6, after_commit=True)
        tip, rows = read_ledger(db)
        assert rows == reference[1][:6] and json.loads(rows[-1].record)["at_ms"] == T + 20_999
        assert json.loads(tip.state)["pending"] is None
        assert replay("resume") == replay("verify") == expected
        assert read_ledger(db) == reference
    finally:
        db.dispose()


@pytest.mark.parametrize("published", [False, True], ids=["v1", "v2"])
@pytest.mark.parametrize("symbol", SYMBOLS)
@pytest.mark.parametrize("kraken", [True, False], ids=["with-kraken", "okx-only"])
def test_recorded_dual_outage_blocks_fill_and_reentry_until_primary_recovers(
    tmp_path, symbol, kraken, published
):
    rig = Rig()
    db = make_engine(f"sqlite:///{tmp_path / 'outage.db'}")
    try:
        tape = record_outage(rig, kraken, published)
        orders = tuple(
            LimitDecision(f"buy-{ms}", symbol, "buy", "0.06", T + ms, Limit("100", "FOK"))
            for ms in (0, 300, 15_000, 15_001, 16_000, 20_999, 21_000)
        )
        segments = rig.segments()
        options = dict(rules={s: rules(s) for s in SYMBOLS}, fx_tick=Decimal(".00001"))
        if published:
            tape = PublishedEvidence(tape, scenario_pin(tape, segments, orders, **options))
        args = segments, tape, orders
        result = run(db, *args, mode="new", **options)
        reference = read_ledger(db)
        assert run(db, *args, mode="verify", **options) == result
        rows = [json.loads(row.record) for row in reference[1]]
        if published:
            check_restart(tmp_path / "recovered.db", args, options, reference, result)
    finally:
        rig.close()
        db.dispose()

    start, loss, last, expired, returned, held, recovered, fill = rows
    assert start["decision"]["status"] == "reserved"
    reasons = [f"{s}:primary_unavailable" for s in SYMBOLS]
    assert loss["outcome"]["status"] == "rejected"
    assert loss["outcome"]["reasons"] == reasons
    for row in (loss, last, expired, returned, held):
        assert row["decision"]["status"] == "rejected"
        assert row["decision"]["reasons"] == reasons
    for s in SYMBOLS:
        backups = start["observation"]["references"][s]["eligible_backups"]
        assert backups == ([SECONDARY, TERTIARY] if kraken else [TERTIARY])
        for row in (loss, last):
            ref = row["observation"]["references"][s]
            assert not ref["primary_fresh"]
            assert ref["eligible_backups"] == ([SECONDARY] if kraken else [])
            assert ref["selected_source"] == (SECONDARY if kraken else None)
        assert expired["observation"]["reference_states"][s] == "unavailable"
        if kraken:
            assert expired["observation"]["backup_qualification"][s][SECONDARY] == "receipt_stale"
        for row in (returned, held):
            assert row["observation"]["reference_states"][s] == "recovering"
            assert row["observation"]["references"][s]["primary_fresh"]
        assert recovered["observation"]["references"][s]["selected_source"] == PRIMARY
    assert all(row["before"] == start["before"] for row in rows)
    assert Decimal(start["before"]["fees_aud"]) == 0
    assert recovered["at_ms"] == T + 21_000 and fill["at_ms"] == T + 21_300
    assert recovered["decision"]["status"] == "reserved"
    assert fill["outcome"]["status"] == "filled"
    assert result["state"]["account"]["cash_aud"] == "40.98199100"
    assert result["state"]["account"]["positions"][symbol]["quantity"] == "0.06"
