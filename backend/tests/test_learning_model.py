"""Algebra, strict numeric boundaries and non-executable checkpoint recovery."""

import json
from dataclasses import FrozenInstanceError
from decimal import ROUND_FLOOR, Context, Inexact, localcontext
from hashlib import sha256

import pytest

from app.learning.model import Model, restore

ZERO = "0.000000000000"
X = ("1.000000000000", "-2.000000000000")


def test_cold_start_and_two_gradient_steps_are_reproducible():
    with localcontext(Context(prec=3, rounding=ROUND_FLOOR, traps=[Inexact])):
        cold = Model()
        assert cold.predict(X) == cold.prior() == "0.500000000000"
        win = cold.update(X, True)
        # Weight increments are 0.25 * (1 - 0.5) * [1, 1, -2].
        assert win == Model(1, 1, "0.125000000000", ("0.125000000000", "-0.250000000000"))
        assert win.prior() == "0.666666666667"
        assert win.predict(X) == "0.679178699175"  # sigmoid(0.75)
        assert win.predict((ZERO, ZERO)) == "0.531209373374"  # sigmoid(0.125)
        loss = win.update(X, False)
        assert loss == Model(2, 1, "-0.044794674794", ("-0.044794674794", "0.089589349588"))
        assert loss.prior() == cold.prior()
        assert loss.predict(X) == "0.433209562229"
        assert cold == Model() and win == cold.update(X, True)
        with pytest.raises(FrozenInstanceError):
            cold.wins = 1


@pytest.mark.parametrize("bad", [
    [], list(X), (), X[:1], (*X, ZERO), (0.0, ZERO), (True, ZERO), ("+1.000000000000", ZERO),
    ("0", ZERO), ("NaN", ZERO), ("-Infinity", ZERO), ("1e-12", ZERO), ("00.000000000000", ZERO),
    ("2.000000000001", ZERO), (ZERO, "-2.000000000001"), ("0.0000000000000", ZERO),
])
def test_reject_malformed_or_out_of_range_features(bad):
    with pytest.raises(ValueError):
        Model().predict(bad)
    with pytest.raises(ValueError):
        Model().update(bad, True)


@pytest.mark.parametrize("label", [None, 1, 0, 0.5, "false"])
def test_label_must_be_a_boolean(label):
    with pytest.raises(ValueError):
        Model().update(X, label)


def test_snapshot_reproduces_the_same_next_step_and_rejects_mismatched_pins():
    trained = Model().update(X, False)
    raw = trained.snapshot()
    pin = sha256(raw).hexdigest()
    recovered = restore(raw, pin)
    assert recovered.snapshot() == raw
    assert recovered.update(X, True) == trained.update(X, True)
    for data in (raw[:-1], b"", b"X" * 513, bytearray(raw), Model().snapshot()):
        with pytest.raises(ValueError, match="digest"):
            restore(data, pin)
    with pytest.raises(ValueError, match="digest"):
        restore(raw, pin.upper())


@pytest.mark.parametrize("changes", [
    {"wins": True}, {"seen": 1.0}, {"seen": 10001}, {"wins": -1}, {"wins": 2},
    {"rate": "0.5"}, {"bias": "0.250000000001"}, {"bias": "-" + ZERO},
    {"slopes": [ZERO]}, {"slopes": [ZERO, "-0.500000000001"]}, {"slopes": [0.0, ZERO]},
    {"format": "autotrader.learning.logistic.v2"}, {"source": "external"}, {"extra": True},
])
def test_reject_invalid_state_even_with_recomputed_digest(changes):
    data = json.loads(Model().update(X, True).snapshot())
    raw = json.dumps({**data, **changes}, sort_keys=True, separators=(",", ":")).encode()
    with pytest.raises(ValueError, match="snapshot"):
        restore(raw, sha256(raw).hexdigest())


def test_noncanonical_or_missing_fields_are_refused_and_training_is_bounded():
    raw = Model().snapshot()
    duplicate = b'{"bias":"0.000000000000",' + raw[1:]
    for data in (b"{}", b"[]", b"\xff", raw + b" ", duplicate):
        with pytest.raises(ValueError, match="snapshot"):
            restore(data, sha256(data).hexdigest())
    with pytest.raises(ValueError, match="update"):
        Model(10_000, 5000).update(X, True)
