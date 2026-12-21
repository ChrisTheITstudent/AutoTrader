"""Bounded, offline market observation snapshots. No collector or execution imports."""

import hashlib
import json
import os
import tempfile
from collections import Counter
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import ColumnElement, Table, case, select
from sqlalchemy.engine import Engine

from app.db import Base
from app.market_data.aud_quote import AudQuote
from app.market_data.aud_venues import VenueTrade
from app.market_data.depth_models import TOP_LEVELS, levels
from app.market_data.micro_models import identifier, parse_trade
from app.market_data.models import SOURCE, Candle, FeedError, decimal_text, integer
from app.market_data.reference_models import BACKUP_SOURCES, PAIRS, PriceObservation

FORMAT = "autotrader.market.v1"
VENUE_FORMAT = "autotrader.market.v3"
QUOTE_FORMAT = "autotrader.market.v2"
MAX_EVENTS = 50_000
MAX_BYTES = 32 * 1024 * 1024
MAX_WINDOW = 3_600_000
# Replay availability is the latest applicable receipt, sampling or exchange timestamp.
FX = {"aud", "aud_quote", "aud_venue"}
STREAMS = {
    "aud_venue": ("aud_venue_trades", "native_id", ("received_ms", "trade_ms")),
    "aud_quote": ("market_aud_quotes", "event_ms", ("received_ms", "event_ms")),
    "candle": ("market_candles", "open_ms", ("ingested_ms", "close_ms")),
    "trade": ("market_aggregate_trades", "trade_id", ("received_ms", "trade_ms", "event_ms")),
    "quote": ("market_book_quotes", "update_id", ("received_ms",)),
    "depth": ("market_depth_samples", "update_id", ("sampled_ms", "received_ms", "event_ms")),
    "aud": ("market_aud_references", "trade_id", ("received_ms", "trade_ms")),
    "reference": ("market_venue_references", "trade_id", ("received_ms", "trade_ms")),
}
Row = dict[str, Any]


def require(value: bool) -> None:
    if not value:
        raise ValueError("Invalid or incomplete market archive")


def line(value: Row) -> bytes:
    return (
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n"
    ).encode("ascii")


def table_for(kind: str) -> Table:
    return Base.metadata.tables[STREAMS[kind][0]]


def header(symbol: str, start: int, end: int) -> Row:
    require(symbol in PAIRS and 0 < integer(end) - integer(start) <= MAX_WINDOW)
    return {"format": FORMAT, "symbol": symbol, "start_ms": start, "end_ms": end}


def validate(kind: str, row: Row, symbol: str) -> None:
    require(set(row) == set(table_for(kind).columns.keys()))
    if kind == "aud_venue":
        VenueTrade(**row)
        return
    if kind in FX:
        require(row["pair"] == "USDTAUD")
        require(row["source"] == "kraken_spot" or (
            kind == "aud_quote" and row["source"] == "independent_reserve"
        ))
        if kind == "aud_quote":
            AudQuote(**{k: v for k, v in row.items() if k not in ("source", "pair")})
        else:
            decimal_text(row["aud_per_usdt"], positive=True)
        return
    require(row["symbol"] == symbol)
    if kind == "reference":
        require(row["source"] in BACKUP_SOURCES)
        PriceObservation(**row)
        return
    require(row["source"] == SOURCE)
    if kind == "candle":
        require(row["interval"] == "1m" and row["ingest_method"] in ("rest", "websocket"))
        Candle(
            symbol,
            integer(row["open_ms"]),
            row["close_ms"],
            row["open"],
            row["high"],
            row["low"],
            row["close"],
            row["volume"],
            row["quote_volume"],
            row["trades"],
            True,
        )
    elif kind == "trade":
        require(row["origin"] in ("rest", "websocket"))
        require((row["event_ms"] is None) == (row["origin"] == "rest"))
        parse_trade(
            symbol,
            {
                "a": row["trade_id"],
                "T": row["trade_ms"],
                "E": row["event_ms"],
                "m": row["buyer_maker"],
                "f": row["first_id"],
                "l": row["last_id"],
                "p": row["price"],
                "q": row["quantity"],
            },
            row["received_ms"],
            websocket=row["origin"] == "websocket",
        )
    elif kind == "quote":
        for side in ("bid", "ask"):
            decimal_text(row[side], positive=True)
            decimal_text(row[side + "_quantity"])
        require(Decimal(row["bid"]) <= Decimal(row["ask"]))
    elif kind == "depth":
        require(integer(row["display_levels_per_side"]) == TOP_LEVELS)
        require(integer(row["snapshot_limit_per_side"]) == 1000)
        for side in ("bids", "asks"):
            parsed = levels(row[side], TOP_LEVELS, positive=True)
            prices = [Decimal(price) for price, _ in parsed]
            require(bool(prices) and prices == sorted(prices, reverse=side == "bids"))
            require(len(parsed) <= integer(row["known_" + side[:-1] + "_levels"]) <= 2000)
        require(Decimal(row["bids"][0][0]) < Decimal(row["asks"][0][0]))


