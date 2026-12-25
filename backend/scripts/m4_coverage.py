"""Count raw provider inputs and gaps on the exact offline archive clock."""

from app.market_data.models import SOURCE, integer
from app.market_data.reference_models import PAIRS
from app.paper.history import History
from app.risk.reconcile import MAX_ARCHIVE_BYTES, archive_times
from app.risk.recording import Frame, read_tape


def complete_inputs(frame: Frame) -> bool:
    """Availability claims on a frame with both books, even if comparison later disagrees."""
    aud = frame.aud
    return (
        frame.symbols.keys() == PAIRS.keys() and frame.orders_known
        and aud.quote_usable and aud.quote is not None
        and aud.quote_source is not None and aud.basis == "last_trade"
        and aud.trade_aligned and aud.trade is not None and aud.trade_source is not None
        and aud.conflict is None and all(
            item.book is not None and item.primary_fresh and item.state == "primary"
            and item.selected is not None
            and item.selected.get("source") == SOURCE and item.selected.get("symbol") == symbol
            and item.price.fresh and item.price.indicative_aud is not None
            for symbol, item in frame.symbols.items()
        )
    )


def timing(raw: bytes, segments: list[bytes]) -> dict[str, int]:
    """Count unique instants. Both categories include their overlap. No eligibility verdict."""
    if not segments or sum(map(len, segments)) > MAX_ARCHIVE_BYTES:
        raise ValueError("invalid archive size")
    tape = read_tape(raw)
    history = History(segments)
    timeline = archive_times(history)
    depth = {t for stamps in history.times.values() for t in stamps}
    quotes = {
        max(q.event_ms, q.received_ms) for retained in history.quotes.values() for q in retained
    }
    simultaneous = depth & quotes
    seen: set[int] = set()
    previous = -1
    both_books = complete = 0
    for frame in tape.frames:
        now = integer(frame.at_ms)
        if now <= previous:
            raise ValueError("duplicate or unordered provider sample")
        previous = now
        seen.add(now)
        if frame.symbols.keys() == PAIRS.keys() and all(
            item.book is not None for item in frame.symbols.values()
        ):
            both_books += 1
            complete += int(complete_inputs(frame))
    return {
        "frames": len(seen),
        "both_books": both_books,
        "complete_inputs": complete,
        "depth_instants": len(depth),
        "quote_instants": len(quotes),
        "simultaneous_instants": len(simultaneous),
        "missing_depth_instants": len(depth - seen),
        "missing_quote_instants": len(quotes - seen),
        "missing_simultaneous_instants": len(simultaneous - seen),
        "missing_frames": len(timeline - seen),
    }
