"""Full offline archive -> risk decision -> settlement -> restart tests."""

import json
from dataclasses import replace
from decimal import Decimal
from threading import Event

import pytest
from sqlalchemy import event, select, update

from app.db import Base, make_engine
from app.paper.replay import Costs
from app.paper.venue import Limit
from app.risk import journal
from app.risk.engine import run
from scripts.risk_demo import BTC, ETH, START, example, rules


@pytest.fixture
def db(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'ledger.db'}")
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def scenario():
    return example()


def simulate(db, data, mode="new", **kwargs):
    return run(db, *data, mode=mode, fx_tick=Decimal("0.00001"),
               rules={s: rules(s) for s in (BTC, ETH)}, **kwargs)


def audit(db):
    with db.connect() as conn:
        return [json.loads(item.record) for item in conn.execute(
            select(journal.entries).order_by(journal.entries.c.sequence)
        )]


def test_reconcile_full_roundtrip_and_idempotent_replay(db, scenario):
    result = simulate(db, scenario)
    db.dispose()
    assert result == simulate(db, scenario, "verify") == simulate(db, scenario, "resume")
    rows = audit(db)
    assert result["sequence"] == len(rows) == 6
    assert result["status"] == "complete"
    assert [r["sequence"] for r in rows] == list(range(1, 7))
    assert rows[0]["decision"]["reasons"] == ["loss_limit"]
    assert rows[0]["before"] == rows[1]["before"] == rows[2]["before"]
    assert rows[1]["decision"]["reserved_aud"] == "9.01800900"
    assert rows[2]["outcome"]["status"] == rows[4]["outcome"]["status"] == "filled"
    assert rows[2]["outcome"]["assessment"]["loss"] == "0.22149946"
    assert rows[2]["outcome"]["post_equity"] == "49.95711438"
    assert rows[3]["before"]["positions"][BTC]["basis_aud"] == "9.01800900"
    account = result["state"]["account"]
    assert account["cash_aud"] == "49.95711438"
    assert account["realized_aud"] == "-0.04288562"
    assert account["fees_aud"] == "0.03598621060"
    assert all(not Decimal(p["quantity"]) for p in account["positions"].values())
    assert result["state"]["pending"] is None


@pytest.mark.parametrize(("fields", "reason"), [
    (dict(disagreement=True), "aud_disagreement"),
    (dict(quote_usable=False), "unqualified_conversion"),
    (dict(trade_aligned=False), "unqualified_conversion"),
    (dict(quote_usable=1), "unqualified_conversion"),
    (dict(quote_event_ms=START + 1), "conversion_mismatch"),
    (dict(quote_source="independent_reserve"), "conversion_mismatch"),
    (dict(orders_known=False), "unknown_orders"),
    (dict(references={}), "BTCUSDT:missing_reference"),
])
def test_fill_must_requalify_and_cannot_wait_for_a_better_snapshot(db, scenario, fields, reason):
    segments, checks, orders = scenario
    changed = checks[:2] + (replace(checks[2], **fields),) + checks[3:]
    result = simulate(db, (segments, changed, orders[1:2]))
    rows = audit(db)
    assert rows[1]["decision"]["status"] == "reserved"
    assert reason in rows[2]["outcome"]["reasons"]
    assert result["state"]["account"] == rows[0]["before"]
    assert not result["state"]["fx_used"]
    if "orders_known" in fields:
        assert rows[3]["outcome"]["reasons"] == ["prior_uncertainty"]


@pytest.mark.parametrize(("change", "reason"), [
    (dict(update_id=3), "depth_mismatch"),
    (dict(disagreement=True), "reference_disagreement"),
    (dict(primary_fresh=False), "primary_unavailable"),
    (dict(selected_source="okx_spot"), "primary_unavailable"),
    (dict(selected_source="kraken_spot", eligible_backups=("kraken_spot",)),
     "primary_unavailable"),
])
def test_reference_cannot_replace_primary_depth(db, scenario, change, reason):
    segments, checks, orders = scenario
    refs = dict(checks[1].references)
    refs[BTC] = replace(refs[BTC], **change)
    changed = checks[:1] + (replace(checks[1], references=refs),) + checks[2:]
    result = simulate(db, (segments, changed, orders[1:2]))
    assert f"{BTC}:{reason}" in audit(db)[1]["decision"]["reasons"]
    assert result["state"]["account"]["cash_aud"] == "50.00"


