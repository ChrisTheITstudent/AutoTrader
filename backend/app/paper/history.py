"""Verified archive inputs and a single chronological, offline paper portfolio."""

import json
import re
from bisect import bisect_left, bisect_right
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from decimal import Context, Decimal, localcontext
from typing import Any, Literal, cast

from app.market_data import archive
from app.market_data.aud_quote import AudQuote
from app.market_data.depth_models import TOP_LEVELS
from app.market_data.models import FeedError, integer
from app.paper.replay import ZERO, Balance, Costs, Intent, Sample, _settle

Row = dict[str, Any]
Venue = Literal["kraken_spot", "independent_reserve"]
START = Decimal("50.00")
TTL = 15_000


def encode(value: object) -> str:
    return json.dumps(value, default=str, sort_keys=True, allow_nan=False, separators=(",", ":"))


@dataclass(frozen=True)
class Decision:
    order_id: str
    symbol: str
    side: Literal["buy", "sell"]
    quantity: str
    decision_ms: int

    def __post_init__(self) -> None:
        if (
            not all(
                isinstance(v, str) for v in (self.symbol, self.order_id, self.quantity, self.side)
            )
            or type(self.decision_ms) is not int
        ):
            raise ValueError("invalid decision field type")


@dataclass(frozen=True)
class Position:
    quantity: Decimal = ZERO
    basis_aud: Decimal = ZERO


@dataclass(frozen=True)
class Portfolio:
    positions: dict[str, Position]
    cash_aud: Decimal = START
    fees_aud: Decimal = ZERO
    realized_aud: Decimal = ZERO

    def post(self, symbol: str, fill: Balance) -> "Portfolio":
        positions = dict(self.positions)
        positions[symbol] = Position(fill.quantity, fill.basis_aud)
        old_basis = self.positions[symbol].basis_aud
        realized = self.realized_aud + fill.cash_aud - self.cash_aud + fill.basis_aud - old_basis
        total = sum((p.basis_aud for p in positions.values()), ZERO)
        if (
            fill.cash_aud < 0
            or realized != fill.realized_aud
            or fill.quantity < 0
            or fill.basis_aud < 0
            or (fill.quantity == 0 and fill.basis_aud != 0)
            or fill.cash_aud + total != START + realized
        ):
            raise ValueError("portfolio reconciliation failed")
        return Portfolio(positions, fill.cash_aud, fill.fees_aud, realized)


class History:
    def __init__(self, segments: list[bytes]) -> None:
        if not segments:
            raise ValueError("missing archives")
        self.digests: list[str] = []
        self.books: dict[str, list[Row]] = {}
        self.times: dict[str, list[int]] = {}
        self.quotes: dict[Venue, list[AudQuote]] = {"kraken_spot": [], "independent_reserve": []}
        ends: dict[str, int] = {}
        shared: dict[tuple[Venue, int], AudQuote] = {}
        for raw in segments:
            meta = archive.inspect(raw)
            symbol = meta["symbol"]
            if symbol in ends and ends[symbol] != meta["start_ms"]:
                raise ValueError("non-contiguous segments")
            ends[symbol] = meta["end_ms"]
            self.digests.append(meta["sha256"])
            books = self.books.setdefault(symbol, [])
            times = self.times.setdefault(symbol, [])
            for event in archive.replay(raw):
                row = event["data"]
                if event["kind"] == "depth":
                    if books and row["update_id"] <= books[-1]["update_id"]:
                        raise ValueError("depth sequence regression")
                    books.append(row)
                    times.append(event["available_ms"])
                elif event["kind"] == "aud_quote":
                    source = cast(Venue, row["source"])
                    quote = AudQuote(
                        **{k: v for k, v in row.items() if k not in ("source", "pair")}
                    )
                    key = (source, quote.event_ms)
                    if shared.setdefault(key, quote) != quote:
                        raise ValueError("conflicting FX observations")
        for (venue, _), item in sorted(shared.items()):
            self.quotes[venue].append(item)
        # An older delayed quote must never displace a newer observed event.
        for venue, items in self.quotes.items():
            latest: list[AudQuote] = []
            for item in sorted(items, key=lambda q: (max(q.event_ms, q.received_ms), q.event_ms)):
                if not latest or item.event_ms > latest[-1].event_ms:
                    latest.append(item)
            self.quotes[venue] = latest

    def fx(self, now: int) -> tuple[Venue, AudQuote]:
        for venue, quotes in self.quotes.items():
            i = bisect_right(quotes, now, key=lambda q: max(q.event_ms, q.received_ms))
            if i and quotes[i - 1].fresh(now):
                return venue, quotes[i - 1]
        raise FeedError("unusable_fx")

    def known(self, symbol: str, now: int) -> Row:
        index = bisect_right(self.times[symbol], now)
        if not index:
            raise FeedError("missing_mark")
        book = self.books[symbol][index - 1]
        if (
            now - book["event_ms"] > TTL
            or now - book["received_ms"] > TTL
            or any(len(book[k]) != TOP_LEVELS for k in ("asks", "bids"))
        ):
            raise FeedError("unusable_mark")
        return book

    def execution(self, symbol: str, arrival: int) -> tuple[int, Row]:
        times = self.times[symbol]
        for i in range(bisect_left(times, arrival), len(times)):
            if times[i] > arrival + TTL:
                break
            book = self.books[symbol][i]
            if book["event_ms"] >= arrival:
                return times[i], book
        raise FeedError("no_execution_book")


