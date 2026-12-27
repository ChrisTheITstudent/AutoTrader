"""Fixed synthetic tape. Illustrative prices, sessions, sizes and costs only."""

from dataclasses import replace
from decimal import Decimal

from .evidence import WINDOWS, Frame, in_session
from .models import CATALOGUE, Book

# Bid, ask, available size on each side. Matching share symbols use different venues.
_LEVELS = {
    "coin-a": ("150.00", "150.10", "1"),
    "coin-b": ("150.00", "150.10", "1"),
    "us-share": ("49.99", "50.00", "20"),
    "au-share": ("29.99", "30.00", "4"),
    "fund": ("9.98", "10.00", "4"),
    "currency": ("1.1050", "1.1052", "100"),
    "metal": ("64.99", "65.00", "2"),
}


def _sample(seq: int, name: str, at: int) -> Frame:
    books: list[Book] = []
    for item in CATALOGUE:
        if not in_session(item, at):
            continue
        if name == "Interruption" and item.id == "coin-a":
            continue
        bid, ask, size = _LEVELS[item.id]
        if item.id == "coin-a" and seq >= 3:
            bid, ask = "152.00", "152.12"
        if item.id == "fund" and name == "Recovery":
            bid, ask = "9.99", "10.01"
        sample = Book(
            item.id,
            item.venue,
            seq,
            at - 100,
            at - 25,
            Decimal(bid),
            Decimal(ask),
            Decimal(size),
            Decimal(size),
        )
        if name == "Interruption":
            if item.id == "coin-b":
                sample = replace(sample, event_ms=at - 1_001)
            if item.id == "au-share":
                sample = replace(sample, bid_qty=Decimal("0.5"))
            if item.id == "fund":
                sample = replace(sample, bid=Decimal("5.01"), ask=Decimal("5.03"))
        books.append(sample)
    books.append(
        Book(
            "USDT/AUD",
            "SIM-USDT",
            seq,
            at - 80,
            at - 20,
            Decimal("1.4950"),
            Decimal("1.4960"),
            Decimal(200),
            Decimal(200),
        )
    )
    if name not in ("Interruption", "Weekend"):
        books.append(
            Book(
                "USD/AUD",
                "SIM-USD",
                seq,
                at - 90,
                at + 1 if name == "FX delay" else at - 20,
                Decimal("1.5000"),
                Decimal("1.5010"),
                Decimal(200),
                Decimal(200),
            )
        )
    return Frame(name, at, tuple(books))


def example() -> tuple[Frame, ...]:
    return tuple(_sample(n, name, at) for n, (name, at) in enumerate(WINDOWS, 1))
