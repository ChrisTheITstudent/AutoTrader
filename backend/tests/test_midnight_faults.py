"""Continuity cannot be reconstructed from a changed or incomplete synthetic history."""

import json
from typing import Any

import pytest

from app.backtest.design import ETH
from app.midnight.study import review
from app.midnight.tape import CHANNELS, FIRST, LAST, STEP, Plan, Row, Tape, digest, record, wire


@pytest.fixture(scope="module")
def tape() -> Tape:
    captured = record(Plan())
    assert review(Plan(), captured).status == "verified"
    return captured


def _refused(tape: Tape) -> None:
    result = review(Plan(), tape)
    assert result.status == "withheld" and result.reason
    assert result.net_aud is None and result.return_pct is None and result.days == ()
    assert result.credited_trades == 0
    assert result.credited_learning_days == result.credited_paper_days == 0
    assert result.qualified is False and result.source == "synthetic"


def _rechain(rows: list[Row]) -> Tape:
    """Repair every link after an edit. Integrity alone must never establish coverage."""
    result = [wire(rows[0])]
    for event in rows[1:]:
        result.append(wire(dict(event, run=digest(result[0]), previous=digest(result[-1]))))
    return tuple(result)


def _rows(tape: Tape) -> list[Row]:
    return [json.loads(block) for block in tape]


def test_every_record_and_its_position_matter(tape: Tape) -> None:
    _refused(())
    for i in range(len(tape)):
        _refused(tape[:i] + tape[i+1:])
        if i:
            rows = _rows(tape)
            del rows[i]
            _refused(_rechain(rows))
    for i in range(1, len(tape)-1):
        rows = _rows(tape)
        rows[i], rows[i+1] = rows[i+1], rows[i]
        _refused(_rechain(rows))


@pytest.mark.parametrize("channel", CHANNELS)
def test_each_channel_requires_ordered_coverage_at_both_midnights(
    tape: Tape, channel: str,
) -> None:
    for midnight in (FIRST, LAST):
        rows = _rows(tape)
        barrier = next(i for i, row in enumerate(rows) if row.get("kind") == "closed_before"
                       and row["at"] == midnight)
        delivery = rows[barrier-1]["feeds"]
        index = CHANNELS.index(channel)
        original = delivery.pop(index)
        _refused(_rechain(rows))
        delivery.insert(index, original)
        for field, value in (
            ("phase", 0), ("phase", float(index+1)), ("first", original["first"]-1),
            ("last", original["last"]+1), ("step_ms", STEP+1), ("count", True),
            ("event_ms", midnight), ("received_ms", midnight-STEP-1),
            ("received_ms", midnight+1),
        ):
            delivery[index] = dict(original, **{field: value})
            _refused(_rechain(rows))
        delivery[index] = original
        counts = rows[barrier]["through"]
        counts[channel] -= 1
        _refused(_rechain(rows))
        del counts[channel]
        _refused(_rechain(rows))


@pytest.mark.parametrize("channel,field,value", [
    ("orders", "known", False), ("orders", "pending", "unresolved"),
    ("orders", "entry", "other"), ("orders", "filled", "0.061"),
    ("orders", "cancelled", "0.001"), ("orders", "journal", "0"*64),
    ("orders", "emergency", True), ("orders", "known", 1),
    ("btc_provider", "selected", "unobserved"), ("eth_provider", "fresh", False),
    ("btc_provider", "symbol", ETH), ("eth_provider", "disagreement", True),
    ("aud", "usable", False), ("aud", "aligned", False), ("aud", "source", "other"),
    ("aud", "bid", "1.501"), ("aud", "size", "0"), ("aud", "trade", "1.590"),
    ("btc_depth", "bids", []), ("eth_depth", "asks", []),
])
def test_relinked_payload_cannot_supply_its_own_authority(
    tape: Tape, channel: str, field: str, value: object,
) -> None:
    rows = _rows(tape)
    # A short defect in the middle of the day still invalidates the period.
    rows[2]["feeds"][CHANNELS.index(channel)]["value"][field] = value
    _refused(_rechain(rows))


