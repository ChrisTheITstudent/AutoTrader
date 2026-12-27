"""Post-selection accounting of hypothetical quotes. No orders or account changes."""

import re
from decimal import Context, Decimal, localcontext
from typing import Any

from app.learning.data import SLOTS, Block, Features, Outcome


def _check_quotes(rows: tuple[Outcome, ...]) -> None:
    if type(rows) is not tuple or len(rows) != 2 * SLOTS:
        raise ValueError("incomplete quote pairs")
    for row in rows:
        if type(row) is not Outcome:
            raise ValueError("invalid quote")
        for value in (row.ask, row.bid, row.debit_aud, row.proceeds_aud):
            if (type(value) is not str or not re.fullmatch(r"[0-9]{1,24}(\.[0-9]{1,8})?", value)
                    or Decimal(value) <= 0):
                raise ValueError("invalid price or settlement")
        # Decimal subtraction can produce scientific notation for tiny amounts.
        if (type(row.net_aud) is not str
                or not re.fullmatch(r"-?[0-9]{1,24}(\.[0-9]{1,8})?(E-[78])?", row.net_aud)):
            raise ValueError("invalid net result")


def describe(block: Block, case: str, forecasts: tuple[str, ...]) -> dict[str, Any]:
    """Select at most one quote per instant using only the two fixed forecasts."""
    if type(block) is not Block or type(case) is not str or case not in ("baseline", "stress"):
        raise ValueError("expected one block and a known cost case")
    if (type(block.index) is not int or block.index < 0 or type(block.features) is not tuple
            or any(type(row) is not Features for row in block.features)):
        raise ValueError("invalid observations")
    if type(forecasts) is not tuple or len(forecasts) != 2 * SLOTS or any(
        type(p) is not str or not re.fullmatch(r"0\.[0-9]{12}|1\.0{12}", p) for p in forecasts
    ):
        raise ValueError("expected complete fixed-point probabilities")
    with localcontext(Context(prec=80)):
        _check_quotes(block.baseline)
        _check_quotes(block.stress)
        block.check()
        rows = block.baseline if case == "baseline" else block.stress
        instants = []
        amounts: list[Decimal] = []
        for i in range(0, len(rows), 2):
            first, second = map(Decimal, forecasts[i:i + 2])
            symbol = None
            net = Decimal(0)
            if max(first, second) <= Decimal("0.5"):
                reason = "below_or_at_cutoff"
            elif first == second:
                reason = "tie"
            else:
                reason = "unique_highest"
                chosen = rows[i if first > second else i + 1]
                symbol = chosen.symbol
                net = Decimal(chosen.net_aud)
                amounts.append(net)
            instants.append(dict(
                at_ms=rows[i].at_ms, symbol=symbol, reason=reason, net_aud=format(net, ".8f"),
            ))
        gains = sum((x for x in amounts if x > 0), Decimal(0))
        losses = sum((-x for x in amounts if x < 0), Decimal(0))
        return dict(
            scope="hypothetical_quotes_after_costs", case=case, instants=instants,
            selected=len(amounts), abstained=SLOTS - len(amounts), cash_net_aud="0.00000000",
            wins=sum(x > 0 for x in amounts), losses=sum(x < 0 for x in amounts),
            flat=sum(x == 0 for x in amounts), net_aud=format(gains - losses, ".8f"),
            gross_profit_aud=format(gains, ".8f"), gross_loss_aud=format(losses, ".8f"),
            profit_factor=format(gains / losses, ".12f") if losses else None,
        )