def simulate(history: History, orders: tuple[Decision, ...], costs: Costs) -> Iterator[str]:
    account = Portfolio({s: Position() for s in history.books})
    used: dict[tuple[str, int, str], Decimal] = {}
    seen: set[str] = set()
    clock = -1
    for sequence, order in enumerate(orders, 1):
        log: Row = dict(sequence=sequence, decision=asdict(order), before=asdict(account))
        with localcontext(Context(prec=160)):
            try:
                if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", order.order_id):
                    raise FeedError("invalid_id")
                if order.order_id in seen:
                    raise FeedError("duplicate_order")
                seen.add(order.order_id)
                symbol = order.symbol
                if symbol not in account.positions or order.side not in ("buy", "sell"):
                    raise FeedError("unsupported_order")
                at = integer(order.decision_ms)
                if at < clock:
                    raise FeedError("out_of_order")
                clock = at
                known = history.known(symbol, at)
                side = "asks" if order.side == "buy" else "bids"
                price = known[side][0][0]
                intent = Intent(order.order_id, order.side, order.quantity, at, price)
                log.update(reference_update=known["update_id"], reference_price=price)
                arrival = at + costs.latency_ms
                clock = arrival + TTL
                clock, book = history.execution(symbol, arrival)
                log.update(available_ms=clock, execution_update=book["update_id"])
                source, fx = history.fx(clock)
                sample = Sample(intent, book, fx, source)
                log["sample"] = asdict(sample)
                other = ZERO
                if order.side == "buy":
                    for name, pos in account.positions.items():
                        if name != symbol and pos.quantity:
                            mark = history.known(name, clock)
                            log["other_mark"] = mark
                            other += max(
                                pos.basis_aud,
                                pos.quantity * Decimal(mark["asks"][0][0]) * Decimal(fx.ask),
                            )
                own = account.positions[symbol]
                before = Balance(
                    account.cash_aud,
                    own.quantity,
                    own.basis_aud,
                    account.fees_aud,
                    account.realized_aud,
                )
                fill = _settle(
                    sample,
                    symbol,
                    costs,
                    before,
                    log,
                    used,
                    other_exposure=other,
                    available_ms=clock,
                )
                account = account.post(symbol, fill)
                log["status"] = "filled"
            except FeedError as exc:
                log.update(status="rejected", reason=str(exc))
            log.update(after=asdict(account), clock_ms=clock)
        yield encode(log)
