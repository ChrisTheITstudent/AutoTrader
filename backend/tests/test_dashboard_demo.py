"""Check the published fixture independently of the full M7 replay test."""

import json
from decimal import Decimal
from pathlib import Path

import pytest

from app.backtest.replay import sha
from scripts.dashboard_demo import project
from scripts.strategy_demo import PIN

LEDGER = Path(__file__).resolve().parents[2] / "frontend" / "src" / "ledger.json"


@pytest.mark.parametrize("bad", [b"", b"not JSON", b'{"source":"synthetic"}', b'{"source":"live"}'])
def test_only_pinned_evidence_reaches_the_json_decoder(bad):
    with pytest.raises(ValueError, match="unverified M7 report"):
        project(bad)


def test_shared_clock_and_independent_balances():
    raw = LEDGER.read_text(encoding="ascii")
    digest = "cb116fdd8d130db6c895111c91faf70969ea1d0aa488238aee66f50af7fe8018"
    assert sha(raw.encode("ascii")) == digest
    data = json.loads(raw)
    assert (data["source"], data["sha256"], data["initial"]) == ("synthetic", PIN, "50.00")
    windows = data["windows"]
    assert [w["id"] for w in windows] == ["continuation", "reversal", "mixed"]
    for n, w in enumerate(windows):
        assert w["start"] == 1_800_972_000_000 + n * 86_400_000
        times = w["times"]
        assert times == [*range(0, 10000, 500), *range(3600000, 86400000, 3600000), 86399999]
        assert len(w["ticks"]) == 44
        assert [a["id"] for a in w["accounts"]] == [
            "primary", "challenger", "stress", "btc", "eth", "cash",
        ]
        for a in w["accounts"]:
            assert not (a["issues"] or a["stopped"] or a["suspended"])
            assert a["points"][0] == "50.00" and len(a["points"]) == 44
            assert len(a["journal"]) == 64
            if a["id"] == "cash":
                assert a["fills"] == [] and a["points"] == ["50.00"] * 44
            elif a["id"] in ("btc", "eth"):
                buy, = a["fills"]
                assert buy["side"] == "buy" and Decimal(buy["realised"]) == 0
                assert Decimal(buy["cash"]) < Decimal(a["points"][-1])
            else:
                posted = Decimal(0)
                buys = [d for d in a["decisions"] if d["symbol"] is not None]
                assert len(a["fills"]) == 2 * len(buys)
                for i, decision in enumerate(buys):
                    entry, exit_fill = a["fills"][i * 2:i * 2 + 2]
                    assert entry["symbol"] == exit_fill["symbol"] == decision["symbol"]
                    assert entry["side"] == "buy" and exit_fill["side"] == "sell"
                    delay = 1000 if a["id"] == "stress" else 500
                    assert times[entry["i"]] == times[decision["i"]] + delay
                    assert times[exit_fill["i"]] == times[entry["i"]] + 2000
                    posted = Decimal(exit_fill["realised"])
                    assert Decimal(exit_fill["cash"]) == 50 + posted
                assert Decimal(a["points"][-1]) == 50 + posted


def test_labels_and_costs_distinguish_marked_positions_from_closed_trades():
    first, reversal, mixed = json.loads(LEDGER.read_text(encoding="ascii"))["windows"]
    primary, challenger, stress, btc, eth, cash = first["accounts"]
    assert primary["drawdown"] == "0.087463018828"
    assert primary["fills"][0]["price"] == "100.01"
    assert primary["fills"][-1]["fees"] == "0.07238596440"
    assert primary["fills"][-1]["realised"] == "0.11707843"
    assert stress["fills"][-1]["realised"] == "0.07728678"
    assert challenger["points"][-1] == "49.73110952"
    assert reversal["accounts"][0]["points"][-1] == "49.74906157"
    assert [a["points"][-1] for a in (btc, eth, cash)] == ["50.13573299", "49.86645236", "50.00"]
    skipped = mixed["accounts"][2]
    assert not skipped["fills"]
    assert [d["reason"] for d in skipped["decisions"]] == ["no_positive_edge"] * 2
