"""Provider decisions from real local policy code against a fully synthetic archive."""

import asyncio
import json
from dataclasses import replace
from decimal import Decimal
from uuid import UUID

import pytest
from provider_rig import BTC, ETH, SYMBOLS, Rig, T
from sqlalchemy import inspect, select

from app.db import make_engine
from app.market_data.aud_venues import IR, VenueTrade, save_trade
from app.market_data.reference_models import TERTIARY, PriceObservation
from app.paper.history import History, LimitDecision, encode
from app.paper.venue import Limit
from app.risk import journal
from app.risk.engine import run
from app.risk.limits import next_boundary_ms
from app.risk.reconcile import reconcile
from app.risk.recording import Feeds, Recorder, digest
from scripts.risk_demo import rules

BUY = LimitDecision("open", BTC, "buy", "0.06", T, Limit("100", "FOK"))
OPTIONS = dict(rules={s: rules(s) for s in SYMBOLS}, fx_tick=Decimal(".00001"))


@pytest.fixture
def rig():
    feed = Rig()
    try:
        yield feed
    finally:
        feed.close()


@pytest.fixture
def db(tmp_path):
    ledger = make_engine(f"sqlite:///{tmp_path / 'risk.db'}")
    try:
        yield ledger
    finally:
        ledger.dispose()


def start(rig):
    return Recorder(Feeds(rig.candles, rig.reference, rig.aud, rig.depth))


def rows(db):
    with db.connect() as conn:
        return [json.loads(r.record) for r in conn.execute(
            select(journal.entries).order_by(journal.entries.c.sequence)
        )]


def play(db, rig, recorder, orders=(BUY,)):
    args = (db, rig.segments(), recorder.export(), orders)
    result = run(*args, mode="new", **OPTIONS)
    db.dispose()
    assert run(*args, mode="verify", **OPTIONS) == result
    return result


def okx(rig, t, price):
    worker = rig.reference.tertiary_workers[BTC]
    worker.state = "observing"
    worker.observation = PriceObservation(
        TERTIARY, BTC, "BTC-USDT", "BTC", "USDT", "aggregate_trade", 100, t, t, price
    )
    asyncio.run(rig.reference.step(t))


def backup_trade(rig, t):
    worker = next(w for w in rig.aud.venues if w.source == IR)
    worker.state = "observing"
    worker.trade = VenueTrade(
        IR, "USDTAUD", str(UUID(int=t)), t, t, "1.4994", "10"
    )
    save_trade(rig.db, worker.trade)
    rig.aud.state = "reconnecting"


def test_record_reconcile_and_retry_preserve_exact_results(rig, db):
    recorder = start(rig)
    for i in range(4):
        t = T + i * 300
        rig.tick(t)
        okx(rig, t, "100")
        recorder.sample(t, orders_known=True)
    sell = LimitDecision("exit", BTC, "sell", "0.06", T + 600, Limit("99.99", "FOK"))
    orders = (BUY, sell)
    result = play(db, rig, recorder, orders)
    assert result["state"]["account"]["cash_aud"] == "49.95711438"
    assert result == run(db, rig.segments(), recorder.export(), orders, mode="resume", **OPTIONS)
    records = rows(db)
    assert len(records) == 4
    assert records[0]["observation"]["references"][BTC]["eligible_backups"] == [TERTIARY]
    assert records[1]["observation"]["trade_id"] == 2
    assert records[1]["observation"]["qualified_until_ms"] == T + 300
    assert records[1]["outcome"]["status"] == "filled"
    assert len({r["observation"]["frame_sha256"] for r in records}) == 4
    assert all(r["policy"].endswith("/provider-decisions-v1") for r in records)


