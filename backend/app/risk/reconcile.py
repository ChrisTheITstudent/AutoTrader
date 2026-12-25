"""Cross-check an original provider recording against immutable market archives."""

from bisect import bisect_right
from dataclasses import dataclass
from decimal import Context, Decimal, localcontext
from typing import Any

from app.market_data import archive
from app.market_data.aud_quote import AudQuote
from app.market_data.aud_reference import FX_SOURCE, AudRate
from app.market_data.aud_venues import MAX_RECEIPT_AGE_MS, MAX_TRADE_AGE_MS, VenueTrade
from app.market_data.micro_models import identifier
from app.market_data.models import SOURCE, FeedError, decimal_text, integer
from app.market_data.reference_feed import DECISION_MAX_AGE_MS
from app.market_data.reference_models import BACKUP_SOURCES, PAIRS, PriceObservation, fresh
from app.paper.history import History
from app.paper.venue import Rules
from app.risk.evidence import Observation, Reference
from app.risk.recording import Frame, Policy, Selection, digest, read_tape

Row = dict[str, Any]
Key = tuple[str, str, int | str]
MAX_ARCHIVE_BYTES = 128 * 1024 * 1024


@dataclass(frozen=True, slots=True, kw_only=True)
class RecordedObservation(Observation):
    frame_sha256: str
    reference_states: dict[str, str]
    reference_reasons: dict[str, str]
    reference_trade_ids: dict[str, int]
    backup_qualification: dict[str, dict[str, str]]
    conversion_conflict: str | None
    evaluated_ms: dict[str, int | None]
    trade_source: str | None
    trade_id: str | int | None
    conversion_basis: str
    aligned_symbols: tuple[str, ...]

    def aligned_for(self, rules: dict[str, Rules]) -> bool:
        # Only the valuation retry can narrow the scope to held instruments.
        return self.conversion_basis == "last_trade" and set(rules) <= set(self.aligned_symbols)


class EvidenceMismatch(ValueError):
    """Keep raw evidence out of errors while distinguishing comparison failures."""

    def __init__(self, reason: str):
        super().__init__("inconsistent provider evidence")
        self.reason = reason


def _require(ok: bool, reason: str = "invalid_decision") -> None:
    if not ok:
        raise EvidenceMismatch(reason)


def archive_times(history: History) -> set[int]:
    """Use exactly the replay clock for depth and retained conversion quotes."""
    timeline: set[int] = set()
    for stamps in history.times.values():
        if len(stamps) != len(set(stamps)):
            raise ValueError("ambiguous depth ordering")
        timeline.update(stamps)
    for quotes in history.quotes.values():
        available = {max(q.event_ms, q.received_ms) for q in quotes}
        if len(available) != len(quotes):
            raise ValueError("ambiguous conversion ordering")
        timeline.update(available)
    return timeline


def trade_index(segments: list[bytes], *, backups: bool = False) -> dict[Key, Row]:
    trades: dict[Key, Row] = {}
    for raw in segments:
        for event in archive.replay(raw):
            kind, row = event["kind"], event["data"]
            if kind == "trade" or (backups and kind == "reference"):
                key = (row["source"], row["symbol"], row["trade_id"])
            elif kind in ("aud", "aud_venue"):
                key = (row["source"], row["pair"], row.get("trade_id", row.get("native_id")))
            else:
                continue
            # Both symbol archives may carry the same AUD event.
            _require(trades.setdefault(key, row) == row)
    return trades


