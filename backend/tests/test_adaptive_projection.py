"""Keep the checked dashboard tied to the offline study, including the final newline."""

import json

import pytest

from app.midnight.tape import digest, wire
from scripts import verify_adaptive as evidence


def test_dashboard_input_and_projection_checks(monkeypatch):
    saved = evidence.DASHBOARD.read_bytes().replace(b"\r\n", b"\n")
    assert digest(saved) == evidence.SUMMARY
    data = json.loads(saved)
    assert data["credit"] == 0 and data["activated"] is False
    assert len(data["profiles"]) == 2
    with pytest.raises(ValueError, match="study"):
        evidence.verify(data, saved)
    # Stand in for the 407 replays in the fast projection test only.
    for profile in data["profiles"]:
        profile.update(cases=[], replays=0)
    monkeypatch.setattr(evidence, "FULL", digest(wire(data) + b"\n"))
    evidence.verify(data, saved.replace(b"\n", b"\r\n"))
    with pytest.raises(ValueError, match="dashboard"):
        evidence.verify(data, saved[:-1])
