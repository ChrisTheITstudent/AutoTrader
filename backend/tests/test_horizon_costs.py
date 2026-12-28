"""Illustrative costs on M4-approved synthetic fills. Run without market connections."""

import json
from copy import deepcopy
from dataclasses import replace
from decimal import Decimal as D

import pytest
from test_forward_accounts import T, tape

from app.backtest.design import BASE
from app.forward.accounts import Forward
from app.horizons.costs import HOUR, CostsStudy, _Scenario

BTC = "BTCUSDT"


@pytest.fixture(scope="module")
def series():
    writer = Forward(T)
    return [writer.step(raw, False) for raw in tape([100]*4+[101]*8+[102]*8)]


def step(study, data, profile="Baseline"):
    ev, result = data
    study.step(ev, result["profiles"][profile], result["broken"])
    return study.view()


def row(view, key="momentum"):
    return next(item for item in view["accounts"] if item["id"] == key)


def test_fresh_cost_screen_needs_no_trades(series):
    study = CostsStudy("Baseline")
    with pytest.raises(ValueError):
        study.view()
    first = step(study, series[0])
    assert first["taker_bps"] == first["fx_bps"] == 10
    assert first["maker_bps"] == 5 and first["alternate_bps"] == 8
    assert [r["symbol"] for r in first["screen"]] == ["BTCUSDT", "ETHUSDT"]
    btc = first["screen"][0]
    assert btc["minimum_aud"] == 7.59316358
    assert btc["taker_bps"] == pytest.approx(47.55554, abs=.00001)
    assert 0 < btc["retained_bps"] < btc["maker_bps"] < btc["alternate_bps"] < btc["taker_bps"]
    for a in first["accounts"]:
        assert a["net_aud"] == a["retained_aud"] == a["alternate_aud"] == a["maker_aud"] == 0
        assert a["usdt"] == a["fills"] == a["closed"] == 0
        assert a["fees_per_fill_aud"] is None and a["fills_hour"] is None
    # Browser snapshots cannot mutate the matched history.
    btc["minimum_aud"] = -1
    assert study.view()["screen"][0]["minimum_aud"] == 7.59316358


def test_fees_and_forward_positions_are_preserved_while_maker_reprices_exits(series):
    def originals():
        return [(e.market, e.tick, e.rules, result) for e, result in series]

    saved = deepcopy(originals())
    study = CostsStudy("Baseline")
    reports = [step(study, data) for data in series]
    assert saved == originals()
    one = row(reports[5])
    assert one["fills"] == 1 and one["closed"] == 0 and one["usdt"] == 0
    assert one["retained_fees_aud"] == one["fees_aud"] == 0.018962135
    assert one["retained_aud"] == one["net_aud"] == -0.04514601
    assert one["maker_aud"] == -0.03567331 and one["alternate_aud"] == -0.04135691
    closed = row(reports[10])
    assert closed["fills"] == 2 and closed["closed"] == 1
    assert closed["retained_aud"] == closed["net_aud"] == one["net_aud"]
    assert closed["maker_aud"] == one["maker_aud"]
    assert closed["usdt"] == 6.31060757 and closed["reused_usdt"] == 0
    assert closed["exposure_aud"] == 9.45014113
    assert closed["fees_aud"] == 0.03789082307
    assert closed["fees_per_fill_aud"] == closed["fees_aud"]/2
    assert closed["maker_fees_aud"] < closed["alternate_fees_aud"] < closed["fees_aud"]
    second = row(reports[13])
    assert second["reused_usdt"] == closed["usdt"] and second["usdt"] == 0
    assert second["retained_fees_aud"] < second["fees_aud"]
    end = row(reports[-1])
    assert end["closed"] == 2 and end["net_aud"] == -0.09024147
    assert end["maker_aud"] == -0.07130475 and end["alternate_aud"] == -0.08266677
    assert end["retained_aud"] == -0.06500534
    assert end["fees_aud"] > closed["fees_aud"]
    assert row(reports[-1], "cash")["net_aud"] == row(reports[-1], "cash")["usdt"] == 0
    assert json.loads(json.dumps(reports, allow_nan=False)) == reports