def _reference(
    symbol: str, item: Selection, now: int, history: History, trades: dict[Key, Row], policy: Policy
) -> Reference | None:
    status = item.backup_qualification
    _require(set(status) == set(BACKUP_SOURCES))
    _require(item.eligible == [s for s in BACKUP_SOURCES if status[s] == "qualified"])
    dispute = item.state == "disagreement" or "venue_disagreement" in status.values()
    source = None
    if item.selected is not None:
        selected = PriceObservation(**dict[str, Any](item.selected))
        source = selected.source
        at = item.evaluated_ms
        _require(
            at is not None and 0 <= now - integer(at) <= DECISION_MAX_AGE_MS
            and selected.symbol == symbol and selected.received_ms <= at
            and selected.trade_ms <= at and fresh(selected, now, policy.stale_ms)
            and not dispute
        )
        if source == SOURCE:
            _require(item.state == "primary" and item.primary_fresh)
            _require(item.reason in ("primary_only", "venues_agree"), "reference_reason_mismatch")
            trade = trades.get((source, symbol, selected.trade_id))
            _require(
                trade is not None and trade["origin"] == "websocket"
                and trade["event_ms"] <= integer(at)
                and all(trade[k] == item.selected[k] for k in ("price", "trade_ms")),
                "primary_trade_mismatch",
            )
            _require(trade is not None and trade["received_ms"] == selected.received_ms,
                     "primary_receipt_mismatch")
        else:
            _require(item.state == "fallback" and source in item.eligible)
            _require(
                item.reason in ("primary_unavailable_recent_agreement",
                                "primary_recovery_hysteresis"),
                "reference_reason_mismatch",
            )
    else:
        _require(item.state not in ("primary", "fallback"))
    if item.book is None:
        return None
    book = history.known(symbol, now)
    _require(
        book["update_id"] == identifier(item.book.update_id)
        and book["source"] == SOURCE and book["symbol"] == symbol
        and 0 <= now - book["event_ms"] <= policy.stale_ms
        and digest({k: v for k, v in book.items() if k not in ("sampled_ms", "source")})
        == item.book.sha256, "depth_mismatch",
    )
    return Reference(item.book.update_id, source, item.primary_fresh, dispute, tuple(item.eligible))


def _trade(frame: Frame, trades: dict[Key, Row], policy: Policy) -> str | int | None:
    aud, now = frame.aud, frame.at_ms
    if aud.basis != "last_trade":
        _require(aud.basis in ("quote_midpoint", "unavailable", "disagreement"))
        _require(aud.trade is None and aud.trade_source is None and not aud.trade_aligned)
        _require(aud.quote_usable == (aud.basis == "quote_midpoint"), "aud_basis_mismatch")
        return None
    if aud.trade is None or aud.trade_source is None:
        raise ValueError("missing selected AUD trade")
    data: Row = dict(aud.trade)
    key: str | int
    if aud.trade_source == FX_SOURCE:
        key = identifier(AudRate(**data).trade_id)
    else:
        venue = VenueTrade(**data)
        _require(venue.source == aud.trade_source)
        key = venue.native_id
    row = trades.get((aud.trade_source, "USDTAUD", key))
    _require(
        row is not None and all(row[k] == v for k, v in data.items() if k != "received_ms"),
        "aud_trade_mismatch",
    )
    _require(row is not None and row["received_ms"] == data["received_ms"],
             "aud_receipt_mismatch")
    stamp = integer(data["trade_ms"])
    _require(0 <= now - stamp <= MAX_TRADE_AGE_MS)
    _require(0 <= now - integer(data["received_ms"]) <= MAX_RECEIPT_AGE_MS)
    rate = Decimal(decimal_text(data["aud_per_usdt"], positive=True))
    aligned = True
    for item in frame.symbols.values():
        p = item.price
        eligible = (
            p.fresh and p.price is not None and p.event_ms is not None and p.received_ms is not None
            and 0 <= now - integer(p.event_ms) <= policy.stale_ms
            and 0 <= now - integer(p.received_ms) <= policy.stale_ms
            and abs(p.event_ms - stamp) <= MAX_TRADE_AGE_MS
        )
        if eligible and p.price is not None:
            with localcontext(Context(prec=100)):
                amount = Decimal(decimal_text(p.price, positive=True)) * rate
                _require(p.indicative_aud == format(amount, "f"))
        else:
            _require(p.indicative_aud is None)
            aligned = False
    _require(aud.trade_aligned == aligned)
    return key


