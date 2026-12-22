"""Read-only AUD shadow comparison. No orders, application callbacks or rate output."""

import argparse
import json
import time
from collections import Counter
from collections.abc import Iterator
from decimal import Decimal, localcontext
from pathlib import Path
from typing import Any

from app.market_data.aud_quote import MAX_AGE, AudQuote
from app.market_data.aud_venues import IR, MAX_RECEIPT_AGE_MS, MAX_TRADE_AGE_MS, PAIR, VENUES
from app.market_data.models import FeedError, decimal_text, integer
from scripts.review_evidence import parse, require

Row = dict[str, Any]
PRIMARY = "kraken_spot"
SIZE = Decimal("25")
FEE = Decimal("0.001")


def trade_prices(aud: Row, now: int) -> list[Decimal]:
    records = {v["source"]: v for v in aud["venues"]}
    require(len(records) == len(aud["venues"]) and set(records) == set(VENUES))
    prices = []
    for source in (PRIMARY, *VENUES):
        if source == PRIMARY:
            fresh, item = aud["trade_fresh"], aud["rate"]
        else:
            fresh, item = records[source]["fresh"], records[source]["trade"]
        require(type(fresh) is bool)
        if not fresh:
            continue
        if source != PRIMARY:
            require(item["source"] == source and item["pair"] == PAIR)
        require(0 <= now - integer(item["trade_ms"]) <= MAX_TRADE_AGE_MS)
        require(0 <= now - integer(item["received_ms"]) <= MAX_RECEIPT_AGE_MS)
        prices.append(Decimal(decimal_text(item["aud_per_usdt"], positive=True)))
    return prices


class Comparison:
    def __init__(self) -> None:
        self.previous: dict[str, AudQuote] = {}
        self.pending: dict[str, AudQuote] = {}
        self.persistence: Counter[str] = Counter()
        self.last = -1
        self.streak = 0
        self.start_events: dict[str, int] = {}
        self.outcomes: Counter[str] = Counter()
        self.gaps: Counter[str] = Counter()
        self.metrics: Counter[str] = Counter()
        self.worst_cost = Decimal(0)

    def check(self, aud: Row, now: int, aligned: bool) -> str:
        require(aud["source"] == PRIMARY and aud["pair"] == PAIR)
        book = aud["book"]
        require(book["source"] == IR)
        if aud["basis"] == "disagreement" or aud.get("conflict_key"):
            return "conflict_veto"
        if aud.get("quote_usable") is not True:
            return "unavailable"
        if aud["basis"] not in {"last_trade", "quote_midpoint"} or aud["fresh"] is not True:
            return "unavailable"
        observations = (
            (PRIMARY, aud["quote_state"], aud["quote_fresh"], aud["quote"]),
            (IR, book["state"], book["fresh"], book["quote"]),
        )
        quotes = []
        for name, state, fresh, raw in observations:
            if state != "observing" or fresh is not True:
                continue
            quote = AudQuote(**raw)
            if not quote.fresh(now) or quote.event_ms > now or now - quote.received_ms > MAX_AGE:
                continue
            old = self.previous.get(name)
            if old and (quote.event_ms < old.event_ms or quote.received_ms < old.received_ms):
                return "regression"
            if (
                old
                and quote.event_ms == old.event_ms
                and (quote.bid, quote.ask, quote.bid_qty, quote.ask_qty)
                != (old.bid, old.ask, old.bid_qty, old.ask_qty)
            ):
                return "revision"
            self.previous[name] = quote

            quotes.append(quote)
        if len(quotes) != 2:
            return "missing_book"
        if abs(quotes[0].event_ms - quotes[1].event_ms) > 5000:
            return "time_skew"
        if aligned:
            symbols = aud["symbols"]
            require(len(symbols) == 2 and {s["symbol"] for s in symbols} == {"BTCUSDT", "ETHUSDT"})
            for symbol in symbols:
                stamp = symbol["price_event_ms"]
                if symbol["indicative_aud"] is None or not 0 <= now - integer(stamp) <= MAX_AGE:
                    return "unaligned"
                if any(abs(stamp - q.event_ms) > MAX_AGE for q in quotes):
                    return "unaligned"
        prices = trade_prices(aud, now)
        if (aud["basis"] == "last_trade") != bool(prices):
            return "trade_mismatch"
        bid = min(Decimal(q.bid) for q in quotes)
        ask = max(Decimal(q.ask) for q in quotes)
        limits = [bid, ask, *prices]
        if (max(limits) - min(limits)) * 100 > min(limits):
            return "range_veto"
        if (ask - bid) * 10000 > bid * 25:
            return "combined_spread"
        if max(Decimal(q.bid) for q in quotes) >= min(Decimal(q.ask) for q in quotes):
            return "no_overlap"
        for q in quotes:
            if min(Decimal(q.bid_qty) * Decimal(q.bid), Decimal(q.ask_qty) * Decimal(q.ask)) < SIZE:
                return "thin"
        # Conservative FX-only buy then sell, fees on each conversion. No fill assumed.
        cost = 10000 * (1 - bid * (1 - FEE) / (ask * (1 + FEE)))
        self.worst_cost = max(self.worst_cost, cost)
        return "supported"

    def sample(self, aud: Row, trade: bool, *, aligned: bool = True) -> str:
        require(type(trade) is bool)
        now = integer(aud["observed_ms"])
        require(now > self.last)
        if now - self.last > 3000:
            self.streak = 0
        self.last = now
        self.metrics["baseline_trade"] += int(trade)
        if aud.get("quote_fresh") is True:
            self.metrics["primary_fresh"] += 1
        if isinstance(aud.get("book"), dict) and aud["book"].get("fresh") is True:
            self.metrics["backup_fresh"] += 1
        try:
            with localcontext() as ctx:
                ctx.prec = 100
                reason = self.check(aud, now, aligned)
        except (KeyError, TypeError, ValueError, ArithmeticError, FeedError):
            reason = "invalid"
        self.streak = self.streak + 1 if reason == "supported" else 0
        if self.streak == 1:
            self.start_events = {key: q.event_ms for key, q in self.previous.items()}
        if self.streak and (
            self.streak < 3
            or any(self.previous[key].event_ms <= stamp for key, stamp in self.start_events.items())
        ):
            reason = "stabilising"
        if reason == "supported":
            self.metrics["overlap" if trade else "quote_only"] += 1
        # Retrospective only. Never change the prior observation or feed this
        # result back into qualification. A missing slot resets the streak.
        if self.pending:
            if reason != "supported":
                self.persistence["lost_support"] += 1
            elif any(
                self.previous[name].event_ms <= old.event_ms for name, old in self.pending.items()
            ):
                self.persistence["unconfirmed"] += 1
            elif all(
                Decimal(self.previous[name].bid) >= Decimal(old.bid)
                and Decimal(self.previous[name].ask) <= Decimal(old.ask)
                for name, old in self.pending.items()
            ):
                self.persistence["retained"] += 1
            else:
                self.persistence["price_worsened"] += 1
        self.pending = self.previous.copy() if reason == "supported" else {}
        if not trade:
            basis = aud.get("basis")
            if basis == "last_trade":
                self.gaps["unaligned_trade"] += 1
            elif basis == "quote_midpoint":
                self.gaps["midpoint"] += 1
            elif basis == "disagreement":
                self.gaps["disagreement"] += 1
            else:
                self.gaps["unavailable"] += 1
        self.outcomes[reason] += 1
        return reason

    def report(self) -> Row:
        return {
            "observation_only": True,
            "polls": self.outcomes.total(),
            "baseline_trade": self.metrics["baseline_trade"],
            "reported_primary_fresh": self.metrics["primary_fresh"],
            "reported_backup_fresh": self.metrics["backup_fresh"],
            "supported_with_trade": self.metrics["overlap"],
            "supported_without_trade": self.metrics["quote_only"],
            "baseline_misses": dict(self.gaps),
            "next_poll": dict(self.persistence) | {"pending": int(bool(self.pending))},
            "reasons": dict(self.outcomes),
            "worst_screened_fx_round_trip_bps": format(self.worst_cost, ".4f")
            if self.worst_cost
            else None,
        }