def test_missing_evidence_never_infers_permission_from_archive(db, scenario):
    segments, _, orders = scenario
    result = simulate(db, (segments, (), orders))
    assert result["state"]["account"]["cash_aud"] == "50.00"
    assert all("missing_evidence" in row["evidence_errors"] for row in audit(db))


def test_unknown_order_remains_reserved_through_end_of_tape(db, scenario):
    segments, checks, orders = scenario
    data = (segments, checks[:2], orders[1:])
    result = simulate(db, data)
    assert result["status"] == "unresolved"
    assert result["state"]["pending"]["debit"] == "9.01800900"
    assert result["state"]["pending"]["invalidated"]
    assert audit(db)[3]["decision"]["reasons"] == ["order_outstanding"]
    assert simulate(db, data, "verify") == result


def test_no_duplicate_or_overlapping_approval(db, scenario):
    segments, checks, (_, buy, sell) = scenario
    at = START + 400
    duplicate = replace(sell, order_id=buy.order_id)
    overlap = replace(buy, order_id="second", decision_ms=at)
    checks = checks[:2] + (replace(checks[1], at_ms=at),) + checks[2:]
    result = simulate(db, (segments, checks, (buy, overlap, duplicate)))
    rows = audit(db)
    assert rows[2]["decision"]["reasons"] == ["order_outstanding"]
    assert rows[4]["decision"]["reasons"] == ["duplicate_order"]
    assert result["state"]["account"]["cash_aud"] == "40.98199100"


@pytest.mark.parametrize(("policy", "offset", "status"), [
    ("FOK", 49, "cancelled"), ("FOK", 50, "filled"),
    ("IOC", 50, "filled"), ("REST", 50, "cancelled"), ("REST", 51, "rejected"),
])
def test_cancel_ordering_and_resting_no_immediate_taker(db, scenario, policy, offset, status):
    segments, checks, (_, buy, _) = scenario
    # For IOC avoid a subminimum partial by moving the minimum lot up to 0.06.
    decision = replace(buy, limit=Limit("100", policy, buy.decision_ms + offset))
    result = run(db, segments, checks, (decision,), mode="new", fx_tick=Decimal("0.00001"),
                 rules={s: replace(rules(s), min_qty=Decimal("0.06")) for s in (BTC, ETH)})
    assert audit(db)[2]["outcome"]["status"] == status
    assert bool(result["state"]["fx_used"]) == (status == "filled")


def test_sell_cannot_borrow_and_missing_evidence_rejects_buy(db, scenario):
    segments, checks, (_, buy, sell) = scenario
    simulate(db, (segments, checks[:1] + checks[2:], (buy, sell)))
    rows = audit(db)
    assert rows[1]["decision"]["reasons"] == ["missing_evidence"]
    assert "short_sale" in rows[3]["decision"]["reasons"]


@pytest.mark.parametrize("offset", [600, 900])
def test_recorded_emergency_wins_at_fill_or_before_sell_and_seals(db, scenario, offset):
    stop = START + offset
    result = simulate(db, scenario, stop_ms=stop)
    assert result["status"] == "stopped"
    assert result["state"]["limits"]["stop_reason"] == "emergency"
    assert result["state"]["pending"] is None
    assert bool(result["state"]["fx_used"]) == (offset == 900)
    assert simulate(db, scenario, "verify", stop_ms=stop) == result
    with pytest.raises(journal.JournalStopped):
        simulate(db, scenario, "resume", stop_ms=stop)


