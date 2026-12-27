"""Time and provenance checks for isolated synthetic, single-level observations."""

from dataclasses import dataclass
from decimal import Context, Decimal, localcontext

from .models import CATALOGUE, FX_TICK, Book, Instrument

_HOUR = 3_600_000
_DAY = 24 * _HOUR
MONDAY = 1_736_121_600_000  # 2025-01-06 UTC. An invented week, no host clock.
WINDOWS = (
    ("Opening", MONDAY + 1_000),
    ("Interruption", MONDAY + 3_000),
    ("Recovery", MONDAY + 5_000),
    ("Later session", MONDAY + 14 * _HOUR + 1_000),
    ("FX delay", MONDAY + 14 * _HOUR + 3_000),
    ("Session end", MONDAY + 21 * _HOUR),
    ("Weekend", MONDAY + 5 * _DAY + _HOUR),
)
# UTC, half-open intervals for the fixtures only. No holiday or DST inference.
_HOURS = {"SIM-US": (14, 21), "SIM-AU": (0, 6), "SIM-FX": (0, 24), "SIM-M": (0, 24)}
_RATES = {"USD/AUD": ("SIM-USD", FX_TICK), "USDT/AUD": ("SIM-USDT", FX_TICK)}
_SOURCES = {x.id: (x.venue, x.tick) for x in CATALOGUE} | _RATES


@dataclass(frozen=True, slots=True)
class Frame:
    name: str
    at: int
    books: tuple[Book, ...]


def in_session(item: Instrument, at: int) -> bool:
    if item.market == "crypto":
        return True
    day, offset = divmod(at - MONDAY, _DAY)
    start, end = _HOURS[item.venue]
    return day % 7 < 5 and start * _HOUR <= offset < end * _HOUR


def _positive(value: Decimal) -> bool:
    return (
        type(value) is Decimal
        and value.is_finite()
        and Decimal("0") < value <= Decimal("100000000")
        and value.as_tuple().exponent in range(-8, 9)
    )


def _validate(book: Book, previous: Book | None) -> None:
    if type(book) is not Book or type(book.key) is not str or book.key not in _SOURCES:
        raise ValueError("unknown instrument or conversion")
    source, tick = _SOURCES[book.key]
    if type(book.source) is not str or book.source != source:
        raise ValueError("unexpected synthetic source")
    if any(
        type(n) is not int or not 0 < n <= 4_102_444_800_000
        for n in (book.seq, book.event_ms, book.received_ms)
    ):
        raise ValueError("invalid sequence or clock")
    if book.event_ms > book.received_ms:
        raise ValueError("receipt precedes event")
    if previous and (
        book.seq <= previous.seq
        or book.event_ms <= previous.event_ms
        or book.received_ms < previous.received_ms
    ):
        raise ValueError("repeated or reordered observation")
    if not all(_positive(v) for v in (book.bid, book.ask, book.bid_qty, book.ask_qty)):
        raise ValueError("invalid price or size")
    with localcontext(Context(prec=64)):
        if book.bid >= book.ask or book.bid % tick or book.ask % tick:
            raise ValueError("invalid spread or tick")


def index(frame: Frame, prior: dict[str, Book]) -> dict[str, Book]:
    # Each frame stands alone. History rejects replayed quotes, never fills a gap.
    if type(frame.books) is not tuple or len(frame.books) > len(_SOURCES):
        raise ValueError("invalid synthetic frame")
    current: dict[str, Book] = {}
    for book in frame.books:
        if type(book) is not Book or type(book.key) is not str or book.key in current:
            raise ValueError("ambiguous observation")
        _validate(book, prior.get(book.key))
        current[book.key] = book
    return current


def _missing(book: Book | None, at: int, leg: str) -> str | None:
    if book is None:
        return f"{leg} missing"
    if book.received_ms > at:
        return f"{leg} not yet received"
    if at - book.event_ms > 1_000:
        return f"{leg} stale"
    return None


def gap(item: Instrument, at: int, book: Book | None, fx: Book | None) -> str | None:
    issue = _missing(book, at, "Price")
    if issue or book is None:
        return issue
    if not in_session(item, book.event_ms):
        return "Price outside session"
    if item.quote == "AUD":
        return None
    issue = _missing(fx, at, f"{item.quote}/AUD rate")
    if issue or fx is None:
        return issue
    if abs(book.event_ms - fx.event_ms) > 250:
        return "Price and rate too far apart"
    return None