def test_profile_isolation(series):
    base = CostsStudy("Baseline")
    stress = CostsStudy("Stress")
    for item in series:
        low = step(base, item)
        high = step(stress, item, "Stress")
    assert high["taker_bps"] == high["fx_bps"] == 15
    assert row(low)["net_aud"] > row(high)["net_aud"]
    assert low["screen"][0]["taker_bps"] < high["screen"][0]["taker_bps"]
    assert len(low["accounts"]) == len(high["accounts"]) == 12
    with pytest.raises(KeyError):
        CostsStudy("Operating")


@pytest.mark.parametrize("issue", ["gap", "missing", "depth", "fx"])
def test_wallet_revaluation_is_withheld_without_evidence_or_depth(series, issue):
    study = CostsStudy("Baseline")
    for data in series[:11]:
        first = row(step(study, data))
    ev, result = series[11]
    if issue == "missing":
        ev = replace(ev, market=None)
    elif issue in ("depth", "fx"):
        attrs = {"bid_qty": "1"} if issue == "depth" else {"bid": "1.480", "ask": "1.481"}
        ev = replace(ev, market=replace(ev.market, fx=replace(ev.market.fx, **attrs)))
    study.step(ev, result["profiles"]["Baseline"], issue == "gap")
    report = study.view()
    current = row(report)
    assert current["usdt"] == first["usdt"]
    assert current["fees_aud"] == first["fees_aud"]
    assert current["net_aud"] == first["net_aud"]
    if issue == "fx":
        assert current["retained_aud"] < first["retained_aud"]
        assert current["exposure_aud"] < first["exposure_aud"]
    else:
        assert current["retained_aud"] is None and current["exposure_aud"] is None
        assert all(x["taker_bps"] is None for x in report["screen"])
        assert row(report, "btc")["maker_aud"] is None
    assert row(step(study, series[12]))["retained_aud"] == first["retained_aud"]


@pytest.mark.parametrize("fault", [
    "id", "size", "status", "duplicate", "restart", "trade_clock", "cash", "gross", "symbol",
])
def test_only_existing_verified_fills_can_advance_cost_history(series, fault):
    study = CostsStudy("Baseline")
    step(study, series[0])
    ev, result = deepcopy(series[1])
    a = result["profiles"]["Baseline"]["accounts"]["btc"]
    if fault == "id":
        a["trade"]["order_id"] = "unverified"
    elif fault == "size":
        a["trade"]["qty"] = "2"
    elif fault == "status":
        a["transition"]["outcome"]["status"] = "rejected"
    elif fault == "duplicate":
        ev, result = series[0]
    elif fault == "restart":
        result["broken"] = True
    elif fault == "cash":
        a["trade"]["cash_change_aud"] = "0"
    elif fault == "gross":
        a["transition"]["outcome"]["gross_usdt"] = D("NaN")
    elif fault == "symbol":
        a["trade"]["symbol"] = "XRPUSDT"
    else:
        a["trade"]["slot"] += 1
    with pytest.raises(ValueError):
        step(study, (ev, result))
    with pytest.raises(ValueError):
        study.view()
    with pytest.raises(ValueError):
        step(study, series[2])


@pytest.mark.parametrize("fault", ["step", "top", "stress", "large", "quantity"])
def test_size_screen_withholds_insufficient_capacity_or_loss_allowance(series, fault):
    ev, result = deepcopy(series[0])
    if fault == "step":
        ev.rules[BTC] = replace(ev.rules[BTC], step=D(".1"))
    elif fault == "top":
        ev.market.books[BTC]["asks"][0][1] = "0.00001"
    elif fault == "stress":
        ev.market.books[BTC]["asks"][0][0] = "101"
    elif fault == "large":
        ev.rules[BTC] = replace(ev.rules[BTC], minimum=D(8))
    else:
        ev.rules[BTC] = replace(ev.rules[BTC], max_qty=D(".01"))
    view = step(CostsStudy("Baseline"), (ev, result))
    assert view["screen"][0]["taker_bps"] is None
    assert view["screen"][1]["taker_bps"] is not None