@pytest.mark.parametrize(("failure", "reason"), [
    ("veto", "aud_disagreement"),
    ("identity", "aud_disagreement"),
    ("midpoint_only", "unqualified_conversion"),
    ("disconnect", "unqualified_conversion"),
    ("bad_candle", "unqualified_conversion"),
    ("depth", "BTCUSDT:missing_reference"),
    ("price", "BTCUSDT:reference_disagreement"),
    ("unknown", "unknown_orders"),
])
def test_loss_of_permission_at_fill_cannot_charge_or_retry(rig, db, failure, reason):
    recorder = start(rig)
    rig.tick(T)
    recorder.sample(T, orders_known=True)
    t = T + 300
    rig.tick(t)
    if failure == "veto":
        rig.aud.book.state = "observing"
        rig.aud.book.quote = replace(rig.aud.quotes.quote, bid="1.59", ask="1.591")
    elif failure == "identity":
        rig.aud.conflict_id = rig.aud.highest.trade_id
    elif failure == "midpoint_only":
        rig.aud.state = "reconnecting"
    elif failure == "disconnect":
        rig.aud.quotes.state = "reconnecting"
    elif failure == "bad_candle":
        rig.candles.prices.pop(ETH)
    elif failure == "depth":
        rig.depth.workers[0].state = "synchronising"
    elif failure == "price":
        okx(rig, t, "102")
    recorder.sample(t, orders_known=failure != "unknown")
    rig.tick(t + 300)
    recorder.sample(t + 300, orders_known=True)
    result = play(db, rig, recorder)
    records = rows(db)
    assert records[0]["decision"]["status"] == "reserved"
    assert reason in records[1]["outcome"]["reasons"]
    assert result["state"]["account"] == records[0]["before"]
    assert result["state"]["pending"] is None


def test_only_reference_backup_and_recovery_hold_never_supply_execution(rig, db):
    recorder = start(rig)
    rig.tick(T)
    okx(rig, T, "100")
    rig.micro.state = "reconnecting"
    asyncio.run(rig.reference.step(T))
    recorder.sample(T, orders_known=True)
    for offset in (300, 5299, 5300):
        t = T + offset
        rig.tick(t)
        recorder.sample(t, orders_known=True)
    orders = tuple(replace(BUY, decision_ms=T + x, order_id=f"order{x}")
                   for x in (0, 300, 5299, 5300))
    play(db, rig, recorder, orders)
    records = rows(db)
    assert [r["observation"]["reference_states"][BTC] for r in records] == [
        "fallback", "fallback", "fallback", "primary"
    ]
    assert all("BTCUSDT:primary_unavailable" in r["decision"]["reasons"] for r in records[:3])
    assert records[-1]["decision"]["status"] == "reserved"


def test_price_freshness_cannot_extend_expired_reference_decision(rig, db):
    rig.tick(T)
    recorder = start(rig)
    for offset in (0, 2500, 2501):
        recorder.sample(T + offset, orders_known=True)
    play(db, rig, recorder, (replace(BUY, decision_ms=T + 2501),))
    records = rows(db)
    assert not records[1]["evidence_errors"]
    assert "BTCUSDT:primary_unavailable" in records[2]["decision"]["reasons"]


@pytest.mark.parametrize(("backup_quote", "backup_rate", "qualified"), [
    (True, False, True), (False, True, True), (True, True, False),
])
def test_quote_and_trade_are_different_evidence(rig, db, backup_quote, backup_rate, qualified):
    recorder = start(rig)
    for t in (T, T + 300):
        rig.tick(t, backup_quote=backup_quote)
        if backup_rate:
            backup_trade(rig, t)
        recorder.sample(t, orders_known=True)
    result = play(db, rig, recorder)
    sample = rows(db)[0]["observation"]
    assert sample["quote_source"] == (IR if backup_quote else "kraken_spot")
    if qualified:
        assert sample["trade_source"] == (IR if backup_rate else "kraken_spot")
        assert result["state"]["account"]["cash_aud"] == "40.98199100"
    else:
        assert sample["conversion_basis"] == "quote_midpoint"
        assert rows(db)[0]["decision"]["status"] == "rejected"


