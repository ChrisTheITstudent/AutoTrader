"""Drive the paper writer from synthetic M2 observations through M4 and the research queue."""

import json
from copy import deepcopy
from dataclasses import replace
from decimal import Decimal as D

import pytest
from provider_rig import BTC, ETH, Rig, T

from app.forward.accounts import Forward
from app.forward.inputs import assess, capture
from app.market_data.depth_models import TOP_LEVELS
from app.observer.prices import INTERVAL
from app.risk.limits import next_boundary_ms
from app.risk.recording import Feeds, digest
from app.watch_replay.comparison import ACCOUNTS
from app.watch_replay.ledger import RULES


def feeds(rig):
    return Feeds(rig.candles, rig.reference, rig.aud, rig.depth)


def tape(asks, *, start=T, backup=False):
    rig = Rig()
    try:
        public = feeds(rig)
        result = []
        for slot, ask in enumerate(asks):
            now = start+slot*INTERVAL
            rig.tick(now, ask=ask, backup_quote=backup)
            raw = capture(public, now+100, RULES)
            result.append(json.loads(json.dumps(raw, allow_nan=False)))
        return result
    finally:
        rig.close()


@pytest.fixture(scope="module")
def flat():
    return tape([100]*34)


def advance(engine, raw, restart=False):
    return engine.step(raw, restart)[1]["profiles"]


def account(profiles, key="btc", cost="Baseline"):
    return profiles[cost]["accounts"][key]


def test_capture_accepts_original_pending_trade_and_conservative_decimal_rules():
    rig = Rig()
    try:
        public = feeds(rig)
        rig.tick(T)
        rig.micro.pending.append(rig.micro.latest_trades[BTC])
        fine = replace(RULES[BTC], tick=D("1E-8"), step=D("1E-8"), minimum=D("1"))
        raw = capture(public, T+100, {BTC: fine, ETH: RULES[ETH]})
        assert raw["rules"][BTC]["tick"] == "0.00000001"
        ev = assess(json.loads(json.dumps(raw)), T)
        assert ev.rules[BTC] == RULES[BTC] and ev.market is not None
        assert len(ev.market.books[BTC]["asks"]) == TOP_LEVELS
        rig.micro.enabled = False
        with pytest.raises(ValueError):
            capture(public, T+100, RULES)
    finally:
        rig.close()


def test_secondary_fx_venue_preserves_selected_identity():
    ev = assess(tape([100], backup=True)[0], T)
    assert ev.market and ev.market.source == ev.tick.source == "independent_reserve"


@pytest.mark.parametrize("fault", [
    "depth_size", "depth_future", "duplicate_level", "trade_receipt", "repaired_trade",
    "fx_receipt", "unknown_order", "absent_filters", "coarse_tick", "coarse_step", "no_book",
])
def test_inconsistent_inputs_cannot_request_or_supply_model_labels(flat, fault):
    raw = deepcopy(flat[0])
    depth = raw["depth"][BTC]
    if fault == "depth_size":
        depth["asks"][0][1] = "2"
    if fault == "depth_future":
        depth["received_ms"] = raw["at_ms"]+1
    if fault == "duplicate_level":
        depth["bids"][1] = depth["bids"][0]
        raw["frame"]["symbols"][BTC]["book"]["sha256"] = digest(depth)
    if fault == "trade_receipt":
        raw["originals"][BTC]["received_ms"] += 1
    if fault == "repaired_trade":
        raw["originals"][BTC]["origin"] = "rest"
    if fault == "fx_receipt":
        raw["conversion"]["quote"]["received_ms"] += 1
    if fault == "unknown_order":
        raw["frame"]["orders_known"] = False
    if fault == "absent_filters":
        raw["rules"].pop(ETH)
    if fault == "coarse_tick":
        raw["rules"][ETH]["tick"] = "0.10"
    if fault == "coarse_step":
        raw["rules"][BTC]["step"] = "0.01"
    if fault == "no_book":
        raw["depth"][ETH] = None
        raw["frame"]["symbols"][ETH]["book"] = None
    engine = Forward(T)
    ev, result = engine.step(raw, False)
    assert not ev.market and ev.reasons and not engine.eligible
    for p in result["profiles"].values():
        assert all(x["pending"] is None and x["trade"] is None for x in p["accounts"].values())
        assert all(x["updates"] == 0 for x in p["models"])


