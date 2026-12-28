"""Project point-in-time M2 decisions. Never select a different venue for the display."""

from decimal import Decimal, localcontext
from typing import Any

from app.market_data.aud_quote import MAX_AGE, AudQuote
from app.market_data.aud_reference import FX_SOURCE, AudReference
from app.market_data.aud_venues import (
    IR,
    MAX_RECEIPT_AGE_MS,
    MAX_TRADE_AGE_MS,
    VENUES,
    VenueTrade,
)
from app.market_data.models import decimal_text, integer
from app.market_data.reference_feed import DECISION_MAX_AGE_MS, RedundantReferenceFeed
from app.market_data.reference_models import (
    PRIMARY,
    SECONDARY_RECEIPT_MS,
    SECONDARY_STALE_MS,
    PriceObservation,
)

Row = dict[str, Any]
SYMBOLS = ("BTCUSDT", "ETHUSDT")
STALE_SECONDS = 15
INTERVAL = 2_000
DURATION = 1_800_000


def sample(reference: RedundantReferenceFeed, aud: AudReference, at: int) -> Row:
    """Take both snapshots on the worker loop, with one clock and no intervening await."""
    return dict(at_ms=at, reference=reference.snapshot(at),
                evaluated=dict(reference.evaluated_ms), conversion=aud.snapshot([], at))


def _gap(reason: str = "unavailable") -> Row:
    return dict(value=None, source=None, event_ms=None, received_ms=None,
                valid_until_ms=None, reason=reason, indicative_aud=None)


def _point(
    at: int, value: str, source: str, event: int, received: int, until: int, reason: str,
) -> Row:
    if integer(event) > at or integer(received) > at or at > until:
        return _gap("stale")
    return dict(value=decimal_text(value, positive=True), source=source, event_ms=event,
                received_ms=received, valid_until_ms=until, reason=reason, indicative_aud=None)


def _price(at: int, row: Row, evaluated: int | None) -> Row:
    venues = row["backup_venues"]
    if row["state"] == "disagreement" or any(
        v["qualification"] == "venue_disagreement" for v in venues
    ):
        return _gap("disagreement")
    if row["state"] == "recovering":
        return _gap("recovery")
    if row["selected"] is None:
        return _gap("stale" if "expired" in row["reason"] else "unavailable")
    if evaluated is None or not 0 <= at - integer(evaluated) <= DECISION_MAX_AGE_MS:
        return _gap("stale")
    obs = PriceObservation(**row["selected"])
    primary = obs.source == PRIMARY
    if (row["symbol"] != obs.symbol or obs.received_ms > evaluated
            or row["state"] != ("primary" if primary else "fallback")
            or (primary and not row["primary_fresh"])
            or (not primary and not any(v["source"] == obs.source and v["eligible"]
                                         and v["qualification"] == "qualified" for v in venues))):
        return _gap()
    expires = min(evaluated + DECISION_MAX_AGE_MS,
                  obs.trade_ms + (STALE_SECONDS * 1000 if primary else SECONDARY_STALE_MS),
                  obs.received_ms + (STALE_SECONDS * 1000 if primary else SECONDARY_RECEIPT_MS))
    # The feed decision applies to this historical sample only. The browser must
    # also withhold the latest sample if polling stalls, regardless of its trade age.
    return _point(at, obs.price, obs.source, obs.trade_ms, obs.received_ms, expires, "fresh")


def _rate(at: int, fx: Row) -> Row:
    basis, source = fx["basis"], fx["selected_source"]
    if fx["conflict_key"] is not None or basis == "disagreement":
        return _gap("disagreement")
    if not fx["enabled"] or not fx["fresh"]:
        return _gap("stale" if fx["state"] == "stale" else "unavailable")
    if basis == "last_trade":
        if source == FX_SOURCE and fx["trade_fresh"]:
            trade = fx["rate"]
        elif source in VENUES:
            trade = next((v["trade"] for v in fx["venues"]
                          if v["source"] == source and v["fresh"]), None)
            if trade is None or VenueTrade(**trade).source != source:
                return _gap()
        else:
            return _gap()
        stamp, receipt, value = trade["trade_ms"], trade["received_ms"], trade["aud_per_usdt"]
        until = min(stamp + MAX_TRADE_AGE_MS, receipt + MAX_RECEIPT_AGE_MS)
    elif (basis == "quote_midpoint" and source in (FX_SOURCE, IR)
          and source == fx["quote_source"] and fx["quote_usable"]):
        obj = fx if source == FX_SOURCE else fx["book"]
        if not (fx["quote_fresh"] if source == FX_SOURCE else obj["fresh"]):
            return _gap()
        quote = AudQuote(**obj["quote"])
        stamp, receipt = quote.event_ms, quote.received_ms
        value, until = format(quote.midpoint, "f"), min(stamp, receipt) + MAX_AGE
    else:
        return _gap()
    if stamp != fx["selected_event_ms"] or value != fx["selected_aud_per_usdt"]:
        return _gap()
    return _point(at, value, source, stamp, receipt, until, basis)


def project(raw: Row, start: int) -> Row:
    at, reference = integer(raw["at_ms"]), raw["reference"]
    rows = reference["symbols"]
    if (not start <= at < start + DURATION or reference["enabled"] is not True
            or reference["execution_data_available_from_fallback"] is not False
            or reference["max_deviation_bps"] != 100
            or tuple(r["symbol"] for r in rows) != SYMBOLS):
        raise ValueError("unexpected observation")
    fx = _rate(at, raw["conversion"])
    out = dict(slot=(at-start)//INTERVAL, at_ms=at, aud=fx)
    for name, row in zip(("btc", "eth"), rows, strict=True):
        price = _price(at, row, raw["evaluated"].get(row["symbol"]))
        tolerance = MAX_TRADE_AGE_MS if fx["reason"] == "last_trade" else MAX_AGE
        if (price["value"] and fx["value"]
                and abs(price["event_ms"] - fx["event_ms"]) <= tolerance):
            with localcontext() as ctx:
                ctx.prec = 100
                price["indicative_aud"] = format(Decimal(price["value"])*Decimal(fx["value"]), "f")
        out[name] = price
    return out
