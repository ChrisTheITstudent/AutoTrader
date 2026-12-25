import json
from itertools import combinations

import pytest
from test_review_quote_gaps import poll, run

from app.market_data.aud_venues import IR
from scripts.liquidity_shadow import PRIMARY
from scripts.review_quote_exposure import exposure, review


def test_slots_not_adjacent_losses_and_first_tie(tmp_path):
    rows = [poll(i, "stale" if i in {1, 4, 7} else "fresh", published=i + 1) for i in range(30)]
    for i in (0, 29):
        rows[i]["evidence"]["aud"]["book"].update(fresh=False, quote=None)
    run(tmp_path, *rows)
    path = tmp_path / "shadow.jsonl"
    original = path.read_bytes()
    result = review(path)
    assert path.read_bytes() == original
    assert result["observation_only"] and not result["market_passed"]
    assert result["usable"] == 30 and result["usable_both_fresh"] == 25
    assert result["minimum_usable"] == 29 and result["margin_polls"] == 1
    kraken, reserve = result["sources"][PRIMARY], result["sources"][IR]
    assert kraken["sole_fresh"] == 2 and reserve["sole_fresh"] == 3
    assert kraken["shortest_breach"] == {"first_slot": 0, "slots": 30, "lost": 2}
    assert reserve["shortest_breach"] == {"first_slot": 1, "slots": 4, "lost": 2}
    assert reserve["worst_windows"] == [
        {"slots": 15, "first_slot": 0, "lost": 3},
        {"slots": 30, "first_slot": 0, "lost": 3},
    ]
    assert "bid" not in json.dumps(result)


def test_veto_and_missing_price_never_count_as_new_losses(tmp_path):
    rows = [poll(i, "stale", published=i + 1) for i in range(30)]
    rows[0]["evidence"]["aud"].update(basis="disagreement", quote_usable=False, quote_source=None)
    aud = rows[1]["evidence"]["aud"]
    aud["book"].update(fresh=False, quote=None)
    aud.update(basis="unavailable", fresh=False, quote_usable=False, quote_source=None)
    run(tmp_path, *rows)
    result = review(tmp_path / "shadow.jsonl")
    assert result["margin_polls"] == -1 and not result["quote_gate_passed"]
    assert result["sources"][IR]["sole_fresh"] == 28
    assert result["sources"][IR]["shortest_breach"] is None
    assert result["sources"][PRIMARY]["sole_fresh"] == 0


@pytest.mark.parametrize("vetoes", [2, 3])
def test_exactly_95_percent_is_below_gate(tmp_path, vetoes):
    rows = [poll(i, "stale", published=i + 1) for i in range(60)]
    for row in rows[:vetoes]:
        row["evidence"]["aud"].update(basis="disagreement", quote_usable=False, quote_source=None)
    run(tmp_path, *rows, seconds=120)
    path = tmp_path / "shadow.jsonl"
    result = review(path)
    assert result["minimum_usable"] == 58
    assert result["quote_gate_passed"] is (vetoes == 2)
    first = result["sources"][IR]["shortest_breach"]
    assert first == ({"first_slot": 2, "lost": 1, "slots": 1} if vetoes == 2 else None)


def test_incomplete_and_missing_slots_refused(tmp_path):
    path = tmp_path / "shadow.jsonl"
    run(tmp_path, poll(0), poll(2))
    with pytest.raises(ValueError):
        review(path)
    path.write_text("\n".join(path.read_text().splitlines()[:-1]))
    with pytest.raises(ValueError):
        review(path)


def test_shortest_window_against_exhaustive_search():
    for count in range(8):
        for selected in combinations(range(7), count):
            for margin in range(8):
                actual = exposure(list(selected), 7, margin)["shortest_breach"]
                options = [
                    (end - start, start)
                    for start in range(7)
                    for end in range(start + 1, 8)
                    if sum(start <= i < end for i in selected) > margin
                ]
                if options:
                    assert (actual["slots"], actual["first_slot"]) == min(options)
                else:
                    assert actual is None


def test_inconsistent_positive_market_verdict_is_rejected(tmp_path):
    rows = [poll(i, "stale", published=i + 1) for i in range(30)]
    for row in rows[:3]:
        row["evidence"]["aud"].update(basis="disagreement", quote_usable=False, quote_source=None)
    run(tmp_path, *rows)
    path = tmp_path / "shadow.jsonl"
    path.write_text(path.read_text().replace('"market_passed": false', '"market_passed": true'))
    with pytest.raises(ValueError):
        review(path)
