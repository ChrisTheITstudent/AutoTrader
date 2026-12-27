"""Rebuild all synthetic outcomes and check the read-only dashboard projection."""

import sys
from pathlib import Path

from app.midnight.tape import Row, digest, wire
from scripts.adaptive_exits import check

FULL = "15e4e052eede41d217c2d532534038566f34d073555fee2d06eabe5b6dfd52aa"
SUMMARY = "daae9fe27c4cd40b8f2faa99b7d5915d05d3fcf6cde404e12c3eff99ece2b90d"
DASHBOARD = Path(__file__).resolve().parents[2] / "frontend" / "src" / "adaptive.json"


def verify(report: Row, saved: bytes) -> None:
    if digest(wire(report) + b"\n") != FULL:
        raise ValueError("changed synthetic adaptive study")
    profiles = [dict(name=p["name"], summary=p["summary"]) for p in report["profiles"]]
    summary = wire(dict(report, profiles=profiles)) + b"\n"
    if digest(summary) != SUMMARY or saved.replace(b"\r\n", b"\n") != summary:
        raise ValueError("changed dashboard comparison")


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("synthetic comparison verification takes no arguments")
    verify(check(), DASHBOARD.read_bytes())
    print("Verified the synthetic exit study and dashboard. No rule activated. Credit 0.")
