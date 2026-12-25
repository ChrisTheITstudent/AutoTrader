"""Offline experiment with independently logged synthetic Kraken publications.

This log is never an input to risk replay. It cannot repair old recordings.
"""

import hashlib
import re
from dataclasses import asdict
from typing import Any, NamedTuple

from app.market_data.aud_reference import FX_PAIR, FX_SOURCE
from app.market_data.aud_stream import AudRate, same_trade
from app.market_data.aud_venues import MAX_RECEIPT_AGE_MS, MAX_TRADE_AGE_MS
from app.market_data.micro_models import identifier
from app.market_data.models import FeedError, decimal_text, integer
from app.paper.history import encode
from app.risk.reconcile import trade_index
from app.risk.recording import MAX_BYTES, MAX_EVENTS, read_tape
from scripts.review_evidence import parse, require
from scripts.review_risk_recording import _window
from scripts.risk_evidence import load_pair

FORMAT = "synthetic-kraken-publications-v1"
Row = dict[str, Any]


class _Published(NamedTuple):
    rate: AudRate
    at_ms: int


def _validate(rate: AudRate) -> None:
    identifier(rate.trade_id)
    require(integer(rate.trade_ms) <= integer(rate.received_ms) + 5000)
    decimal_text(rate.aud_per_usdt, positive=True)


class ReceiptTrace:
    """Log actual publish and sample order, including ties within a millisecond."""

    def __init__(self) -> None:
        self._events: list[Row] = []
        self._samples: list[tuple[int, _Published | None]] = []
        self._last: dict[str, _Published] = {}
        self._high: AudRate | None = None
        self._failed = False

    def _append(self, at_ms: int, **event: Any) -> None:
        stamp = integer(at_ms)
        require(len(self._events) < MAX_EVENTS)
        require(not self._events or stamp >= self._events[-1]["at_ms"])
        self._events.append({"at_ms": stamp, **event})

    def publish(
        self, at_ms: int, rate: AudRate, transport: str, snapshot: bool = False,
    ) -> None:
        """Call synchronously in the accepted publication path, never on SQL insert."""
        require(not self._failed)
        self._failed = True
        require(transport in ("rest", "stream") and type(snapshot) is bool)
        require(not snapshot or transport == "stream")
        _validate(rate)
        require(rate.received_ms <= integer(at_ms))
        if transport in self._last:
            previous = self._last[transport].rate
            require(rate.trade_id >= previous.trade_id and rate.trade_ms >= previous.trade_ms)
            if rate.trade_id == previous.trade_id:
                # Repeated stream IDs do not reach the publication path.
                require(transport == "rest" and same_trade(rate, previous))
        high = self._high
        if high is not None and high.trade_id == rate.trade_id:
            require(same_trade(rate, high))
        if high is None or rate.trade_id > high.trade_id:
            require(high is None or rate.trade_ms >= high.trade_ms)
            self._high = rate
        self._append(at_ms, kind="publish", rate=asdict(rate), transport=transport,
                     snapshot=snapshot)
        self._last[transport] = _Published(rate, at_ms)
        self._failed = False

    def sample(self, at_ms: int, *, rest_observing: bool, stream_observing: bool) -> None:
        """Capture only the transport states alongside the simultaneous decision."""
        require(not self._failed)
        self._failed = True
        require(type(rest_observing) is bool and type(stream_observing) is bool)
        require(not self._samples or integer(at_ms) > self._samples[-1][0])
        self._append(at_ms, kind="sample", rest_observing=rest_observing,
                     stream_observing=stream_observing)
        # As in AudReference.snapshot, an older ID cannot displace the high
        # trade. Equal receipts prefer REST. A later event cannot amend this sample.
        active = (("rest", rest_observing), ("stream", stream_observing))
        options = [
            self._last[k] for k, observing in active
            if observing and k in self._last and self._high is not None
            and same_trade(self._last[k].rate, self._high)
        ]
        latest = max(options, key=lambda item: item.rate.received_ms, default=None)
        self._samples.append((at_ms, latest))
        self._failed = False

    def export(self, manifest_sha256: str) -> bytes:
        """Bind the separately recorded events to the unchanged synthetic pair."""
        require(not self._failed and bool(self._samples))
        require(re.fullmatch("[a-f0-9]{64}", manifest_sha256) is not None)
        raw = encode({"format": FORMAT, "manifest": manifest_sha256, "events": self._events})
        require(len(raw) <= MAX_BYTES)
        return raw.encode("ascii")


