"""Paced offline ledger qualification with deterministic recovery drills."""

import json
import time
from decimal import Decimal
from pathlib import Path
from threading import Event
from typing import Any

from sqlalchemy import event, select

from app.db import make_engine
from app.paper.ledger import checkpoint, entries, run
from scripts.paper_endurance import scenario


class InjectedFault(Exception):
    pass


def reconcile(records: list[dict[str, Any]]) -> None:
    """Independent fixture totals including per-leg conservative rounding."""
    if len(records) != 180:
        raise ValueError("expected 180 postings")
    cash = Decimal("50")
    fees = Decimal("0")
    for i, row in enumerate(records):
        # 0.06 units. Ask 100, bid 99.99, FX 1.500/1.499, 10 bps on each leg.
        sell = i % 2 == 1
        cash += Decimal("8.97512338") if sell else Decimal("-9.018009")
        fees += Decimal("0.01797721060") if sell else Decimal("0.018009")
        basis = Decimal("0") if sell else Decimal("9.018009")
        after = row["after"]
        position = after["positions"]["BTCUSDT"]
        if (
            row["sequence"] != i + 1
            or row["status"] != "filled"
            or row["observed_delay_ms"] != 293
            or Decimal(row["vwap_usdt"]) != Decimal("99.99" if sell else "100")
            or Decimal(after["cash_aud"]) != cash
            or Decimal(after["fees_aud"]) != fees
            or Decimal(position["quantity"]) != Decimal("0" if sell else "0.06")
            or Decimal(position["basis_aud"]) != basis
            or Decimal(after["realized_aud"]) != cash + basis - 50
        ):
            raise ValueError(f"independent settlement mismatch at {i + 1}")


def exercise(directory: Path) -> dict[str, Any]:
    directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    path = directory / "paper.db"
    data, orders = scenario(1, paced=True)
    db = make_engine(f"sqlite:///{path.as_posix()}")
    pause = Event()
    start = time.monotonic()
    cpu = time.process_time()
    delays = []
    fired = False

    def pace(sequence: int) -> None:
        target = start + (sequence - 1) * 10
        time.sleep(max(0, target - time.monotonic()))
        lag = time.monotonic() - target
        if lag >= 10:
            raise RuntimeError("missed scheduling slot")
        delays.append(lag)

    def interrupt(conn: Any, cursor: Any, sql: str, params: Any, context: Any, many: bool) -> None:
        nonlocal fired
        if sql.startswith("INSERT INTO paper_entries"):
            if params[0] == 61:
                pause.set()
            if params[0] == 121 and not fired:
                fired = True
                raise InjectedFault

    event.listen(db, "before_cursor_execute", interrupt)
    try:
        paused = run(db, data, orders, mode="new", shutdown=pause, before_post=pace)
        if paused.get("status") != "paused" or paused["decisions"] != 61:
            raise RuntimeError("pause drill failed")
        print("Pause verified after 61 decisions", flush=True)
        db.dispose()
        try:
            run(db, data, orders, mode="resume", before_post=pace)
            raise RuntimeError("missing fault")
        except InjectedFault:
            db.dispose()
        with db.connect() as con:
            if con.scalar(select(checkpoint.c.sequence)) != 120:
                raise RuntimeError("rollback failed")
        print("Rollback verified at decision 121", flush=True)
        result = run(db, data, orders, mode="resume", before_post=pace)
        time.sleep(max(0, start + 1800 - time.monotonic()))
        db.dispose()
        if result != run(db, data, orders, mode="verify") or result.get("filled") != 180:
            raise RuntimeError("ledger verification failed")
        with db.connect() as con:
            records = [
                json.loads(row.record)
                for row in con.execute(select(entries).order_by(entries.c.sequence))
            ]
        reconcile(records)
        return dict(
            result=result,
            elapsed_s=time.monotonic() - start,
            cpu_s=time.process_time() - cpu,
            max_start_lag_s=max(delays),
            ledger_bytes=path.stat().st_size,
            pause_after=61,
            rollback_at=121,
        )
    finally:
        db.dispose()


if __name__ == "__main__":
    root = Path("logs") / f"wall-{time.time_ns()}"
    outcome = exercise(root)
    report = json.dumps(outcome, indent=2)
    (root / "result.json").write_text(report, encoding="utf8")
    print(report)
