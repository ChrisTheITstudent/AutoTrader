import json
import sqlite3
from copy import deepcopy
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from test_review_drills import report as drill_report

from app.db import make_engine
from app.paper.ledger import entries, run
from scripts import paper_wall
from scripts.owner_m3 import peak_bytes, validate_paper
from scripts.paper_endurance import scenario


class Clock:
    now = 0.0

    def wait(self, delay):
        self.now += delay


@pytest.fixture
def clock(monkeypatch):
    fake = Clock()
    monkeypatch.setattr(
        paper_wall,
        "time",
        SimpleNamespace(
            sleep=fake.wait, monotonic=lambda: fake.now, process_time=lambda: fake.now / 4
        ),
    )
    return fake


def test_recovery_and_independent_audit(clock, tmp_path):
    path = tmp_path / "one"
    evidence = paper_wall.exercise(path)
    assert validate_paper(evidence) == []
    assert clock.now == 1800
    assert peak_bytes() > 0
    with pytest.raises(FileExistsError):
        paper_wall.exercise(path)
    with sqlite3.connect(path / "paper.db") as db:
        rows = [
            json.loads(r[0])
            for r in db.execute("SELECT record FROM paper_entries ORDER BY sequence")
        ]
    for key in ("fees_aud", "cash_aud", "realized_aud"):
        altered = deepcopy(rows)
        altered[112]["after"][key] = "0"
        with pytest.raises(ValueError, match="113"):
            paper_wall.reconcile(altered)
    with pytest.raises(ValueError):
        paper_wall.reconcile(rows[:-1])
    for key, value in (
        ("elapsed_s", 1799),
        ("max_start_lag_s", 10),
        ("pause_after", 60),
        ("rollback_at", 120),
        ("ledger_bytes", 0),
    ):
        assert validate_paper({**evidence, key: value})
    evidence["result"]["balance"]["fees_aud"] = "0"
    assert validate_paper(evidence) == ["paper_accounting"]


def test_suspension_is_not_filled_in(clock, tmp_path):
    paper_wall.time.sleep = lambda delay: clock.wait(delay + 11)
    with pytest.raises(RuntimeError, match="missed scheduling"):
        paper_wall.exercise(tmp_path / "slow")


def test_lock_and_retry(tmp_path):
    path = tmp_path / "locked.db"
    data, orders = scenario(1)
    engine = make_engine(f"sqlite:///{path}?timeout=0.05")
    import sqlalchemy

    with sqlite3.connect(path) as other:

        def block(seq):
            if seq == 4:
                other.execute("BEGIN IMMEDIATE")

        with pytest.raises(sqlalchemy.exc.OperationalError, match="locked"):
            run(engine, data, orders, mode="new", before_post=block)
        other.rollback()
    with engine.connect() as con:
        assert list(con.scalars(select(entries.c.sequence).order_by(entries.c.sequence))) == [
            1,
            2,
            3,
        ]
    engine.dispose()
    result = run(engine, data, orders, mode="resume")
    assert result["filled"] == 16
    assert result == run(engine, data, orders, mode="verify")
    engine.dispose()


def test_owner_refuses_non_windows(monkeypatch):
    from scripts import owner_m3

    monkeypatch.setattr(owner_m3.platform, "system", lambda: "Linux")
    with pytest.raises(ValueError, match="Windows"):
        owner_m3.execute("a" * 40)


def test_owner_collects_worker_failure(tmp_path, monkeypatch):
    from scripts import owner_m3

    monkeypatch.setattr(owner_m3, "BACKEND", tmp_path)
    monkeypatch.setattr(owner_m3, "platform", SimpleNamespace(system=lambda: "Windows"))
    monkeypatch.setattr(owner_m3, "sys", SimpleNamespace(version_info=(3, 12)))
    monkeypatch.setattr(owner_m3, "revision", lambda: "a" * 40)
    monkeypatch.setattr(owner_m3, "launch", lambda name, folder: 124 if name == "paper" else 1)
    assert owner_m3.execute("a" * 40) == 1
    [report] = tmp_path.glob("logs/m3-*/report.json")
    result = json.loads(report.read_text())
    assert result["passed"] is False and set(result["failures"]) >= {"paper_exit", "market_exit"}