def _quote(frame: Frame, history: History) -> int | None:
    aud = frame.aud
    if not aud.quote_usable:
        _require(aud.quote_source is None and aud.quote is None)
        return None
    _require(aud.basis != "disagreement" and aud.conflict is None)
    if aud.quote is None or aud.quote_source is None:
        raise ValueError("missing selected conversion quote")
    quote = AudQuote(**dict[str, Any](aud.quote))
    _require(quote.event_ms <= frame.at_ms and quote.fresh(frame.at_ms))
    # Match the actual venue, including both quantities. The risk engine
    # separately requires History.fx to select this venue at the same instant.
    quotes = history.quotes[aud.quote_source]
    i = bisect_right(quotes, frame.at_ms, key=lambda q: max(q.event_ms, q.received_ms))
    _require(i > 0 and quote == quotes[i - 1], "quote_mismatch")
    if aud.trade is not None:
        # These two selected inputs alone can disprove a claimed last trade.
        # AudReference.snapshot uses the trade as denominator for Kraken alone.
        # A backup trade or independent book also requires its range check.
        with localcontext(Context(prec=60)):
            rate = Decimal(decimal_text(aud.trade["aud_per_usdt"], positive=True))
            mid = quote.midpoint
            kraken_only = aud.trade_source == aud.quote_source == FX_SOURCE
            bound = rate if kraken_only else min(rate, mid)
            _require(abs(rate - mid) * 100 <= bound, "aud_selection_conflict")
    return quote.event_ms


def reconcile_frame(
    frame: Frame, history: History, trades: dict[Key, Row], policy: Policy,
) -> RecordedObservation:
    """Validate one instant. Only reconcile() can validate a complete sequence."""
    try:
        now, symbols, aud = integer(frame.at_ms), frame.symbols, frame.aud
        _require(set(symbols) == set(PAIRS))
        refs = {}
        for name, item in symbols.items():
            ref = _reference(name, item, now, history, trades, policy)
            if ref is not None:
                refs[name] = ref
        trade_id = _trade(frame, trades, policy)
        quote_time = _quote(frame, history)
        return RecordedObservation(
            now, refs, aud.quote_source, quote_time, aud.quote_usable, aud.trade_aligned,
            aud.basis == "disagreement" or aud.conflict is not None, frame.orders_known,
            # A point sample proves nothing about continuity to the next midnight.
            qualified_until_ms=now, frame_sha256=digest(frame.model_dump()),
            reference_states={s: r.state for s, r in symbols.items()},
            reference_reasons={s: r.reason for s, r in symbols.items()},
            reference_trade_ids={
                s: identifier(r.selected["trade_id"]) for s, r in symbols.items()
                if r.selected is not None
            },
            backup_qualification={s: r.backup_qualification for s, r in symbols.items()},
            conversion_conflict=aud.conflict,
            evaluated_ms={s: r.evaluated_ms for s, r in symbols.items()},
            trade_source=aud.trade_source, trade_id=trade_id, conversion_basis=aud.basis,
            aligned_symbols=tuple(
                s for s, item in symbols.items()
                if aud.basis == "last_trade" and item.price.indicative_aud is not None
            ),
        )
    except (TypeError, KeyError, FeedError) as exc:
        raise ValueError("invalid archived provider inputs") from exc


def reconcile(raw: bytes, segments: list[bytes], history: History) -> tuple[Observation, ...]:
    """Validate the entire recording before touching a ledger. Never fill a gap."""
    tape = read_tape(raw)
    _require(set(history.books) == set(PAIRS))
    trades = trade_index(segments)
    result: list[Observation] = []
    for frame in tape.frames:
        _require(not result or frame.at_ms > result[-1].at_ms)
        result.append(reconcile_frame(frame, history, trades, tape.policy))
    return tuple(result)
