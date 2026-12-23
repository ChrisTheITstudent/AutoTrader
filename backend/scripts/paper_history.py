"""Run a pinned local archive plan with an isolated SQLite paper ledger."""

import argparse
import json
import signal
from pathlib import Path
from threading import Event

from sqlalchemy import URL, create_engine

from app.market_data.archive import MAX_BYTES
from app.paper.history import Decision, LimitDecision
from app.paper.ledger import ReplayStopped, run
from app.paper.venue import Limit, Rules
from scripts.profit_report import profit_report


def read(path: Path, limit: int) -> bytes:
    with path.open("rb") as stream:
        payload = stream.read(limit + 1)
    if len(payload) > limit:
        raise ValueError("input too large")
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("new", "resume", "verify"))
    parser.add_argument("ledger", type=Path)
    parser.add_argument("plan", type=Path)
    parser.add_argument("archives", nargs="+", type=Path)
    parser.add_argument(
        "--exchange-info", type=Path, help="Pinned Binance Spot symbol filters for limit replay"
    )
    parser.add_argument("--profit-report", type=Path, help="New local JSON file, verify only")
    args = parser.parse_args()
    if args.profit_report and args.mode != "verify":
        parser.error("Profit reports require verify mode")
    path = args.ledger.resolve()
    if path.suffix != ".db" or (args.mode != "new" and not path.is_file()):
        parser.error("Use a dedicated .db file. Resume and verify require an existing ledger.")
    rows = json.loads(read(args.plan, 1_000_000))
    if not isinstance(rows, list) or not rows or len(rows) > 10000:
        parser.error("Expected 1 to 10000 decisions")
    rules = None
    orders: tuple[Decision, ...]
    if args.exchange_info:
        symbols = json.loads(read(args.exchange_info, 8_000_000))["symbols"]
        rules = {r["symbol"]: Rules.parse(r) for r in symbols}
        if len(rules) != len(symbols):
            parser.error("duplicate venue rules")
        orders = tuple(LimitDecision(**{**row, "limit": Limit(**row["limit"])}) for row in rows)
    else:
        orders = tuple(Decision(**row) for row in rows)
    if sum(p.stat().st_size for p in args.archives) > MAX_BYTES * 4:
        parser.error("Archive batch too large")
    segments = [read(p, MAX_BYTES) for p in args.archives]
    if args.mode == "new":
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch(mode=0o600, exist_ok=False)
    engine = create_engine(URL.create("sqlite", database=str(path)), hide_parameters=True)
    shutdown = Event()
    previous = {
        sig: signal.signal(sig, lambda *_: shutdown.set())
        for sig in (signal.SIGINT, signal.SIGTERM)
    }
    try:
        result = run(engine, segments, orders, mode=args.mode, rules=rules, shutdown=shutdown)
        if args.profit_report:
            report = profit_report(result, segments, orders, rules)
            with args.profit_report.open("x", encoding="utf-8") as output:
                json.dump(report, output, indent=2)
        print(json.dumps(result, indent=2))
        if result.get("status") == "paused":
            raise SystemExit(130)
    except ReplayStopped as exc:
        raise SystemExit(str(exc)) from exc
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
        engine.dispose()


if __name__ == "__main__":
    main()
