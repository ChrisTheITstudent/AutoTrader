"""Replay verified M2 event availability through isolated in-memory AUD snapshots."""

import argparse
import json
from pathlib import Path

from app.db import make_engine
from app.market_data.archive import inspect, replay
from app.market_data.aud_quote import AudQuote
from app.market_data.aud_reference import AudRate, AudReference, KrakenPublicAudSource
from app.market_data.aud_venues import IR, PAIR, VenueTrade
from scripts.liquidity_shadow import PRIMARY, Comparison, Row
from scripts.review_evidence import require


def apply_event(ref: AudReference, row: Row) -> None:
    data = row["data"].copy()
    source = data.pop("source")
    require(data.pop("pair") == PAIR and row["available_ms"] == data["received_ms"])
    if row["kind"] == "aud_quote":
        require(source in (IR, PRIMARY))
        feed = ref.book if source == IR else ref.quotes
        feed.quote = AudQuote(**data)
        feed.state = "observing"
    elif row["kind"] == "aud":
        require(source == PRIMARY)
        ref.rate = AudRate(**data)
        ref.state = "observing"
    else:
        require(row["kind"] == "aud_venue")
        worker = next(v for v in ref.venues if v.source == source)
        worker.trade = VenueTrade(source=source, pair=PAIR, **data)
        # Archives don't record discovery or connection status. Model a healthy
        # venue only in this offline fixture. Event and receipt expiry still apply.
        worker.until = float("inf")
        worker.state = "observing"


def historical(raw: bytes) -> Row:
    meta = inspect(raw)
    events = (e for e in replay(raw) if e["kind"] in {"aud", "aud_quote", "aud_venue"})
    pending = next(events, None)
    engine = make_engine("sqlite://")
    try:
        ref = AudReference(engine, KrakenPublicAudSource(), True, True, True, book_enabled=True)
        comparison = Comparison()
        for now in range(meta["start_ms"], meta["end_ms"], 2000):
            while pending is not None and pending["available_ms"] <= now:
                apply_event(ref, pending)
                pending = next(events, None)
            snapshot = ref.snapshot([], now)
            snapshot["observed_ms"] = now
            comparison.sample(snapshot, snapshot["basis"] == "last_trade", aligned=False)
        return comparison.report() | {
            "mode": "historical_fx_only",
            "sha256": meta["sha256"],
            "start_ms": meta["start_ms"],
            "end_ms": meta["end_ms"],
        }
    finally:
        engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    print(json.dumps(historical(parser.parse_args().archive.read_bytes()), indent=2))
