"""Validate an explicitly pinned, synthetic v2 scenario before opening its risk journal."""

import hashlib
import json
from dataclasses import asdict, dataclass, fields
from decimal import Decimal
from typing import Any

from app.market_data import archive
from app.market_data.aud_quote import AudQuote
from app.market_data.aud_reference import FX_PAIR, FX_SOURCE, AudRate
from app.market_data.aud_venues import VenueTrade
from app.market_data.models import SOURCE, FeedError
from app.market_data.reference_models import PAIRS
from app.paper.history import History, LimitDecision
from app.paper.replay import Costs
from app.paper.venue import Rules
from app.risk.evidence import Observation
from app.risk.publication_log import VERSION, Timeline, Trade, require
from app.risk.publication_log import PublicationRecorder as PublicationRecorder
from app.risk.reconcile import RecordedObservation, archive_times, reconcile_frame, trade_index
from app.risk.recording import MAX_BYTES, MAX_EVENTS, Frame, Policy, digest

_DEFAULT_COSTS = Costs()


@dataclass(frozen=True, slots=True)
class PublishedEvidence:
    """Keep the expected pin separately. Recomputing it on reopen defeats drift detection."""

    raw: bytes
    pin: str


@dataclass(frozen=True, slots=True, kw_only=True)
class PublishedObservation(RecordedObservation):
    sample_seq: int
    trade_ref: int | None
    quote_ref: int | None


def scenario_pin(
    raw: bytes, segments: list[bytes], orders: tuple[LimitDecision, ...], *,
    rules: dict[str, Rules], fx_tick: Decimal, costs: Costs = _DEFAULT_COSTS,
    stop_ms: int | None = None,
) -> str:
    """Pin exact inputs at creation. This digest alone cannot establish their provenance."""
    require(type(raw) is bytes and 0 < len(raw) <= MAX_BYTES)
    return digest({
        "version": VERSION, "source": "synthetic", "recording": hashlib.sha256(raw).hexdigest(),
        "segments": [hashlib.sha256(s).hexdigest() for s in segments],
        "orders": [asdict(o) for o in orders], "costs": asdict(costs), "stop_ms": stop_ms,
        "rules": {s: asdict(rule) for s, rule in rules.items()}, "fx_tick": fx_tick,
    })


def _window(segments: list[bytes], fx_rows: int) -> tuple[int, int]:
    # History already checked per-symbol contiguity. Chunk boundaries may differ.
    starts: dict[str, int] = {}
    ends: dict[str, int] = {}
    # Equal windows must contain all the same FX rows. History and trade_index
    # checked identities and exact payloads across both symbols. Check omissions too.
    counts = dict.fromkeys(PAIRS, 0)
    for raw in segments:
        meta = archive.inspect(raw)
        counts[meta["symbol"]] += sum(
            n for stream, n in meta["counts"].items() if stream.split("/")[-1] in archive.FX
        )
        starts.setdefault(meta["symbol"], meta["start_ms"])
        ends[meta["symbol"]] = meta["end_ms"]
    require(set(starts) == set(PAIRS) and set(counts.values()) == {fx_rows})
    require(len(set(starts.values())) == len(set(ends.values())) == 1)
    return min(starts.values()), max(ends.values())


def _rebuild(log: Timeline, event: dict[str, Any]) -> Frame | None:
    kind, at = event["kind"], event["at_ms"]
    if kind == "trade":
        rate: Trade = (AudRate(**event["rate"]) if event["source"] == FX_SOURCE
                       else VenueTrade(**event["rate"]))
        log.trade(at, rate, event["transport"], event["snapshot"])
    elif kind == "arrival":
        log.arrival(event["source"], AudQuote(**event["quote"]))
    elif kind == "publish":
        log.publish(at, event["arrival"])
    else:
        require(kind == "sample")
        frame = Frame.model_validate(event["frame"])
        log.sample(frame, event["rest_observing"], event["stream_observing"],
                   event["active_venues"], event["quote_observing"], event["conflict_id"])
        return frame
    return None


