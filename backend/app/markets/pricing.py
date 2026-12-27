"""Compare one complete synthetic lot against an untouched AUD 50 starting balance."""

from decimal import ROUND_CEILING, ROUND_FLOOR, Context, Decimal, localcontext

from .models import FX_TICK, Book, Instrument

_START = Decimal("50.00")
_UNIT = Decimal("0.00000001")
_FEE = Decimal("0.001")
_SHOCK = Decimal("0.99")


def _up(amount: Decimal) -> Decimal:
    return amount.quantize(_UNIT, rounding=ROUND_CEILING)


def _down(amount: Decimal) -> Decimal:
    return amount.quantize(_UNIT, rounding=ROUND_FLOOR)


def _stress(bid: Decimal, tick: Decimal) -> Decimal:
    return (bid * _SHOCK // tick) * tick


def _leg(
    gross: Decimal, rate: Decimal, *, buy: bool, convert: bool
) -> tuple[Decimal, Decimal, Decimal]:
    """AUD amount, unrounded total AUD fees and required quote currency depth."""
    sign = 1 if buy else -1
    venue_fee = _up(gross * _FEE)
    quantity = gross + sign * venue_fee
    value = quantity * rate
    fx_fee = _up(value * _FEE) if convert else Decimal(0)
    amount = _up(value + fx_fee) if buy else _down(value - fx_fee)
    return amount, venue_fee * rate + fx_fee, quantity


def price(
    instrument: Instrument, book: Book, fx: Book | None
) -> tuple[dict[str, str | int | None] | None, list[str]]:
    """Use validated, contemporaneous books. Output has no effect on any account."""
    if (fx is None) != (instrument.quote == "AUD"):
        return None, ["Incorrect conversion route"]
    with localcontext(Context(prec=160)):
        lot = instrument.lot
        if lot <= 0 or instrument.step <= 0 or lot % instrument.step:
            return None, ["Invalid lot size"]
        if min(book.bid_qty, book.ask_qty) < lot:
            return None, ["Insufficient market depth"]
        bid = _stress(book.bid, instrument.tick)
        if lot * book.ask < instrument.minimum:
            return None, ["Entry below venue minimum"]
        if lot * book.bid < instrument.minimum:
            return None, ["Exit below venue minimum"]
        if lot * bid < instrument.minimum:
            return None, ["Stressed exit below venue minimum"]

        convert = fx is not None
        fx_ask = fx.ask if fx else Decimal(1)
        fx_bid = fx.bid if fx else Decimal(1)
        adverse = _stress(fx_bid, FX_TICK) if fx else Decimal(1)
        entry, buy_fee, buy_qty = _leg(lot * book.ask, fx_ask, buy=True, convert=convert)
        exit_net, sell_fee, sell_qty = _leg(lot * book.bid, fx_bid, buy=False, convert=convert)
        stressed, _, stress_qty = _leg(lot * bid, adverse, buy=False, convert=convert)
        if min(entry, exit_net, stressed) <= 0:
            return None, ["Nonpositive value after costs"]
        if fx and (buy_qty > fx.ask_qty or max(sell_qty, stress_qty) > fx.bid_qty):
            return None, ["Insufficient conversion depth"]

        # Each estimate starts flat. Never pool estimates or post a position.
        cash = _START - entry
        cap = _down(max(Decimal(0), min(Decimal(25), cash, min(_START, cash + exit_net) / 2)))
        loss = entry - stressed
        reasons = []
        if cash < 0:
            reasons.append("Exceeds AUD 50 cash")
        if entry > cap:
            reasons.append("Exceeds exposure cap")
        if loss > _START / 200:
            reasons.append("Stressed loss exceeds AUD 0.25")
        if cash + stressed <= _START * Decimal("0.98"):
            reasons.append("Reaches 2% daily loss limit")
        if cash + stressed <= _START * Decimal("0.90"):
            reasons.append("Reaches 10% drawdown stop")
        return {
            "bid": format(book.bid, "f"),
            "ask": format(book.ask, "f"),
            "fxBid": format(fx_bid, "f"),
            "fxAsk": format(fx_ask, "f"),
            "entry": format(entry, "f"),
            "exit": format(exit_net, "f"),
            "cost": format(entry - exit_net, "f"),
            "fees": format(_up(buy_fee + sell_fee), "f"),
            "stress": format(loss, "f"),
            "cap": format(cap, "f"),
            "observedAt": book.event_ms,
            "fxAt": fx.event_ms if fx else None,
        }, reasons
