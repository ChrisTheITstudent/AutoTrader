"""Offline single-venue comparison. No price, order or qualification output."""

import argparse
import json
from collections import Counter
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any

from app.market_data.aud_quote import (
    PAIR,
    SUBSCRIBE,
    AudQuote,
    ExpiredQuote,
    WideQuote,
    parse_quote,
)
from app.market_data.models import FeedError, integer
from scripts.kraken_book_shadow import Book
from scripts.kraken_capture import BOOK, LIMIT
from scripts.review_evidence import parse, require, unique

NS = 1_000_000_000
Row = dict[str, Any]


def recorded(row: Row) -> int:
    value = row["recorded_ns"]
    require(type(value) is int and 0 < value <= 4_102_444_800 * NS)
    return int(value)


def same_prices(a: AudQuote, b: AudQuote) -> bool:
    return Decimal(a.bid) == Decimal(b.bid) and Decimal(a.ask) == Decimal(b.ask)


def same_sizes(a: AudQuote, b: AudQuote) -> bool:
    return Decimal(a.bid_qty) == Decimal(b.bid_qty) and Decimal(a.ask_qty) == Decimal(b.ask_qty)


def outcome(tick: AudQuote | None, book: AudQuote | None) -> str:
    if tick and book:
        return "both_same_prices" if same_prices(tick, book) else "both_different_prices"
    return "ticker_only" if tick else "book_only" if book else "neither"


class Comparison:
    def __init__(self) -> None:
        self.book = Book()
        self.ticker: AudQuote | None = None
        self.ordered: AudQuote | None = None
        self.changed_at_event = False
        self.conflict_groups = 0
        self.size_conflicts = 0
        self.changed_size = False
        self.spaced: AudQuote | None = None
        self.sampled_out = 0
        self.spacing: Counter[str] = Counter()
        self.additional: Counter[str] = Counter()
        self.ticker_event = -1
        self.wide_tickers = 0
        self.acks: set[str] = set()
        self.frames: Counter[str] = Counter()
        self.samples: Counter[str] = Counter()
        self.ordered_samples: Counter[str] = Counter()

    def frame(self, msg: Row, received: int) -> None:
        if msg.get("method") == "subscribe":
            result = msg["result"]
            channel = result["channel"]
            expected = {"ticker": SUBSCRIBE, "book": BOOK}[channel]
            require(msg["success"] is True and result == {**expected, "symbol": PAIR})
            require(channel not in self.acks)
            self.acks.add(channel)
            return
        channel = msg["channel"]
        if channel == "status":
            require(msg["online"] is True)
        elif channel != "heartbeat":
            require(channel in self.acks)
            snapshot = msg["type"] == "snapshot"
            require(snapshot == (self.frames[channel] == 0))
            if channel == "book":
                self.book.apply(msg, received)
            else:
                try:
                    q = parse_quote(msg, received)
                except WideQuote as exc:
                    require(exc.event_ms >= self.ticker_event)
                    self.ticker_event = exc.event_ms
                    self.ticker = self.ordered = self.spaced = None
                    self.wide_tickers += 1
                except ExpiredQuote:
                    require(snapshot)
                else:
                    require(q.event_ms >= self.ticker_event)
                    if q.event_ms > self.ticker_event:
                        self.ticker_event = q.event_ms
                        self.ticker = self.ordered = q
                        self.changed_at_event = self.changed_size = False
                        # Model the two-second receipt filter alone. There is no
                        # storage or connection simulation in this offline replay.
                        if (
                            self.spaced and self.spaced.fresh(received)
                            and received - self.spaced.received_ms < 2000
                        ):
                            self.sampled_out += 1
                        else:
                            self.spaced = q
                    elif self.ticker is not None:
                        # Same-millisecond messages can carry distinct prices. Only
                        # compare the latest one after it arrives, with no age credit.
                        if not self.changed_at_event and not same_prices(q, self.ticker):
                            self.conflict_groups += 1
                            self.changed_at_event = True
                        if not self.changed_size and not same_sizes(q, self.ticker):
                            self.size_conflicts += 1
                            self.changed_size = True
                        self.ordered = q
        self.frames[channel] += 1

    def sample(self, now: int) -> None:
        def visible(q: AudQuote | None) -> AudQuote | None:
            return q if q and q.event_ms <= now and q.fresh(now) else None

        tick, book = visible(self.ticker), visible(self.book.quote)
        self.samples[outcome(tick, book)] += 1
        ordered = visible(self.ordered) if tick else None
        self.ordered_samples[outcome(ordered, book)] += 1
        spaced = visible(self.spaced)
        if spaced and tick:
            self.spacing["both"] += 1
        elif spaced:
            self.spacing["spaced_only"] += 1
        elif tick:
            self.spacing["unspaced_only"] += 1
            # Same-venue agreement is a diagnostic only. Count available
            # information at this instant, never a later same-ms correction.
            if self.changed_at_event or self.changed_size:
                self.additional["ambiguous_stamp"] += 1
            elif book is None:
                self.additional["book_absent"] += 1
            elif not same_prices(tick, book):
                self.additional["price_differs"] += 1
            elif not same_sizes(tick, book):
                self.additional["size_differs"] += 1
            else:
                self.additional["same_prices_and_sizes"] += 1
        else:
            self.spacing["neither"] += 1