def test_internal_gap_cannot_hide_inside_a_compressed_span(tape: Tape) -> None:
    rows = _rows(tape)
    # Make every channel agree that it stopped one pulse early. Matching
    # histories on either side do not prove coverage in the missing slot.
    rows[2]["until"] -= STEP
    for feed in rows[2]["feeds"]:
        feed["count"] -= 1
        feed["last"] -= 1
    _refused(_rechain(rows))
    rows = _rows(tape)
    # An event in the earlier slot cannot already include a later receipt.
    rows[2]["feeds"][0]["received_ms"] += STEP
    _refused(_rechain(rows))
    rows = _rows(tape)
    rows[2]["feeds"][1]["phase"] = rows[2]["feeds"][0]["phase"]
    _refused(_rechain(rows))


def test_a_midnight_quote_cannot_be_used_for_the_previous_close(tape: Tape) -> None:
    rows = _rows(tape)
    cut = next(i for i, row in enumerate(rows) if row.get("kind") == "closed_before")
    old, barrier, new = rows[cut-1:cut+2]
    for delta in (
        {"at": FIRST+1}, {"received_ms": FIRST+1}, {"received_ms": FIRST-1},
        {"phase": 1}, {"phase": False}, {"kind": "events"},
    ):
        rows[cut] = dict(barrier, **delta)
        _refused(_rechain(rows))
    rows[cut] = barrier
    old["feeds"][0]["value"] = new["feeds"][0]["value"]
    _refused(_rechain(rows))


def test_resend_is_idempotent_only_next_to_the_original(tape: Tape) -> None:
    clean = review(Plan(), tape)
    assert clean.status == "verified" and clean.net_aud is not None
    for i in range(1, len(tape)-1):
        duplicate = tape[:i+1] + (tape[i],) + tape[i+1:]
        verified = review(Plan(), duplicate)
        assert verified.status == "verified"
        assert (verified.net_aud, verified.return_pct, verified.days) == (
            clean.net_aud, clean.return_pct, clean.days,
        )
        assert not verified.qualified and verified.credited_trades == 0
        _refused(tape[:i+2] + (tape[i],) + tape[i+2:])
        changed = wire(dict(json.loads(tape[i]), at=FIRST+1))
        _refused(tape[:i+1] + (changed,) + tape[i+1:])


@pytest.mark.parametrize("other", [
    Plan(asset=ETH), Plan(partial=True), Plan(stress=True), Plan(path="reversal"),
])
def test_different_run_cannot_supply_confirmations(tape: Tape, other: Plan) -> None:
    foreign = record(other)
    _refused(foreign)
    _refused(tape[:3] + foreign[3:])
    _refused(_rechain(_rows(tape[:3] + foreign[3:])))


def test_identity_and_canonical_encoding(tape: Tape) -> None:
    for delta in (
        {"format": "v0"}, {"source": "real"}, {"initial_aud": "51.00"},
        {"account": "fixed-lot@2"}, {"journal": "0"*64}, {"step_ms": STEP*2},
    ):
        rows = _rows(tape)
        rows[0].update(delta)
        _refused(_rechain(rows))
    for bad in (b"", b"\xff", b"[", b"null", b"{}", b"NaN", b" " + tape[1],
                b'{"kind":"events",' + tape[1][1:]):
        _refused((tape[0], bad, *tape[2:]))
    wrong_types: tuple[Any, ...] = (None, 1, 0.1, [], {}, "valid-looking")
    for bad in wrong_types:
        _refused((tape[0], bad, *tape[2:]))
    _refused((tape[0], b"[" * 3000 + b"]" * 3000, *tape[2:]))
    _refused((tape[0], b"x" * 16385, *tape[2:]))
    _refused((tape[0],) * 33 + tape[1:])
