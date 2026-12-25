"""Reopen a saved synthetic pair without access to the feeds or their database."""

import json
from decimal import Decimal
from threading import Event

import pytest
from provider_rig import BTC, ETH, SYMBOLS, Rig, T
from sqlalchemy import event, select

from app.db import make_engine
from app.market_data.archive import capture
from app.paper.history import LimitDecision
from app.paper.venue import Limit
from app.risk.engine import run
from app.risk.journal import JournalStopped, emergency_stop, entries
from app.risk.limits import next_boundary_ms
from app.risk.recording import Feeds, Recorder
from scripts import risk_evidence
from scripts.risk_demo import rules

OPTIONS = dict(rules={s: rules(s) for s in SYMBOLS}, fx_tick=Decimal(".00001"))


def save_pair(tmp_path, monkeypatch, *, price_gap=False):
    monkeypatch.setattr(risk_evidence, "DATA_DIR", tmp_path / "data")
    rig = Rig()
    try:
        recorder = Recorder(Feeds(rig.candles, rig.reference, rig.aud, rig.depth))
        stop_ms = 1501 if price_gap else 1201
        for ms in range(0, stop_ms, 300):
            rig.tick(T + ms, ask=180 if price_gap and ms in (600, 1500) else 100)
            if price_gap and ms == 900:
                rig.candles.prices.pop(BTC)
            recorder.sample(T + ms, orders_known=price_gap or ms != 600)
        raw = recorder.export()
        segments = [
            capture(rig.db, symbol, T + start, T + end)
            for start, end in ((0, 600), (600, stop_ms)) for symbol in SYMBOLS
        ]
    finally:
        rig.close()
    report = risk_evidence.save("trial", raw, segments, source="synthetic", revision="a" * 40)
    assert report["comparison"]["status"] == "consistent"
    condition = "no_aligned_trade" if price_gap else "unknown_orders"
    assert report["comparison"]["recorded_conditions"] == {condition: 1}
    return raw, segments, report


@pytest.fixture
def saved(tmp_path, monkeypatch):
    return save_pair(tmp_path, monkeypatch)


def buy(symbol, ms):
    return LimitDecision(f"buy-{ms}", symbol, "buy", "0.06", T + ms, Limit("100", "FOK"))


def committed(db):
    with db.connect() as conn:
        return conn.execute(select(entries).order_by(entries.c.sequence)).all()


def records(db):
    return [json.loads(row.record) for row in committed(db)]


def pause_and_reload(db, saved, orders, sequence):
    raw, segments, report = saved
    pause = Event()

    @event.listens_for(db, "after_cursor_execute")
    def after_entry(conn, cursor, statement, parameters, context, many):
        if "INSERT INTO risk_entries" in statement and parameters[0] == sequence:
            pause.set()

    try:
        first = run(db, segments, raw, orders, mode="new", shutdown=pause, **OPTIONS)
        assert first["status"] == "paused" and first["sequence"] == sequence
    finally:
        event.remove(db, "after_cursor_execute", after_entry)
        db.dispose()

    loaded = risk_evidence.load_pair("trial", report["manifest_sha256"])
    assert loaded == saved
    tape, archives, _ = loaded
    return first["state"], (db, archives, tape, orders)


def test_saved_pair_recovers_reservation_and_preserves_refusal(tmp_path, saved):
    orders = (buy(BTC, 0), buy(ETH, 600), buy(ETH, 900))
    db = make_engine(f"sqlite:///{tmp_path / 'ledger.db'}")
    try:
        first, args = pause_and_reload(db, saved, orders, 1)
        assert first["pending"]["debit"] == "9.01800900"
        assert first["account"]["cash_aud"] == "50.00"
        result = run(*args, mode="resume", **OPTIONS)
        db.dispose()
        assert result == run(*args, mode="verify", **OPTIONS)
        _, btc, denied, retry, eth = records(db)
    finally:
        db.dispose()
    assert btc["outcome"]["status"] == eth["outcome"]["status"] == "filled"
    assert denied["decision"]["status"] == "rejected"
    assert "unknown_orders" in denied["decision"]["reasons"]
    assert denied["before"] == retry["before"]
    assert result["status"] == "complete" and result["state"]["pending"] is None
    account = result["state"]["account"]
    assert account["cash_aud"] == "31.96398200"
    assert Decimal(account["fees_aud"]) == Decimal("0.036018")
    assert account["positions"] == {
        s: {"quantity": "0.06", "basis_aud": "9.01800900"} for s in SYMBOLS
    }


def test_consistent_archives_cannot_fill_an_order_only_gap(saved):
    tape, archives, report = risk_evidence.load_pair("trial", saved[2]["manifest_sha256"])
    assert report["comparison"]["missing_frames"] == 0
    db = make_engine("sqlite://")
    try:
        # The order arrives one millisecond after a valid decision and before the next book.
        result = run(db, archives, tape, (buy(BTC, 1),), mode="new", **OPTIONS)
        initial, denied, *_ = records(db)
    finally:
        db.dispose()
    assert denied["at_ms"] == T + 1 and denied["observation"] is None
    assert denied["decision"] == {"status": "rejected", "reasons": ["missing_evidence"]}
    assert result["state"]["account"] == initial["before"]
    assert result["state"]["account"]["fees_aud"] == "0"