def review(
    path: Path, *, before_frame: Callable[[int, int, int, Comparison], None] | None = None
) -> Row:
    """Use only frames logged before each two-second boundary. Reject partial captures."""
    require(0 < path.stat().st_size <= LIMIT)
    comparison = Comparison()
    with path.open("rb") as stream:
        start = parse(stream.readline(1024))
        require(start["stage"] == "start")
        seconds = integer(start["evidence"]["seconds"])
        require(60 <= seconds <= 3600)
        last = recorded(start)
        previous_elapsed = 0
        origin = frames = 0
        next_slot = 2 * NS
        while True:
            line = stream.readline(150001)
            require(len(line) <= 150000 and line.endswith(b"\n"))
            record = parse(line)
            at = recorded(record)
            data = record["evidence"]
            elapsed = integer(data["elapsed_ns"])
            require(last <= at <= last + 12 * NS)
            require(previous_elapsed <= elapsed <= previous_elapsed + 12 * NS)
            previous_elapsed = elapsed
            if not origin:
                origin = at - elapsed
                require(origin >= last)
            require(abs(at - elapsed - origin) < NS)
            # Compare just before each slot, never using a later frame.
            boundary = max(elapsed, at - origin)
            if record["stage"] == "final":
                boundary = elapsed
            if before_frame is not None:
                # Drain earlier observations against the state before this frame.
                end = origin + seconds * NS
                if record["stage"] == "final":
                    end = min(end, at)
                before_frame(origin, end, origin + boundary, comparison)
            while next_slot <= seconds * NS and next_slot <= boundary:
                comparison.sample((origin + next_slot) // 1_000_000)
                next_slot += 2 * NS
            if record["stage"] == "final":
                require(seconds * NS <= elapsed < (seconds + 1) * NS)
                require(integer(data["frames"]) == frames and not stream.read(1))
                break
            require(record["stage"] == "frame" and elapsed < seconds * NS)
            raw = data["raw"]
            require(isinstance(raw, str) and len(raw) <= 65536)
            parse(raw.encode())
            msg = json.loads(raw, parse_float=Decimal, object_pairs_hook=unique)
            comparison.frame(msg, at // 1_000_000)
            last = at
            frames += 1
    require(comparison.frames["book"] > 0 and comparison.frames["ticker"] > 0)
    require(comparison.samples.total() == comparison.spacing.total() == seconds // 2)
    require(comparison.additional.total() == comparison.spacing["unspaced_only"])
    return {
        "seconds": seconds,
        "polls": comparison.samples.total(),
        "frames": dict(comparison.frames),
        "outcomes": dict(comparison.samples),
        "last_arrival_outcomes": dict(comparison.ordered_samples),
        "same_ms_price_conflict_groups": comparison.conflict_groups,
        "same_ms_size_conflict_groups": comparison.size_conflicts,
        "receipt_spacing": {
            "interval_ms": 2000,
            "suppressed_frames": comparison.sampled_out,
            "freshness": dict(comparison.spacing),
            "unspaced_only_detail": dict(comparison.additional),
        },
        "wide_ticker_frames": comparison.wide_tickers,
        "venues": 1,
        "observation_only": True,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("journal", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(review(args.journal), indent=2))
    except (OSError, ValueError, ArithmeticError, KeyError, TypeError, FeedError):
        parser.error("Incomplete or invalid Kraken evidence")
