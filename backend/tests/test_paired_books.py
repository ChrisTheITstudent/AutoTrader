import json
from copy import deepcopy
from decimal import Decimal

import pytest

from app.market_data.aud_venues import BTCM, OKX, PAIR
from scripts.paired_books import snapshot
from scripts.review_paired_books import metrics, review, sweep

T = 1798010792669


def readings():
    btc = snapshot(
        dict(
            messageType="orderbookUpdate",
            marketId="USDT-AUD",
            timestamp="2026-12-23T07:26:32.669Z",
            snapshot=True,
            snapshotId=123,
            bids=[["1.5363", "130", 1]],
            asks=[["1.5391", "100", 1]],
        )
    )
    okx = dict(
        event_ms=str(T),
        bids=[["1.5514", "1", "0", "1"], ["1.5388", "100", "0", "1"]],
        asks=[["1.5515", "900", "0", "1"]],
    )
    data = {"btc_book": btc, "okx_book": okx}
    for source, price in ((BTCM, "1.5295"), (OKX, "1.5515")):
        data[source] = dict(
            source=source,
            pair=PAIR,
            trade_ms=T - 300000,
            received_ms=T,
            native_id="1",
            aud_per_usdt=price,
            quantity="1",
        )
    return {key: dict(start=T - 10, end=T, data=value) for key, value in data.items()}


def test_size_fee_and_freshness_are_separate():
    rows = readings()
    original = deepcopy(rows)
    c, last = metrics(rows, (0, 0, 0))
    assert c["trade_conflict"] == c["event_aligned"] == c["lost_to_fees"] == 1
    assert c["okx_spot_thin"] == 1 and not c["both_narrow_and_sized"]
    assert rows == original and metrics(rows, last)[0]["repeated_or_regressed"] == 1
    rows[OKX]["data"]["trade_ms"] -= 1
    assert not metrics(rows, (0, 0, 0))[0]["both_fresh"]


@pytest.mark.parametrize(
    "price,key",
    [
        ("1.50", "lost_to_depth"),
        ("1.5388", "lost_to_fees"),
        ("1.55", "positive_after_assumed_fees"),
    ],
)
def test_depth_classification(price, key):
    rows = readings()
    rows["okx_book"]["data"]["bids"][1][0] = price
    assert metrics(rows, (0, 0, 0))[0][key] == 1


def test_exact_sweep_and_incomplete_depth():
    asks = [(Decimal("1.5"), Decimal(10)), (Decimal(2), Decimal(5))]
    bids = [(Decimal("1.8"), Decimal(15))]
    assert sweep(asks, bids) == 27
    assert sweep(asks[:1], bids) is None
    assert sweep(asks, [(Decimal("1.8"), Decimal(14))]) is None


def test_timing_and_feed_failures():
    rows = readings()
    rows["btc_book"]["data"]["event_ms"] -= 5001
    assert metrics(rows, (0, 0, 0))[0]["event_skew"] == 1
    rows["btc_book"]["data"]["event_ms"] = T + 1
    with pytest.raises(ValueError):
        metrics(rows, (0, 0, 0))
    rows["btc_book"] = {"error": "TimeoutError"}
    assert metrics(rows, (0, 0, 0))[0]["request_error"] == 1
    with pytest.raises(ValueError):
        snapshot(dict(marketId="USDT-AUD", messageType="orderbookUpdate", snapshot=False))


def test_journal_requires_sequence_and_rejects_unsorted_depth(tmp_path):
    path = tmp_path / "sample.jsonl"
    data = readings()
    data["okx_book"]["data"]["bids"].reverse()
    row = json.dumps(dict(index=0, samples=2, readings=data)) + "\n"
    path.write_text(row)
    result = review(path)
    assert result["counts"] == {"invalid": 1} and not result["complete"]
    path.write_text(row * 2)
    with pytest.raises(ValueError):
        review(path)


def test_rest_snapshot_id_is_not_an_event_timestamp(tmp_path):
    rows = readings()
    data = rows["btc_book"]["data"]
    del data["event_ms"]
    for side in ("asks", "bids"):
        data[side][0].pop()
    path = tmp_path / "sample.jsonl"
    path.write_text(json.dumps(dict(index=0, samples=1, readings=rows)) + "\n")
    result = review(path)
    assert result["counts"]["receipt_only"] == 1 and not result["all_samples_event_aligned"]


def test_orders_at_same_price_are_counted_once_each():
    rows = readings()
    rows["okx_book"]["data"]["bids"].insert(0, ["1.5514", "16", "0", "1"])
    counts, _ = metrics(rows, (0, 0, 0))
    assert not counts["okx_spot_thin"]
    assert counts["both_narrow_and_sized"] == 1


