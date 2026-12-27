"""Produce a reproducible research projection. No orders or provider decisions."""

import json
from dataclasses import asdict
from decimal import Decimal
from hashlib import sha256
from typing import Any

from .evidence import WINDOWS, Frame, gap, in_session, index
from .models import CATALOGUE, Book, Instrument
from .pricing import price


def _row(item: Instrument, at: int, books: dict[str, Book]) -> dict[str, Any]:
    details = {k: format(v, "f") if isinstance(v, Decimal) else v for k, v in asdict(item).items()}
    pricing = None
    if not in_session(item, at):
        status, reasons = "closed", ["Outside synthetic session"]
    else:
        book = books.get(item.id)
        fx = books.get(item.quote + "/AUD")
        issue = gap(item, at, book, fx)
        if issue or book is None:
            status, reasons = "gap", [issue or "Price missing"]
        else:
            pricing, reasons = price(item, book, fx)
            status = "gap" if pricing is None else "limited" if reasons else "observed"
    return dict(**details, status=status, reasons=reasons, pricing=pricing)


def compare(tape: tuple[Frame, ...]) -> dict[str, Any]:
    """Project an entire synthetic schedule. Abort on structural corruption."""
    if type(tape) is not tuple or len(tape) != len(WINDOWS):
        raise ValueError("incomplete comparison")
    prior: dict[str, Book] = {}
    frames = []
    for frame, (name, at) in zip(tape, WINDOWS, strict=True):
        if (
            type(frame) is not Frame
            or type(frame.at) is not int
            or frame.at != at
            or type(frame.name) is not str
            or frame.name != name
        ):
            raise ValueError("wrong schedule")
        current = index(frame, prior)
        rows = [_row(item, at, current) for item in CATALOGUE]
        prior.update(current)
        # Include even suppressed observations in the reproducibility record.
        raw = json.dumps(asdict(frame), sort_keys=True, separators=(",", ":"), default=str)
        frames.append(dict(name=name, at=at, evidence=sha256(raw.encode()).hexdigest(), rows=rows))
    return dict(version=1, source="synthetic", initial="50.00", orders=0, credit=0, frames=frames)


def bundle(tape: tuple[Frame, ...]) -> str:
    return json.dumps(compare(tape), separators=(",", ":"), sort_keys=True) + "\n"