def _reconcile(
    raw: bytes, segments: list[bytes], history: History, requests: set[int],
) -> tuple[Observation, ...]:
    data = json.loads(raw)
    require(data["version"] == VERSION and data["source"] == "synthetic")
    events = data["events"]
    require(isinstance(events, list) and 0 < len(events) <= MAX_EVENTS)
    log = Timeline(Policy.model_validate(data["policy"]))
    originals = trade_index(segments, backups=True)
    # This lookup is private to v2. The original archive is never modified.
    fx_keys = {key for key in originals if key[1] == FX_PAIR}
    visible = {k: v for k, v in originals.items() if k[1] != FX_PAIR}
    quotes: dict[tuple[str, int], AudQuote] = {}
    due: dict[int, list[tuple[str, AudQuote]]] = {}
    for venue, retained in history.quotes.items():
        for quote in retained:
            quotes[venue, quote.event_ms] = quote
            due.setdefault(max(quote.event_ms, quote.received_ms), []).append((venue, quote))
    start, end = _window(segments, len(fx_keys) + len(quotes))
    required = archive_times(history) | requests
    results: list[Observation] = []
    for event in events:
        frame = _rebuild(log, event)
        current = log.events[-1]
        require(start <= current["at_ms"] < end)
        if frame is None:
            if current["kind"] == "trade":
                row = current["rate"]
                key = (current["source"], FX_PAIR, row.get("trade_id", row.get("native_id")))
                original = originals[key]
                first = log.first[key]
                require(original == {"source": key[0], "pair": FX_PAIR, **asdict(first)})
            continue

        now = frame.at_ms
        required.discard(now)
        # Even a vetoed decision must witness every quote due at this instant.
        # A pending insert or a later event in the same millisecond leaves a gap.
        for source, quote in due.get(now, []):
            require(source in current["quote_observing"] and log.quotes[source][1] == quote)
        if frame.aud.quote_usable:
            venue, fx = history.fx(now)
            require(venue == frame.aud.quote_source and asdict(fx) == frame.aud.quote)
        for symbol, item in frame.symbols.items():
            selected = item.selected
            if selected and selected["source"] != SOURCE:
                key = (str(selected["source"]), symbol, selected["trade_id"])
                require(originals[key] == selected)

        # Resolve the exact publication chosen by the independent forward pass.
        # The last arrival can be on a disconnected transport or lose a REST tie.
        if current["trade_ref"] is not None:
            published = log.events[current["trade_ref"] - 1]
            row = published["rate"]
            key = (published["source"], FX_PAIR, row.get("trade_id", row.get("native_id")))
            visible[key] = {"source": key[0], "pair": FX_PAIR, **row}
        checked = reconcile_frame(frame, history, visible, log.policy)
        results.append(PublishedObservation(
            **{field.name: getattr(checked, field.name) for field in fields(checked)},
            sample_seq=current["seq"], trade_ref=current["trade_ref"],
            quote_ref=current["quote_ref"],
        ))
    require(not required and not log.pending and log.arrivals == quotes)
    require(set(log.first) == fx_keys)
    # Regeneration also checks exact event order, source references, field sets,
    # duplicate JSON keys, the version and the synthetic-only declaration.
    require(log.export() == raw)
    return tuple(results)


def reconcile_published(
    evidence: PublishedEvidence, segments: list[bytes], history: History,
    orders: tuple[LimitDecision, ...], *, rules: dict[str, Rules],
    fx_tick: Decimal, costs: Costs, stop_ms: int | None,
) -> tuple[Observation, ...]:
    try:
        expected = scenario_pin(evidence.raw, segments, orders, rules=rules, fx_tick=fx_tick,
                                costs=costs, stop_ms=stop_ms)
        require(type(evidence.pin) is str and evidence.pin == expected)
        return _reconcile(evidence.raw, segments, history, {o.decision_ms for o in orders})
    except (TypeError, ValueError, KeyError, AttributeError, RecursionError, FeedError):
        raise ValueError("invalid offline publication evidence") from None