def test_rate_limit_and_malformed_payload_do_not_disclose_body():
    import asyncio

    import httpx

    from scripts.paired_books import capture

    async def check():
        def respond(request):
            if request.url.host == "www.okx.com":
                return httpx.Response(429, headers={"Retry-After": "180"}, text="private")
            return httpx.Response(
                200,
                json={
                    "marketId": "USDT-AUD",
                    "snapshotId": 1,
                    "bids": [[1.25, 1]],
                    "asks": [[1.5, 2]],
                },
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            err = await capture(client, "okx_book")
            assert err == {"error": "FeedError", "retry": 180}
            assert (await capture(client, "btc_book"))["error"] == "TypeError"

    asyncio.run(check())


def test_fee_impact_uses_both_legs_without_summing_repeated_opportunities(tmp_path):
    rows = readings()
    rows["btc_book"]["data"]["asks"] = [["2", "25", 1]]
    rows["okx_book"]["data"]["bids"] = [["2.01", "15", "0", "1"]]
    rows["okx_book"]["data"]["asks"] = [["2.02", "15", "0", "1"]]
    path = tmp_path / "timed.jsonl"
    path.write_text(json.dumps(dict(index=0, samples=1, readings=rows)) + "\n")
    result = review(path)
    assert result["all_samples_event_aligned"] and result["timed_crosses_with_depth"] == 1
    assert result["hypothetical_max_aud"] == "0.07487500"
    assert result["counts"]["btc_markets_wide"] == 1


def dispute_poll(rows, when=T):
    return {
        "basis": "disagreement",
        "observed_ms": when,
        "conflict_key": "low=btc_markets/trade,high=okx_spot/trade",
        "conflict_detail": {
            "prices": {f"{name}/trade": rows[name]["data"]["aud_per_usdt"] for name in (BTCM, OKX)}
        },
        "venues": [
            {"source": name, "fresh": True, "trade": deepcopy(rows[name]["data"])}
            for name in (BTCM, OKX)
        ],
    }


def paired_path(tmp_path, *data):
    path = tmp_path / "observations.jsonl"
    path.write_text(
        "".join(
            json.dumps(dict(index=i, samples=len(data), readings=r)) + "\n"
            for i, r in enumerate(data)
        )
    )
    return path


def test_dispute_alignment_never_uses_future_observations(tmp_path):
    from scripts.review_disputes import join

    rows = readings()
    path = paired_path(tmp_path, rows)
    report = join([dispute_poll(rows, T - 1)], path)
    assert report["outcomes"] == {"no_timely_poll": 1}
    report = join([dispute_poll(rows, T + 3001)], path)
    assert report["joined"] == 0
    report = join([dispute_poll(rows, T + 1)], path)
    assert report["outcomes"] == {"expired": 1}
    report = join([dispute_poll(rows, T), dispute_poll(rows, T + 1)], path)
    assert report["outcomes"] == {"verified_pair_veto": 1}
    assert report["distinct_veto_pairs"] == 1
    costs = report["verified_veto_scenarios"]
    assert costs[5]["positive_10bp"] == 1 and costs[25]["positive_10bp"] == 0
    assert costs[25]["positive_0bp"] == 1


def test_distinguish_stale_books_and_unrelated_veto(tmp_path):
    from scripts.review_disputes import join

    rows = readings()
    rows["btc_book"]["data"]["event_ms"] = T - 15000
    rows["okx_book"]["data"]["event_ms"] = str(T - 15000)
    assert join([dispute_poll(rows, T + 1)], paired_path(tmp_path, rows))["outcomes"] == {
        "expired_book": 1
    }
    rows = readings()
    poll = dispute_poll(rows)
    poll["conflict_key"] = "low=coinjar/trade,high=okx_spot/trade"
    assert join([poll], paired_path(tmp_path, rows))["outcomes"] == {"other_veto": 1}


def test_matching_trade_requires_same_economics(tmp_path):
    from scripts.review_disputes import join

    rows = readings()
    path = paired_path(tmp_path, rows)
    poll = dispute_poll(rows)
    poll["venues"][0]["trade"]["native_id"] = "2"
    assert join([poll], path)["outcomes"] == {"different_trade": 1}
    poll = dispute_poll(rows)
    poll["venues"][0]["trade"]["quantity"] = "2"
    with pytest.raises(ValueError):
        join([poll], path)


def test_repeated_pair_is_one_dispute_identity(tmp_path):
    from scripts.review_disputes import join

    a = readings()
    for name in (BTCM, OKX):
        a[name]["data"]["trade_ms"] = T - 10000
    b = deepcopy(a)
    for row in b.values():
        row["end"] += 30000
        row["start"] += 30000
    for name in (BTCM, OKX):
        b[name]["data"]["received_ms"] += 30000
    b["btc_book"]["data"]["snapshot_id"] += 1
    b["btc_book"]["data"]["event_ms"] += 30000
    b["okx_book"]["data"]["event_ms"] = str(T + 30000)
    result = join([dispute_poll(a), dispute_poll(b, T + 30000)], paired_path(tmp_path, a, b))
    assert result["outcomes"] == {"verified_pair_veto": 2}
    assert result["distinct_veto_pairs"] == 1
    assert result["veto_books"]["trade_conflict"] == 2


def test_combined_audit_preserves_failed_acceptance_and_refuses_partial(tmp_path):
    from scripts.review_disputes import audit

    rows = readings()
    paired = paired_path(tmp_path, rows)
    shadow = tmp_path / "shadow.jsonl"
    entries = [dict(stage="start", evidence=dict(seconds=60))]
    for i in range(30):
        aud = dispute_poll(rows, T + i * 2000)
        entries.append(dict(stage="poll", evidence=dict(slot=i, aud=aud, trade=False)))
    shadow.write_text("".join(json.dumps(r) + "\n" for r in entries))
    with pytest.raises(ValueError):
        audit(shadow, paired)
    with shadow.open("a") as stream:
        final = dict(polls=30, trade=0, market_passed=False)
        stream.write(json.dumps(dict(stage="final", evidence=final)) + "\n")
    result = audit(shadow, paired)
    assert not result["market_passed"] and result["veto_polls"] == 30
    assert result["joined"] == result["distinct_veto_pairs"] == 1


@pytest.mark.parametrize("budget", ["0", "-1", "25.01"])
def test_stress_size_is_bounded(budget):
    with pytest.raises(ValueError):
        sweep([], [], Decimal(budget))