def test_disconnected_kraken_cannot_be_replaced_behind_archive_selector(rig, db):
    recorder = start(rig)
    rig.tick(T)
    recorder.sample(T, orders_known=True)
    rig.tick(T + 300, backup_quote=True)
    recorder.sample(T + 300, orders_known=True)
    result = play(db, rig, recorder)
    assert rows(db)[1]["observation"]["quote_source"] == IR
    assert "conversion_mismatch" in rows(db)[1]["outcome"]["reasons"]
    assert result["state"]["account"]["cash_aud"] == "50.00"


def test_outage_on_unowned_asset_cannot_hide_verified_loss_on_holding(rig, db):
    recorder = start(rig)
    for i, ask in enumerate((100, 100, 180, 100, 180)):
        t = T + 300 * i
        rig.tick(t, ask=ask)
        if i >= 2:
            rig.candles.prices.pop(ETH)
        recorder.sample(t, orders_known=True)
    result = play(db, rig, recorder)
    assert result["sequence"] == 4
    assert result["status"] == "stopped" and result["state"]["limits"]["stop_reason"] == "drawdown"
    assert result["state"]["account"]["positions"][BTC]["quantity"] == "0.06"
    assert rows(db)[-1]["observation"]["aligned_symbols"] == [BTC]


def test_point_sample_cannot_assume_midnight_continuity(rig, db):
    recorder = start(rig)
    midnight = next_boundary_ms(T)
    for t in (midnight - 1, midnight):
        rig.tick(t)
        recorder.sample(t, orders_known=True)
    play(db, rig, recorder, (replace(BUY, decision_ms=midnight),))
    assert "unknown_risk_state" in rows(db)[1]["decision"]["reasons"]


@pytest.mark.parametrize("corrupt", ["quote", "trade", "ladder", "primary", "alignment", "time"])
def test_reencoded_inconsistencies_abort_before_ledger_creation(rig, db, corrupt):
    recorder = start(rig)
    rig.tick(T)
    recorder.sample(T, orders_known=True)
    tape = json.loads(recorder.export())["tape"]
    frame = tape["frames"][0]
    ref = frame["symbols"][BTC]
    if corrupt == "quote":
        frame["aud"]["quote"]["ask_qty"] = "101"
    elif corrupt == "trade":
        frame["aud"]["trade"]["trade_id"] += 1
    elif corrupt == "ladder":
        ref["book"]["sha256"] = "a" * 64
    elif corrupt == "primary":
        ref["selected"]["price"] = "99"
    elif corrupt == "alignment":
        ref["price"]["indicative_aud"] = "150"
    else:
        ref["evaluated_ms"] = T + 1
    raw = encode(dict(tape=tape, sha256=digest(tape))).encode("ascii")
    with pytest.raises(ValueError, match="inconsistent provider evidence"):
        run(db, rig.segments(), raw, (BUY,), mode="new", **OPTIONS)
    assert not inspect(db).get_table_names()


@pytest.mark.parametrize("change", ["truncated", "digest", "empty", "trailing", "malformed"])
def test_malformed_recording_cannot_write(rig, db, change):
    recorder = start(rig)
    rig.tick(T)
    recorder.sample(T, orders_known=True)
    valid = recorder.export()
    raw = {"truncated": valid[:-1], "digest": valid.replace(b"100", b"101"),
           "empty": b"", "trailing": valid + b" ", "malformed": b"{}"}[change]
    with pytest.raises(ValueError, match="invalid provider recording"):
        run(db, rig.segments(), raw, (BUY,), mode="new", **OPTIONS)
    assert not inspect(db).get_table_names()


@pytest.mark.parametrize("failure", ["duplicate", "disabled", "relax", "config", "unknown"])
def test_failed_sample_poisons_partial_recording(rig, failure):
    recorder = start(rig)
    rig.tick(T)
    recorder.sample(T, orders_known=True)
    if failure == "disabled":
        rig.aud.book.enabled = False
    elif failure == "relax":
        rig.candles.stale_ms += 1
    elif failure == "config":
        rig.reference.max_deviation_bps = 30
    with pytest.raises(ValueError):
        recorder.sample(T if failure == "duplicate" else T + 1,
                        orders_known=1 if failure == "unknown" else True)
    with pytest.raises(ValueError, match="incomplete provider recording"):
        recorder.export()