def interrupt_on(db, sequence, callback):
    def hook(conn, cursor, statement, parameters, context, many):
        if "INSERT INTO risk_entries" in statement:
            if context.compiled_parameters[0]["sequence"] == sequence:
                callback()
    event.listen(db, "before_cursor_execute", hook)
    return hook


def test_interrupted_fill_restores_reservation_and_posts_once(db, scenario):
    def fault():
        raise InterruptedError

    hook = interrupt_on(db, 3, fault)
    with pytest.raises(InterruptedError):
        simulate(db, scenario)
    event.remove(db, "before_cursor_execute", hook)
    db.dispose()
    assert len(audit(db)) == 2
    with db.connect() as conn:
        state = json.loads(conn.scalar(select(journal.checkpoint.c.state)))
    assert state["pending"]["debit"] == "9.01800900"
    assert state["account"]["cash_aud"] == "50.00"
    result = simulate(db, scenario, "resume")
    assert result == simulate(db, scenario, "verify")
    assert result["state"]["account"]["realized_aud"] == "-0.04288562"


def test_operator_stop_after_pause_preserves_inventory_and_seals(db, scenario):
    shutdown = Event()
    hook = interrupt_on(db, 3, shutdown.set)
    result = simulate(db, scenario, shutdown=shutdown)
    event.remove(db, "before_cursor_execute", hook)
    assert result["status"] == "paused" and result["sequence"] == 3
    assert result["state"]["account"]["positions"][BTC]["quantity"] == "0.06"
    assert journal.emergency_stop(db) == 4
    db.dispose()
    assert simulate(db, scenario, "verify") == dict(result, status="stopped", sequence=4)
    with pytest.raises(journal.JournalStopped):
        simulate(db, scenario, "resume")


def test_tamper_and_replay_identity(db, scenario):
    segments, checks, orders = scenario
    simulate(db, scenario)
    with pytest.raises(ValueError, match="input mismatch"):
        simulate(db, (segments, checks[:-1], orders), "resume")
    with pytest.raises(ValueError, match="input mismatch"):
        simulate(db, scenario, "resume", costs=Costs(taker_bps=11))
    with db.begin() as conn:
        conn.execute(update(journal.entries).where(journal.entries.c.sequence == 2)
                     .values(record='{"decision":"invented"}'))
    with pytest.raises(ValueError, match="replay mismatch"):
        simulate(db, scenario, "verify")


@pytest.mark.parametrize("costs", [
    Costs(latency_ms=249), Costs(fx_bps=9), Costs(taker_bps=9),
    Costs(minimum_usdt="4.99"), Costs(quantity_step="0.000005"),
])
def test_baseline_cannot_be_weakened(db, scenario, costs):
    with pytest.raises(ValueError, match="below baseline"):
        simulate(db, scenario, costs=costs)


def test_reject_unordered_and_mixed_service_storage(db, scenario):
    segments, checks, orders = scenario
    with pytest.raises(ValueError, match="unordered observation"):
        simulate(db, (segments, checks[::-1], orders))
    with pytest.raises(ValueError, match="unordered risk plan"):
        simulate(db, (segments, checks, orders[::-1]))
    Base.metadata.create_all(db)
    with pytest.raises(ValueError, match="empty database"):
        simulate(db, scenario)


def test_both_holdings_use_same_cash_and_cannot_reserve_a_third(db, scenario):
    segments, checks, (_, buy, _) = scenario
    eth = replace(buy, order_id="other", symbol=ETH, decision_ms=START + 600)
    more = replace(buy, order_id="more", decision_ms=START + 900)
    outcome = simulate(db, (segments, checks, (buy, eth, more)))
    account = outcome["state"]["account"]
    assert all(p["quantity"] == "0.06" for p in account["positions"].values())
    assert account["cash_aud"] == "31.96398200"
    assert "exposure_limit" in audit(db)[3]["decision"]["reasons"]
    assert outcome["state"]["pending"] is None


def test_partial_fill_probe_matches_disposable_sql_ledger(db):
    from paper_sql_probe import risk_probe
    risk_probe(db)