def test_only_complete_hour_gives_frequency(series):
    first_ev, first = series[0]
    study = CostsStudy("Baseline")
    # Repeat a cash-only verified point to isolate the window calculation.
    result = deepcopy(first["profiles"]["Baseline"])
    for i in range(HOUR//2000+1):
        ev = replace(first_ev, tick=replace(first_ev.tick, at_ms=T+i*2000, slot=i))
        for item in result["accounts"].values():
            item["point"].update(slot=i, at_ms=ev.tick.at_ms)
        study.step(ev, result, False)
    assert row(study.view())["fills_hour"] == 0
    nxt = replace(ev, tick=replace(ev.tick, at_ms=ev.tick.at_ms+2000, slot=i+1))
    for item in result["accounts"].values():
        item["point"].update(slot=i+1, at_ms=nxt.tick.at_ms)
    study.step(nxt, result, True)
    assert row(study.view())["fills_hour"] is None


def test_lower_exchange_fee_can_exceed_available_conversion_size(series):
    # Sale 6.3169245 USDT gross. A smaller fee leaves more to convert.
    study = CostsStudy("Baseline")
    for data in series[:10]:
        step(study, data)
    ev, result = series[10]
    limited = replace(ev.market, fx=replace(ev.market.fx, bid_qty="6.311"))
    first = row(step(study, (replace(ev, market=limited), result)))
    assert first["net_aud"] == first["retained_aud"] == -0.04514601
    assert first["maker_aud"] is None and first["alternate_aud"] is None
    for data in series[11:]:
        latest = row(step(study, data))
        assert latest["maker_aud"] is None and latest["alternate_aud"] is None
        assert latest["maker_fees_aud"] is None and latest["alternate_fees_aud"] is None
    assert latest["closed"] == 2 and latest["retained_aud"] == -0.06500534


@pytest.mark.parametrize("ask,ok", [("7.017", True), ("7.016", False)])
def test_funding_reuses_only_actual_sale_proceeds_and_tracks_shared_fx_ask(series, ask, ok):
    ev, _ = series[0]
    market = replace(ev.market, fx=replace(ev.market.fx, ask_qty=ask))
    wallet = _Scenario(BASE, retain=True)
    wallet.accept(market, BTC, True, D(6))
    wallet.accept(market, BTC, False, D(5))
    assert wallet.wallet == D("4.995") and wallet.reused == 0
    wallet.accept(market, BTC, True, D(6))
    assert wallet.available is ok
    if ok:
        assert wallet.wallet == 0 and wallet.reused == D("4.995")
        assert sum(wallet.used.values()) == D("7.017")
        assert wallet.cash == 50-D("7.017")*D("1.5")*D("1.001")


def test_wallet_and_open_asset_share_exit_depth_and_unknown_marks_stay_unknown(series):
    ev, result = series[5]
    point = result["profiles"]["Baseline"]["accounts"]["momentum"]["point"]
    wallet = _Scenario(BASE, retain=True, cash=D(40), wallet=D("0.2"))
    # The asset alone needs 6.31060757 USDT. The residual needs another 0.2.
    thin = replace(ev.market, fx=replace(ev.market.fx, bid_qty="6.51"))
    assert wallet.mark(point, thin, ev.rules) == (None, None)
    assert wallet.mark(dict(point, equity=None), ev.market, ev.rules) == (None, None)
    net, residual = wallet.mark(point, ev.market, ev.rules)
    assert residual == 0.2995002 and net == pytest.approx(9.45014113+residual-10, abs=1e-8)
