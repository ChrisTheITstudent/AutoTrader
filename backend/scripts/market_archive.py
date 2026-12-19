"""Export a bounded observation window or verify and replay it offline."""

import argparse
import json
import sys
import time
from pathlib import Path

from sqlalchemy.exc import SQLAlchemyError

from app.config import Settings
from app.db import make_engine
from app.market_data.archive import MAX_BYTES, capture, inspect, replay, save
from app.market_data.models import FeedError
from app.market_data.reference_models import PAIRS


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    export = commands.add_parser("export")
    export.add_argument("path", type=Path)
    export.add_argument("--symbol", required=True, choices=sorted(PAIRS))
    export.add_argument("--minutes", type=int, default=30, choices=range(1, 61), metavar="1-60")
    export.add_argument("--end-ms", type=int)
    for name in ("verify", "replay"):
        cmd = commands.add_parser(name)
        cmd.add_argument("path", type=Path)
        if name == "verify":
            cmd.add_argument("--require-full-minutes", action="store_true")
        if name == "replay":
            cmd.add_argument("--through-ms", type=int)
    args = parser.parse_args()
    try:
        if args.action == "export":
            end = time.time_ns() // 1_000_000 if args.end_ms is None else args.end_ms
            engine = make_engine(Settings().database_url)
            try:
                raw = capture(engine, args.symbol, end - args.minutes * 60_000, end)
                info = save(args.path, raw)
            finally:
                engine.dispose()
        else:
            with args.path.open("rb") as stream:
                raw = stream.read(MAX_BYTES + 1)
            info = inspect(raw)
            if args.action == "replay":
                for event in replay(raw, through_ms=args.through_ms):
                    print(json.dumps(event, sort_keys=True, separators=(",", ":")))
                return 0
        print(json.dumps(info, sort_keys=True, indent=2))
        if args.action == "verify" and args.require_full_minutes:
            return 0 if info["full_minutes_complete"] is True else 1
        return 0
    except FileExistsError:
        print("Destination already exists. Choose a new path.", file=sys.stderr)
    except (OSError, SQLAlchemyError, ValueError, FeedError) as exc:
        print(
            f"Archive operation failed ({type(exc).__name__}). Check the database, "
            "path, symbol, window and archive integrity.",
            file=sys.stderr,
        )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
