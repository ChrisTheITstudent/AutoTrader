"""The sensitivity check changes the gap only, and cannot change any exit settings."""

from decimal import Decimal as D

import pytest

from app.exits.learner import Model
from app.exits.paths import CUTOFF, REVIEWS
from app.exits.rules import Reading, review
from scripts.trailing_review import BANDS, pairs, select


@pytest.mark.parametrize("peak,mark", [
    (".049", "-.01"), (".05", ".03"), (".05", ".03000001"),
    (".20", ".14"), (".20", ".14000001"), (".24", ".19"),
])
def test_anchor_matches_original_including_equal_floor(peak, mark):
    model = Model(CUTOFF, 7, ((1, 2),) * 9)
    readings = tuple(Reading(t, D(mark), D(peak), D("0"), D("0"), D("0")) for t in REVIEWS)
    first = next(i for i, r in enumerate(readings)
                 if review("Trailing", r, model)["action"] == "Sell")
    assert select(readings, 30, 2) == first
    if D(peak) < D(".05"):
        assert all(select(readings, *band) == len(readings)-1 for band in BANDS)
    if peak == ".24":
        assert select(readings, 20, 2) == 0 and first == len(readings)-1


def test_pullback_pairs_share_every_tick_until_after_the_third_sale_can_settle():
    cases = pairs()
    assert len({w.name for w in cases}) == len(cases) == 20
    for a, b in zip(cases[::2], cases[1::2], strict=True):
        assert a.probes == b.probes and a.ticks[:18] == b.ticks[:18]
        assert a.ticks[18] != b.ticks[18]
        assert a.ticks[17].at_ms - a.ticks[0].at_ms == REVIEWS[2] + 1000