def event_key(event: Row, meta: Row) -> tuple[int, str, str, int]:
    require(isinstance(event, dict) and set(event) == {"kind", "available_ms", "data"})
    kind, row = event["kind"], event["data"]
    require(kind in STREAMS and isinstance(row, dict))
    _, identity, clocks = STREAMS[kind]
    validate(kind, row, meta["symbol"])
    if kind == "depth":
        integer(row["event_ms"])
    stamp = max(integer(row[k]) for k in clocks if not (k == "event_ms" and row[k] is None))
    require(meta["start_ms"] <= stamp < meta["end_ms"])
    require(integer(event["available_ms"]) == stamp)
    key = VenueTrade(**row).identity if kind == "aud_venue" else identifier(row[identity])
    return stamp, kind, row["source"], key


def capture(engine: Engine, symbol: str, start: int, end: int) -> bytes:
    meta = header(symbol, start, end)
    records: list[tuple[tuple[int, str, str, int], bytes]] = []
    size = len(line(meta))
    with engine.connect() as conn:
        if conn.dialect.name == "sqlite":
            conn.exec_driver_sql("BEGIN")
        elif conn.dialect.name == "postgresql":
            conn.execution_options(isolation_level="REPEATABLE READ")
        else:
            raise ValueError("Unsupported archive database")
        for kind, (_, _, clocks) in STREAMS.items():
            table = table_for(kind)
            stamp: ColumnElement[Any] = table.c[clocks[0]]
            for name in clocks[1:]:
                column = table.c[name]
                stamp = case((column > stamp, column), else_=stamp)
            match = table.c.pair == "USDTAUD" if kind in FX else table.c.symbol == symbol
            query = (
                select(table, stamp.label("available"))
                .where(
                    match,
                    stamp >= start,
                    stamp < end,
                )
                .limit(MAX_EVENTS - len(records) + 1)
            )
            for mapping in conn.execute(query.execution_options(yield_per=256)).mappings():
                row = dict(mapping)
                event = {"kind": kind, "available_ms": row.pop("available"), "data": row}
                key = event_key(event, meta)
                encoded = line(event)
                size += len(encoded)
                if len(records) >= MAX_EVENTS or size > MAX_BYTES:
                    raise ValueError("Archive limit exceeded. Split the time window.")
                records.append((key, encoded))
    if not records or all(key[1] in FX for key, _ in records):
        raise ValueError("No symbol observations in this window")
    if any(key[1] == "aud_venue" for key, _ in records):
        meta["format"] = VENUE_FORMAT
    elif any(key[1] == "aud_quote" for key, _ in records):
        meta["format"] = QUOTE_FORMAT
    body = line(meta) + b"".join(encoded for _, encoded in sorted(records))
    trailer = line({"count": len(records), "sha256": hashlib.sha256(body).hexdigest()})
    if len(body) + len(trailer) > MAX_BYTES:
        raise ValueError("Archive byte limit exceeded")
    return body + trailer