def _reopen(raw: bytes, pin: str, manifest: str) -> ReceiptTrace:
    require(type(raw) is bytes and 0 < len(raw) <= MAX_BYTES)
    require(hashlib.sha256(raw).hexdigest() == pin)
    payload = parse(raw)
    events = payload["events"]
    require(isinstance(events, list) and 0 < len(events) <= MAX_EVENTS)
    trace = ReceiptTrace()
    for event in events:
        if event["kind"] == "publish":
            trace.publish(event["at_ms"], AudRate(**event["rate"]), event["transport"],
                          event["snapshot"])
        else:
            require(event["kind"] == "sample")
            trace.sample(event["at_ms"], rest_observing=event["rest_observing"],
                         stream_observing=event["stream_observing"])
    # Also checks format, manifest, extra fields, order and exact original encoding.
    require(trace.export(manifest) == raw)
    return trace


def review_saved(
    run: str, manifest_sha256: str, trace_bytes: bytes, trace_sha256: str,
) -> Row:
    """Explain selected synthetic receipts. The ordinary comparison remains authoritative."""
    try:
        trace = _reopen(trace_bytes, trace_sha256, manifest_sha256)
        raw, segments, report = load_pair(run, manifest_sha256)
        require(report["declared_source"] == "synthetic")
        start, end = _window(segments)
        require(start <= trace._events[0]["at_ms"] <= trace._events[-1]["at_ms"] < end)
        trades = trade_index(segments)
        frames = read_tape(raw).frames
        selected = exact = later = expired = spelling = 0
        for frame, (now, visible) in zip(frames, trace._samples, strict=True):
            require(frame.at_ms == now)
            aud = frame.aud
            if aud.trade_source != FX_SOURCE:
                continue
            if aud.basis != "last_trade" or aud.trade is None:
                raise ValueError
            recorded = AudRate(**dict[str, Any](aud.trade))
            _validate(recorded)
            selected += 1
            # Numeric equality is insufficient for the actual publication.
            if visible is None or recorded != visible.rate or not (
                0 <= now - recorded.received_ms <= MAX_RECEIPT_AGE_MS
                and 0 <= now - recorded.trade_ms <= MAX_TRADE_AGE_MS
            ):
                continue
            row = trades.get((FX_SOURCE, FX_PAIR, recorded.trade_id))
            if row is None:
                continue
            original = AudRate(**{k: v for k, v in row.items() if k not in ("source", "pair")})
            # Publication follows storage. A delayed callback may carry an
            # earlier receipt but cannot publish before the first durable input.
            if not same_trade(recorded, original) or original.received_ms > visible.at_ms:
                continue
            exact += 1
            if recorded.received_ms > original.received_ms:
                later += 1
                expired += int(now - original.received_ms > MAX_RECEIPT_AGE_MS)
                spelling += int(recorded.aud_per_usdt != original.aud_per_usdt)
        return {
            "scope": "synthetic_receipts_only",
            "archive_comparison": report["comparison"]["status"],
            "published": len(trace._events) - len(frames), "frames": len(frames),
            "selected": selected, "exact_publications": exact, "unproven": selected - exact,
            "later_receipts": later, "archived_receipt_expired": expired,
            "rate_text_and_receipt": spelling,
        }
    except (TypeError, ValueError, KeyError, AttributeError, FeedError, RecursionError):
        raise ValueError("invalid synthetic receipt evidence") from None