def test_changed_capture_cannot_resume_or_downgrade_to_original_path(rig, db):
    recorder = start(rig)
    rig.tick(T)
    recorder.sample(T, orders_known=True)
    result = play(db, rig, recorder)
    assert result["status"] == "unresolved"
    segments = rig.segments()
    changed = start(rig)
    changed.sample(T, orders_known=False)
    with pytest.raises(ValueError, match="input mismatch"):
        run(db, segments, changed.export(), (BUY,), mode="resume", **OPTIONS)
    checks = reconcile(recorder.export(), segments, History(segments))
    with pytest.raises(ValueError, match="original provider recording"):
        run(db, segments, checks, (BUY,), mode="resume", **OPTIONS)
    assert len(rows(db)) == 1


def test_recorded_restart_does_not_consult_current_provider_state(rig, db):
    from threading import Event

    from sqlalchemy import event

    recorder = start(rig)
    for t in (T, T + 300):
        rig.tick(t)
        recorder.sample(t, orders_known=True)
    tape = recorder.export()
    args = (db, rig.segments(), tape, (BUY,))
    pause = Event()

    def interrupt(conn, cursor, statement, parameters, context, many):
        if "INSERT INTO risk_entries" in statement:
            pause.set()

    event.listen(db, "after_cursor_execute", interrupt)
    try:
        first = run(*args, mode="new", shutdown=pause, **OPTIONS)
    finally:
        event.remove(db, "after_cursor_execute", interrupt)
    assert first["status"] == "paused" and first["state"]["pending"]["debit"] == "9.01800900"
    db.dispose()
    rig.reference.decisions.clear()
    rig.aud.rate = rig.aud.quotes.quote = None
    rig.candles.prices.clear()
    assert recorder.export() == tape
    result = run(*args, mode="resume", **OPTIONS)
    assert result["state"]["account"]["positions"][BTC]["quantity"] == "0.06"
    assert result == run(*args, mode="verify", **OPTIONS)
    assert len(rows(db)) == 2 and rows(db)[1]["observation"]["reference_trade_ids"][BTC] == 2
    assert rows(db)[1]["outcome"]["status"] == "filled"


def test_missing_fill_frame_cannot_silently_skip_a_book(rig, db):
    recorder = start(rig)
    for t in (T, T + 300, T + 600):
        rig.tick(t)
        if t != T + 300:
            recorder.sample(t, orders_known=True)
    result = play(db, rig, recorder)
    assert rows(db)[1]["outcome"]["status"] == "unresolved"
    assert rows(db)[2]["outcome"]["reasons"] == ["prior_uncertainty"]
    assert result["state"]["account"]["cash_aud"] == "50.00"


def test_duplicate_receipt_does_not_refresh_the_archived_trade(rig, db):
    rig.tick(T)
    recorder = start(rig)
    rig.aud.rate = replace(rig.aud.rate, received_ms=T + 1)
    recorder.sample(T + 1, orders_known=True)
    with pytest.raises(ValueError, match="inconsistent provider evidence"):
        run(db, rig.segments(), recorder.export(), (BUY,), mode="new", **OPTIONS)
    assert not inspect(db).get_table_names()


def test_unrelated_transport_messages_are_excluded(rig, db):
    rig.tick(T)
    rig.aud.error = rig.candles.error = rig.depth.workers[0].error = "PRIVATE_DIAGNOSTIC"
    recorder = start(rig)
    recorder.sample(T, orders_known=True)
    assert b"PRIVATE_DIAGNOSTIC" not in recorder.export()
    play(db, rig, recorder)
    assert "PRIVATE_DIAGNOSTIC" not in encode(rows(db))
