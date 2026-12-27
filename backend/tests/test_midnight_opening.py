"""Synthetic lots must be genuine M4 postings before the isolated boundary exercise."""

import json
from decimal import Decimal

import pytest

from app.backtest.design import BTC, ETH, START
from app.midnight.opening import _report, opening
from app.paper.history import Position


@pytest.mark.parametrize("asset", (BTC, ETH))
@pytest.mark.parametrize("partial", (False, True))
@pytest.mark.parametrize("stress", (False, True))
def test_one_reconciled_opening(asset: str, partial: bool, stress: bool) -> None:
    initial = opening(asset, partial, stress)
    assert initial.at_ms == initial.limits.at_ms == START + 3000
    assert initial.limits.opening == initial.limits.peak == 50
    assert not (initial.limits.blocked or initial.limits.stopped or initial.limits.suspended)
    assert initial.filled == "0.060" and initial.cancelled == ("0.001" if partial else "0.000")
    account = initial.portfolio
    basis = Decimal("9.02702025" if stress else "9.01800900")
    assert account.positions[asset] == Position(Decimal("0.060"), basis)
    assert account.positions[ETH if asset == BTC else BTC] == Position()
    assert account.realized_aud == 0 and account.cash_aud + basis == 50
    assert account.fees_aud == basis - 9
    assert initial.limits.equity == Decimal("49.93912127" if stress else "49.95711438")
    report = json.loads(_report(asset, partial, stress))
    assert initial.journal == report["journal_sha256"]
    assert report["pending"] is None
    records = [row["record"] for row in report["events"]]
    assert [r["sequence"] for r in records] == list(range(1, 8))
    assert records[3]["decision"]["status"] == "reserved"
    assert records[3]["request"]["order_id"] == initial.order_id
    posted = records[5 if stress else 4]["outcome"]
    assert posted["status"] == ("partial" if partial else "filled")
    assert posted["order_id"] == initial.order_id
    assert posted["available_ms"] == START + (2500 if stress else 2000)
    assert records[-1]["observation"]["qualified_until_ms"] == initial.at_ms
    assert report["performance"]["days"] == []


def test_openings_do_not_share_mutable_positions() -> None:
    current = opening(BTC, False, False)
    current.portfolio.positions.clear()
    assert opening(BTC, False, False).portfolio.positions[BTC].quantity == Decimal("0.060")
    assert len({opening(s, p, c).journal
                for s in (BTC, ETH) for p in (False, True) for c in (False, True)}) == 8


def test_refuse_unrecognised_inputs_and_substitution(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValueError):
        opening("another-symbol", False, False)
    with pytest.raises(ValueError):
        opening(ETH, 1, False)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        opening(ETH, False, 0)  # type: ignore[arg-type]
    substitute = _report(BTC, True, True)
    monkeypatch.setattr("app.midnight.opening._report", lambda *args: substitute)
    with pytest.raises(ValueError, match="changed opening evidence"):
        opening(BTC, False, True)
