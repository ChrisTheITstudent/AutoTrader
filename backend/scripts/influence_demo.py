"""Replay invented BTC and ETH observations with a deliberately delayed third trade."""

import hashlib
import json

from app.db import Base, make_engine
from app.influences import evaluate, verify
from app.market_data.archive import capture
from app.market_data.depth_models import SNAPSHOT_LIMIT, TOP_LEVELS
from app.market_data.depth_storage import save_depth
from app.market_data.micro_models import AggregateTrade
from app.market_data.micro_storage import save_micro

START = 1_800_000_000_000
SYMBOLS = ("BTCUSDT", "ETHUSDT")
OFFSETS = (0, 999, 1000, 1001, 14_999, 15_000, 15_001, 15_601)


def example() -> tuple[tuple[bytes, ...], tuple[int, ...]]:
    """Use the existing archive writer in an isolated in-memory database."""
    times = tuple(START + t for t in OFFSETS)
    db = make_engine("sqlite://")
    try:
        Base.metadata.create_all(db)
        for symbol, mid, direction in ((SYMBOLS[0], 100, 1), (SYMBOLS[1], 200, -1)):
            save_depth(db, {
                "symbol": symbol, "update_id": 1, "event_ms": START, "received_ms": START + 20,
                "bids": [[str(mid - n), str(2 + direction) if n == 1 else "1"]
                         for n in range(1, 6)],
                "asks": [[str(mid + n), str(2 - direction) if n == 1 else "1"]
                         for n in range(1, 6)],
                "known_bid_levels": 5, "known_ask_levels": 5,
                "snapshot_limit_per_side": SNAPSHOT_LIMIT, "display_levels_per_side": TOP_LEVELS,
            }, START + 50)
            trades = []
            # The third trade occurs at +600 ms but reaches the observer only at +1000 ms.
            for i, received in enumerate((20, 340, 1000), start=1):
                at = START + (i - 1) * 300
                trades.append(AggregateTrade(
                    symbol=symbol, trade_id=i, trade_ms=at, event_ms=at, first_id=i, last_id=i,
                    price=str(mid + (i - 2) * direction), quantity="2" if i == 1 else "1",
                    buyer_maker=(i == 2) if direction == 1 else (i != 2),
                    received_ms=START + received, origin="websocket",
                ))
            save_micro(db, trades, [])
        return tuple(capture(db, s, START, times[-1] + 1) for s in SYMBOLS), times
    finally:
        db.dispose()


def main() -> None:
    segments, times = example()
    report = evaluate(segments, times, source="synthetic")
    pin = hashlib.sha256(report).hexdigest()
    # Recreate both archives independently before checking the original report.
    verify(report, pin, *example(), source="synthetic")
    document = json.loads(report)
    rows = document["rows"]
    print(json.dumps({
        "scope": "m5_synthetic_offline",
        "verified": True,
        "format": document["format"],
        "report_sha256": pin,
        "measurements": len(rows),
        "available": sum(r["value"] is not None for r in rows),
        "source_usage": document["source_usage"],
        "return_bps_evidence": {
            entry["symbol"]: entry["evidence"] for entry in document["coverage"]
            if entry["key"] == "return_bps"
        },
        "at_1001_ms": {
            s: {
                r["key"]: r["value"] for r in rows
                if r["symbol"] == s and r["at_ms"] == START + 1001
            } for s in SYMBOLS
        },
        "third_trade_received_offset_ms": 1000,
        "last_price_usdt": {
            s: [
                {"offset_ms": r["at_ms"] - START, "value": r["value"], "reason": r["reason"]}
                for r in rows if r["symbol"] == s and r["key"] == "last_price"
                and r["at_ms"] - START in (0, 999, 1000, 1001, 15_601)
            ] for s in SYMBOLS
        },
    }, sort_keys=True))


if __name__ == "__main__":
    main()