def compare(rows: Iterator[Row]) -> Row:
    first = next(rows, None)
    if first is None or first["stage"] != "start":
        raise ValueError("Missing shadow header")
    seconds = integer(first["evidence"]["seconds"])
    require(60 <= seconds <= 3600)
    comparison = Comparison()
    slot = -1
    final = None
    for row in rows:
        require(final is None)
        data = row["evidence"]
        if row["stage"] == "final":
            final = data
            continue
        require(row["stage"] == "poll" and slot < integer(data["slot"]) < (seconds + 1) // 2)
        if data["slot"] != slot + 1:
            comparison.streak = 0
        slot = data["slot"]
        aud = data["aud"]
        require(
            data["trade"]
            is (
                aud["basis"] == "last_trade"
                and len(aud["symbols"]) == 2
                and all(item["indicative_aud"] is not None for item in aud["symbols"])
            )
        )
        comparison.sample(aud, data["trade"])
    report = comparison.report()
    if final is not None:
        require(integer(final["polls"]) == report["polls"] > 0)
        require(integer(final["trade"]) == report["baseline_trade"])
        require(type(final["market_passed"]) is bool)
    return report | {
        "complete": final is not None,
        "scheduled": (seconds + 1) // 2,
        "market_passed": final["market_passed"] if final else None,
    }


def records(path: Path, follow: bool = False) -> Iterator[Row]:
    """Only consume flushed complete lines. A stopped producer cannot imply success."""
    with path.open("rb") as stream:
        since = time.monotonic()
        limit = 45.0
        while True:
            start = stream.tell()
            raw = stream.readline(65537)
            require(len(raw) <= 65536)
            if raw.endswith(b"\n"):
                row = parse(raw)
                yield row
                if row["stage"] == "final":
                    require(not stream.read(1))
                    return
                limit = 120.0 if row["stage"] == "start" else 45.0
                since = time.monotonic()
            elif not follow or start == 0 or time.monotonic() - since >= limit:
                require(not raw)
                return
            else:
                stream.seek(start)
                time.sleep(0.25)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("journal", type=Path)
    parser.add_argument("--follow", action="store_true", help="Wait for appended observations")
    args = parser.parse_args()
    result = compare(records(args.journal, args.follow))
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["complete"] else 2)