@pytest.mark.parametrize("operator", [False, True], ids=["drawdown", "manual-stop"])
def test_saved_pair_restarts_and_seals_the_original_ledger(tmp_path, monkeypatch, operator):
    saved = save_pair(tmp_path, monkeypatch, price_gap=not operator)
    orders = (buy(BTC, 0), buy(ETH, 900)) if operator else (buy(BTC, 0),)
    db = make_engine(f"sqlite:///{tmp_path / 'ledger.db'}")
    try:
        paused, args = pause_and_reload(db, saved, orders, 4)
        prefix = committed(db)
        assert paused["account"]["positions"][BTC]["quantity"] == "0.06"
        assert paused["account"]["positions"][ETH]["quantity"] == "0"
        assert paused["account"]["cash_aud"] == "40.98199100"
        assert Decimal(paused["account"]["fees_aud"]) == Decimal("0.018009")
        if operator:
            assert paused["pending"]["order"]["symbol"] == ETH
            assert paused["pending"]["debit"] == "9.01800900"

            # A separate connection seals the reservation before the resumed fill commits.
            def stop_first(conn, cursor, statement, parameters, context, many):
                if (
                    statement.startswith("UPDATE risk_checkpoint")
                    and context.compiled_parameters[0].get("stopped") == 0
                ):
                    assert emergency_stop(db) == 5

            event.listen(db, "before_cursor_execute", stop_first)
            try:
                with pytest.raises(ValueError, match="concurrent risk ledger change"):
                    run(*args, mode="resume", **OPTIONS)
            finally:
                event.remove(db, "before_cursor_execute", stop_first)
            expected = dict(status="stopped", sequence=5, state=paused)
        else:
            peak, gap = (json.loads(row.record) for row in prefix[-2:])
            assert peak["limits"]["equity"] == paused["limits"]["peak"] == "57.13793117"
            assert gap["observation"]["aligned_symbols"] == [ETH]
            assert paused["limits"]["equity"] is None
            expected = run(*args, mode="resume", **OPTIONS)
            assert expected["status"] == "stopped" and expected["sequence"] == 5
            limits = expected["state"]["limits"]
            assert limits["peak"] == paused["limits"]["peak"]
            assert limits["equity"] == "49.95711438" and limits["stop_reason"] == "drawdown"
            assert expected["state"]["account"] == paused["account"]

        sealed = committed(db)
        assert sealed[:-1] == prefix and sealed[-1].stopped == 1
        if operator:
            assert json.loads(sealed[-1].record)["kind"] == "manual_stop"
            assert sealed[-1].state == prefix[-1].state
        db.dispose()
        assert run(*args, mode="verify", **OPTIONS) == expected
        assert emergency_stop(db) == 5
        with pytest.raises(JournalStopped):
            run(*args, mode="resume", **OPTIONS)
        assert committed(db) == sealed
    finally:
        db.dispose()


@pytest.mark.parametrize("pause_after", [3, 4, 5])
def test_saved_samples_do_not_reset_daily_loss_without_boundary_evidence(
    tmp_path, monkeypatch, pause_after
):
    monkeypatch.setattr(risk_evidence, "DATA_DIR", tmp_path / "data")
    midnight = next_boundary_ms(T)
    rig = Rig()
    try:
        recorder = Recorder(Feeds(rig.candles, rig.reference, rig.aud, rig.depth))
        for offset in (-900, -600, -300, -1, 0, 300):
            now = midnight + offset
            rig.tick(now, ask=85 if offset == -300 else 100)
            recorder.sample(now, orders_known=True)
        raw, segments = recorder.export(), rig.segments()
    finally:
        rig.close()
    report = risk_evidence.save("trial", raw, segments, source="synthetic", revision="a" * 40)
    assert report["comparison"]["status"] == "consistent"
    orders = (buy(BTC, midnight - 900 - T), buy(ETH, midnight - T), buy(ETH, midnight + 300 - T))
    db = make_engine(f"sqlite:///{tmp_path / 'daily.db'}")
    try:
        first, args = pause_and_reload(db, (raw, segments, report), orders, pause_after)
        assert first["limits"]["suspended"]
        result = run(*args, mode="resume", **OPTIONS)
        db.dispose()
        assert run(*args, mode="verify", **OPTIONS) == result
        _, _, loss, recovery, boundary, retry = records(db)
    finally:
        db.dispose()
    assert Decimal(loss["limits"]["equity"]) < 49 < Decimal(recovery["limits"]["equity"])
    assert recovery["limits"]["suspended"] and not recovery["limits"]["boundary_missing"]
    for row in (boundary, retry):
        assert row["boundary_equity"] is None and row["limits"]["boundary_missing"]
        assert row["decision"]["status"] == "rejected"
        assert set(row["decision"]["reasons"]) == {"daily_suspension", "unknown_risk_state"}
    assert result["state"]["account"] == loss["before"]