def test_pending_order_distinguishes_event_time_from_receipt_and_cost_profiles(flat):
    engine = Forward(T)
    first = advance(engine, flat[0])
    intent = account(first)
    assert intent["trade"] is None and intent["pending"]["order"]["side"] == "buy"
    point = intent["point"]
    assert D(point["available_aud"])+D(point["reserved_aud"]) == D(50)
    assert D(0) < D(point["reserved_aud"]) <= D(10) and D(point["asset_aud"]) == 0
    # Both see the same delayed book. Its event is after 250 ms but before 750 ms.
    second = deepcopy(flat[1])
    b = second["depth"][BTC]
    b["event_ms"] = T+460
    second["frame"]["symbols"][BTC]["book"]["sha256"] = digest(b)
    profiles = advance(engine, second)
    assert account(profiles)["trade"]["side"] == "buy"
    assert account(profiles, cost="Stress")["point"]["action"] == "pending"
    next_profiles = advance(engine, flat[2])
    assert account(next_profiles, cost="Stress")["trade"]["side"] == "buy"
    assert account(next_profiles)["trade"] is None


@pytest.mark.parametrize("fault", ["restart", "omitted", "filter_change", "no_depth"])
def test_invalidated_request_cannot_fill_later(flat, fault):
    engine = Forward(T)
    advance(engine, flat[0])
    slot = 2 if fault == "omitted" else 1
    raw = deepcopy(flat[slot])
    if fault == "filter_change":
        raw["rules"][BTC]["minimum"] = "7"
    if fault == "no_depth":
        raw["depth"][ETH] = None
        raw["frame"]["symbols"][ETH]["book"] = None
    reply = account(advance(engine, raw, fault == "restart"))
    assert reply["trade"] is None and not reply["pending"]
    assert D(reply["point"]["available_aud"]) == 50 and not D(reply["point"]["reserved_aud"])
    assert account(advance(engine, flat[slot+1]))["trade"] is None
    assert engine.eligible == (3 if fault == "filter_change" else 2)


def test_paired_cash_conservation_and_posted_sale_excludes_future_prices():
    prices = tape([100]*4+[101]*8)
    engine = Forward(T)
    for raw in prices:
        profiles = advance(engine, raw)
        for profile in profiles.values():
            assert set(profile["accounts"]) == set(ACCOUNTS) and len(ACCOUNTS) == 12
            for record in profile["accounts"].values():
                p = record["point"]
                assert D(p["available_aud"])+D(p["reserved_aud"]) == D(p["cash"])
                assert D(p["cash"])+D(p["asset_aud"]) == D(p["equity"])
                assert D(p["available_aud"]) >= 0
    baseline, stress = engine.profiles
    assert baseline.accounts["cash"].paper.account.cash_aud == 50
    a = baseline.accounts["momentum"].view({})
    entry, exit_ = a["trades"]
    assert (entry["slot"], exit_["slot"]) == (5, 10)
    assert entry["decision_ms"] < entry["at_ms"] < exit_["decision_ms"] < exit_["at_ms"]
    assert a["summary"]["realised_aud"] == exit_["realised_aud"] == "-0.04514601"
    assert D(a["summary"]["unrealised_aud"]) == 0
    assert a["summary"]["fees_aud"] == "0.03789082307"
    assert stress.accounts["momentum"].paper.account.fees_aud > D(a["summary"]["fees_aud"])
    assert not baseline.accounts["btc"].closed and baseline.accounts["btc"].plan.asset == BTC


@pytest.mark.parametrize("fault", ["absent", "clock_skew", "digest", "wrong_trade"])
def test_unrelated_gap_cannot_conceal_peak_or_release_drawdown_stop(fault):
    rows = tape([100, 100, 200, 100, 200])
    eth = rows[2]["frame"]["symbols"][ETH]
    if fault == "absent":
        rows[2]["depth"][ETH] = None
        eth["book"] = None
    elif fault == "clock_skew":
        book = rows[2]["depth"][ETH]
        book["event_ms"] = book["received_ms"]+1
        eth["book"]["sha256"] = digest(book)
    elif fault == "digest":
        eth["book"]["sha256"] = "a"*64
    else:
        rows[2]["originals"][ETH]["received_ms"] -= 1
    assert assess(rows[2], T).market is None
    engine = Forward(T)
    output = [advance(engine, row) for row in rows]
    high = account(output[2])["point"]
    assert D(high["equity"]) > 59 and high["action"] == "gap"
    missing = account(output[2], "eth")["point"]
    assert missing["equity"] is None and missing["asset_aud"] is None and D(missing["qty"]) > 0
    assert account(output[3])["point"]["stop"] == "drawdown"
    assert account(output[4])["point"]["stop"] == "drawdown"
    assert account(output[4])["trade"] is None and account(output[4])["point"]["equity"] is None
    assert not account(output[4], "cash")["point"]["stop"]


