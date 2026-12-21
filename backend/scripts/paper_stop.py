"""Permanently stop one offline SQLite replay, preserving its recorded positions."""

import argparse
import sqlite3
from contextlib import closing
from pathlib import Path

from app.paper.stop import seal


def stop(path: Path) -> int:
    target = path.resolve(strict=True)
    if target.suffix != ".db" or not target.is_file():
        raise ValueError("Expected an existing dedicated paper .db file")
    with closing(sqlite3.connect(target.as_uri() + "?mode=rw", uri=True)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        [(count, manifest)] = db.execute(
            "SELECT sequence,manifest FROM paper_checkpoint WHERE id=1"
        )
        db.execute("UPDATE paper_checkpoint SET manifest=? WHERE id=1", (seal(manifest, count),))
        return int(count)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger", type=Path)
    count = stop(parser.parse_args().ledger)
    print(f"Emergency stop committed after {count} decisions. No liquidation performed.")


if __name__ == "__main__":
    main()