def window_quality(start: int, end: int, trades: list[int], candles: list[int]) -> Row:
    """Evaluate one complete window, including boundaries between segments."""
    require(0 < integer(end) - integer(start) <= MAX_WINDOW)
    require(len(trades) == len(set(trades)) and len(candles) == len(set(candles)))
    trades.sort()
    candles.sort()
    expected = set(range(
        (start + 59999) // 60000 * 60000, end // 60000 * 60000, 60000
    ))
    missing = sorted(expected.difference(candles))
    return {
        "expected_full_minutes": len(expected),
        "missing_open_ms": missing,
        "full_minutes_complete": not missing if expected else None,
        "missing_internal_trade_ids": sum(
            b - a - 1 for a, b in zip(trades, trades[1:], strict=False)
        ),
        "missing_internal_minutes": sum(
            (b - a) // 60_000 - 1 for a, b in zip(candles, candles[1:], strict=False)
        ),
        "complete_tick_history": False,
    }


def inspect(raw: bytes) -> Row:
    """Validate the complete immutable byte sequence before exposing the first event."""
    require(type(raw) is bytes and 0 < len(raw) <= MAX_BYTES and raw.endswith(b"\n"))
    require(3 <= raw.count(b"\n") <= MAX_EVENTS + 2)
    try:
        lines = raw.splitlines(keepends=True)
        meta = json.loads(lines[0])
        expected_header = header(meta["symbol"], meta["start_ms"], meta["end_ms"])
        require(meta["format"] in (FORMAT, QUOTE_FORMAT, VENUE_FORMAT))
        expected_header["format"] = meta["format"]
        require(lines[0] == line(expected_header))
        digest = hashlib.sha256(raw[: -len(lines[-1])]).hexdigest()
        require(lines[-1] == line({"count": len(lines) - 2, "sha256": digest}))
        previous = None
        seen: set[tuple[str, str, int]] = set()
        counts: Counter[str] = Counter()
        trades: list[int] = []
        candles: list[int] = []
        spans: dict[str, dict[str, int]] = {}
        for encoded in lines[1:-1]:
            event = json.loads(encoded)
            require(encoded == line(event))
            key = event_key(event, meta)
            require(previous is None or previous < key)
            previous = key
            _, kind, source, identity = key
            require((kind, source, identity) not in seen)
            seen.add((kind, source, identity))
            stream = f"{source}/{kind}"
            counts[stream] += 1
            ts = key[0]
            span = spans.setdefault(stream, {
                "first_ms": ts, "last_ms": ts, "max_internal_gap_ms": 0,
                "leading_ms": ts - meta["start_ms"],
            })
            span["max_internal_gap_ms"] = max(span["max_internal_gap_ms"], ts - span["last_ms"])
            span["last_ms"] = ts
            span["trailing_ms"] = meta["end_ms"] - ts
            if kind == "trade":
                trades.append(identity)
            if kind == "candle":
                candles.append(identity)
        require(any(kind not in FX for kind, _, _ in seen))
        kinds = {kind for kind, _, _ in seen}
        version = VENUE_FORMAT if "aud_venue" in kinds else (
            QUOTE_FORMAT if "aud_quote" in kinds else FORMAT
        )
        require(meta["format"] == version)
        return {
            **meta,
            "sha256": digest,
            "events": len(seen),
            "counts": dict(counts),
            "availability_spans": spans,
            **window_quality(meta["start_ms"], meta["end_ms"], trades, candles),
        }
    except (KeyError, TypeError, AttributeError, IndexError, FeedError, RecursionError) as exc:
        raise ValueError("Malformed market archive") from exc


def replay(raw: bytes, *, through_ms: int | None = None) -> Iterator[Row]:
    inspect(raw)
    if through_ms is not None:
        integer(through_ms)
    for encoded in raw.splitlines()[1:-1]:
        event: Row = json.loads(encoded)
        if through_ms is not None and event["available_ms"] > through_ms:
            break
        yield event


def save(path: Path, raw: bytes) -> Row:
    """Publish a verified segment atomically without replacing an existing archive."""
    info = inspect(raw)
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    temporary = Path(stream.name)
    try:
        with stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    return info
