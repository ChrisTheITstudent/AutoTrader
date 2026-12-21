"""Run a pinned local archive plan with an isolated SQLite paper ledger."""

import argparse
import json
from pathlib import Path

from sqlalchemy import URL, create_engine

from app.market_data.archive import MAX_BYTES
from app.paper.history import Decision
from app.paper.ledger import run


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
    args = parser.parse_args()
    path = args.ledger.resolve()
    if path.suffix != ".db" or (args.mode != "new" and not path.is_file()):
        parser.error("Use a dedicated .db file. Resume and verify require an existing ledger.")
    rows = json.loads(read(args.plan, 1_000_000))
    if not isinstance(rows, list) or not rows or len(rows) > 10000:
        parser.error("Expected 1 to 10000 decisions")
    orders = tuple(Decision(**row) for row in rows)
    if sum(p.stat().st_size for p in args.archives) > MAX_BYTES * 4:
        parser.error("Archive batch too large")
    segments = [read(p, MAX_BYTES) for p in args.archives]
    if args.mode == "new":
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch(mode=0o600, exist_ok=False)
    engine = create_engine(URL.create("sqlite", database=str(path)), hide_parameters=True)
    try:
        print(json.dumps(run(engine, segments, orders, mode=args.mode), indent=2))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