def test_owner_environment(monkeypatch, tmp_path):
    from scripts import owner_m3

    def fake(cmd, **kwargs):
        assert kwargs["env"]["AUTOTRADER_DEPTH_SAMPLE_MS"] == "250"
        assert "AUTOTRADER_DATABASE_URL" not in kwargs["env"]
        assert "PYTHONPATH" not in kwargs["env"]
        assert cmd[-2] == "market" and kwargs["timeout"] == 2400
        return SimpleNamespace(returncode=0)

    monkeypatch.setenv("AUTOTRADER_DATABASE_URL", "must-be-ignored")
    monkeypatch.setenv("PYTHONPATH", "irrelevant")
    monkeypatch.setattr(owner_m3.subprocess, "run", fake)
    assert owner_m3.launch("market", tmp_path) == 0


@pytest.mark.parametrize(
    "fatal,missed,fresh,expected,corrupt",
    [
        (False, 0, 1, [], None),
        (True, 0, 1, [], None),
        (False, 0, 1, [], "clock"),
        (False, 0, 1, [], "malformed"),
        (False, 1, 1, ["market_missed_slots"], None),
        (False, 0, 0, ["kraken_aud_quote_absent_5m"], None),
        (False, 1, 0, ["market_missed_slots", "kraken_aud_quote_absent_5m"], None),
    ],
)
def test_owner_flags_without_changing_aggregate_gate(
    clock, tmp_path, monkeypatch, fatal, missed, fresh, expected, corrupt,
):
    from scripts import owner_m3

    monkeypatch.setattr(owner_m3, "BACKEND", tmp_path)
    monkeypatch.setattr(owner_m3, "platform", SimpleNamespace(system=lambda: "Windows"))
    monkeypatch.setattr(owner_m3, "sys", SimpleNamespace(version_info=(3, 12)))
    monkeypatch.setattr(owner_m3, "revision", lambda: "b" * 40)

    def assess(market, *, require_timing):
        assert require_timing is True
        return []

    monkeypatch.setattr(owner_m3, "assess", assess)
    windows = [
        {"aud_quote": fresh if i in (1, 5) else 150, "quote_primary": 0} for i in range(6)
    ]
    monkeypatch.setattr(owner_m3, "review", lambda rows: {"windows": windows})

    def fake(name, folder):
        diagnostic = b"Exception in callback private" if fatal and name == "market" else b""
        (folder / f"{name}.err").write_bytes(diagnostic)
        (folder / f"{name}.peak").write_text("8192")
        if name == "paper":
            (folder / "paper.json").write_text(json.dumps(paper_wall.exercise(folder / "ledger")))
        else:
            market = drill_report(loss=False)
            if missed:
                market.pop("healthy_poll_percent")
                for key in market["healthy_polls"]:
                    market["healthy_polls"][key] -= missed
                for row in market["reference_drills"][0].values():
                    row["polls"] -= missed
                    row["both_eligible_polls"] -= missed
                    for key in row["eligible_polls"]:
                        row["eligible_polls"][key] -= missed
            if corrupt == "malformed":
                market["reference_drills"][0]["ETHUSDT"]["fallback_polls"] = []
            elif corrupt:
                market["reference_drills"][0]["ETHUSDT"]["recovered_ms"] = 1
            market.update({
                "aud_disagreement_polls": 2,
                "aud_evidence": {"gap_open": True},
                "healthy_polls": {**market["healthy_polls"], "aud_trade": 855},
                "polls": 900 - missed,
                "scheduled_polls": 900,
                "missed_slots": missed,
            })
            (folder / "market.out").write_text(json.dumps(market))
            (folder.parent / "soak-test.jsonl").write_text(json.dumps({"evidence": market}))
        return 0

    monkeypatch.setattr(owner_m3, "launch", fake)
    assert owner_m3.execute("b" * 40) == int(fatal or bool(corrupt))
    [report] = tmp_path.glob("logs/m3-*/report.json")
    result = json.loads(report.read_text())
    flags = ["aud_provider_disagreement", "aud_gap_open_at_end"]
    if not missed:
        flags.append("aud_trade_at_minimum")
    assert result["review_flags"] == flags + expected
    assert result["passed"] is (not fatal and not corrupt)
    assert ("inconsistent_drill_evidence" in result["failures"]) == bool(corrupt)
    assert ("market_async_error" in result["failures"]) == fatal
    assert "private" not in report.read_text()


def test_callback_evidence(tmp_path):
    from scripts.owner_m3 import callback_errors

    path = tmp_path / "market.err"
    path.write_bytes(b"DeprecationWarning: harmless\n")
    assert callback_errors(path) == 0
    path.write_bytes(b"Fatal error on transport\r\nasyncio.exceptions.InvalidStateError\n")
    assert callback_errors(path) == 2