def test_daily_suspension_survives_rebound():
    e = Forward(T)
    results = [advance(e, raw) for raw in tape([100, 100, 85, 100])]
    assert D(account(results[2])["point"]["equity"]) < 49
    assert account(results[3])["point"]["stop"] == "daily loss suspension"
    assert not account(results[3], "cash")["point"]["stop"]


def test_midnight_keeps_cash_and_withholds_a_missing_position_close():
    start = next_boundary_ms(T)-20_000
    e = Forward(start)
    prices = tape([100]*12, start=start)
    out = [advance(e, row) for row in prices]
    assert account(out[10], "cash")["transition"]["boundary_equity"] == D(50)
    assert account(out[10])["transition"]["boundary_equity"] is None
    assert account(out[11])["point"]["stop"] == "missing midnight evidence"
    danger = Forward(start+10*1000)
    assert account(advance(danger, prices[5]))["point"]["reason"] == "avoid_pending_at_midnight"


def test_overnight_restart_preserves_learning_but_cannot_supply_the_missing_close():
    start = next_boundary_ms(T)-80_000
    prices = tape([100]*52, start=start)
    engine = Forward(start)
    for row in prices[:32]:
        advance(engine, row)
    before = [p.signals.study.summary() for p in engine.profiles]
    # Skip the close. A new price cannot value the portfolio during the gap.
    first = advance(engine, prices[41], restart=True)
    for prior, profile in zip(before, engine.profiles, strict=True):
        current = first[profile.name]
        for old, new in zip(prior, current["models"], strict=True):
            assert new["updates"] == old["updates"] > 0
            assert not new["pending"]
        for a in current["accounts"].values():
            assert a["point"]["stop"] == "missing midnight evidence"
            assert a["trade"] is None
    for row in prices[42:]:
        advance(engine, row)
    for prior, profile in zip(before, engine.profiles, strict=True):
        assert all(a.paper.limits.boundary_missing for a in profile.accounts.values())
        for old, new in zip(prior, profile.signals.study.summary(), strict=True):
            assert new["updates"] == old["updates"]+2


@pytest.mark.parametrize("fault", ["slot", "book", "conversion"])
def test_sequence_failure_permanently_retires_writer(flat, fault):
    e = Forward(T)
    advance(e, flat[0])
    raw = deepcopy(flat[1])
    if fault == "slot":
        raw = flat[0]
    elif fault == "book":
        b = deepcopy(flat[0]["depth"][BTC])
        b["asks"][0][1] = "2"
        raw["depth"][BTC] = b
        raw["frame"]["symbols"][BTC]["book"].update(update_id=b["update_id"], sha256=digest(b))
    elif fault == "conversion":
        raw["frame"]["aud"]["quote"]["event_ms"] = T
    with pytest.raises(ValueError):
        advance(e, raw)
    with pytest.raises(ValueError):
        advance(e, flat[2])


def test_delayed_learning_reproduces_before_restart_and_abandons_unresolved_targets(flat):
    a, b = Forward(T), Forward(T)
    records = []
    for raw in flat[:31]:
        result = advance(a, raw)
        assert result == advance(b, deepcopy(raw))
        records.append(result["Baseline"])
    assert not any(records[16]["forecasts"].values())
    assert all(len(x) == 2 for x in records[17]["forecasts"].values())
    assert all(x["scored"] == 0 for x in records[21]["models"])
    assert all(x["scored"] == 2 for x in records[22]["models"])
    assert records[26]["leader"] is None and records[27]["leader"] is not None
    held = a.profiles[0].accounts["btc"]
    before = held.points[0]
    assert D(held.view({"minute": {"btc": before}})["summary"]["minute_aud"]) < 0
    broken = advance(a, flat[31], True)["Baseline"]
    for previous, current in zip(records[-1]["models"], broken["models"], strict=True):
        assert previous["scored"] == current["scored"]
        assert current["discarded"] == previous["discarded"]+previous["pending"]
        assert not current["pending"]
    assert held.view({"minute": {"btc": held.points[1]}})["summary"]["minute_aud"] is None
    assert held.plan.asset == BTC and len(held.trades) == 1


@pytest.mark.parametrize("fault", ["time", "orders", "fx", "trade"])
def test_valuation_retry_requires_original_shared_conversion_and_decision(fault):
    row = tape([100])[0]
    row["depth"][ETH]["asks"][0][1] = "8"
    if fault == "time":
        row["frame"]["at_ms"] -= 1
    elif fault == "orders":
        row["frame"]["orders_known"] = False
    elif fault == "fx":
        row["frame"]["aud"]["quote"]["received_ms"] -= 1
    else:
        row["frame"]["aud"]["trade"]["received_ms"] -= 1
    ev = assess(row, T)
    assert ev.market is None and not ev.held(BTC, RULES) and not ev.held(ETH, RULES)
