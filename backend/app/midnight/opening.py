"""Fixed M4 opening lot for the M13 synthetic study, isolated from all running accounts."""

import json
from dataclasses import dataclass
from decimal import Context, Decimal, localcontext
from functools import lru_cache

from app.backtest.design import BASE, BTC, ETH, START, STRESS, Probe, Window
from app.backtest.replay import prepare, replay_trial, sha
from app.backtest.tape import Tick
from app.paper.history import Portfolio, Position, encode
from app.risk.limits import Limits

# Reviewed M6 reports, including the scenario manifest and verified M4 journal.
# Key order is asset, partial purchase, higher costs. Never pin a result on receipt.
_PINS: dict[tuple[str, bool, bool], str] = {
    (BTC, False, False): "f86c3a303a21e2b43bbaa9cb52a1a178da767d3ba3556f40309b6709df7e843b",
    (BTC, False, True): "280fb76dc487f981c9857f99cf655d54bdedc747eebbb2fc81d71b41a1db4f03",
    (BTC, True, False): "3e53c03e2e8ea1cab4ebbdea761921a3098b69bf27aca7dcf9c4d13abaa8a8a9",
    (BTC, True, True): "8f2ea291058dd7fb9182c6463b58b2cceb878c85a3faf9deeea6b5fbf4ca96da",
    (ETH, False, False): "6e13c52e303e8ff2b2890704f50d0d530eb8a5360a514d9d78fbd470a1d03ddb",
    (ETH, False, True): "1ec7e101e2eacb0d491af3556106c9242e114af12dfa25f85607f2cb0bb0b5ae",
    (ETH, True, False): "1da677623f4ce6f66eb00a2507626d23e19f3f4bc71317ddf89981d6b0bd8cae",
    (ETH, True, True): "6aee17df8f3699c176f8ae408eafac27bc7d74b6a0cb1e3eff623003eb5e0ef7",
}


@dataclass(frozen=True, slots=True)
class Opening:
    portfolio: Portfolio
    limits: Limits
    journal: str
    at_ms: int
    order_id: str
    filled: str
    cancelled: str


def opening_window(asset: str, partial: bool) -> Window:
    ticks = tuple(
        Tick(START + ms, ask_qty="0.060" if partial and ms in (2000, 2500) else "1")
        for ms in range(0, 3001, 500)
    )
    order = Probe(START + 1500, asset, "buy", "0.061" if partial else "0.060",
                  "IOC" if partial else "FOK")
    return Window("opening", ticks, (order,))


@lru_cache(maxsize=8)
def _report(asset: str, partial: bool, stress: bool) -> bytes:
    """Only immutable bytes are cached. The simulator uses disposable in-memory databases."""
    with localcontext(Context(prec=160)):
        prepared = prepare(opening_window(asset, partial))
        trial = replay_trial(prepared, "probe", STRESS if stress else BASE)
    return encode(trial).encode("ascii")


def opening(asset: str, partial: bool, stress: bool) -> Opening:
    """Recreate the settled account at START + 3000, with no inferred future validity."""
    if (type(asset) is not str or asset not in (BTC, ETH)
            or type(partial) is not bool or type(stress) is not bool):
        raise ValueError("invalid synthetic opening")
    raw = _report(asset, partial, stress)
    if sha(raw) != _PINS[asset, partial, stress]:
        raise ValueError("changed opening evidence")
    trial = json.loads(raw)
    events = trial["events"]
    manifest = trial["manifest"]
    records = [e["record"] for e in events]
    requests = [r["request"] for r in records if "request" in r]
    fills = [r["outcome"] for r in records if r.get("outcome", {}).get("status")
             in ("partial", "filled")]
    if (manifest["source"] != "synthetic" or manifest["start_aud"] != "50.00"
            or trial["status"] != "complete" or not trial["performance"]["complete"]
            or trial["pending"] is not None or requests != manifest["orders"]
            or len(requests) != 1 or requests[0]["symbol"] != asset or len(fills) != 1
            or [r["at_ms"] for r in records] != list(range(START, START + 3001, 500))):
        raise ValueError("incomplete opening")
    fill = fills[0]
    end = events[-1]
    account = end["account"]
    positions = {s: Position(Decimal(p["quantity"]), Decimal(p["basis_aud"]))
                 for s, p in account["positions"].items()}
    portfolio = Portfolio(positions, Decimal(account["cash_aud"]), Decimal(account["fees_aud"]),
                          Decimal(account["realized_aud"]))
    state = end["limits"]
    at = START + 3000
    limits = Limits(
        at_ms=state["at_ms"], opening=Decimal(state["opening"]), peak=Decimal(state["peak"]),
        equity=Decimal(state["equity"]), suspended=state["suspended"],
        boundary_missing=state["boundary_missing"], stopped=state["stopped"],
        stop_reason=state["stop_reason"],
    )
    quantity, cancelled = Decimal(fill["filled_quantity"]), Decimal(fill["cancelled_quantity"])
    if (state["at_ms"] != at or end["record"]["observation"]["qualified_until_ms"] != at
            or limits.blocked or limits.suspended or limits.stopped
            or fill["order_id"] != requests[0]["order_id"]
            or fill["status"] != ("partial" if partial else "filled")
            or positions[asset].quantity != quantity or quantity != Decimal("0.060")
            or positions[ETH if asset == BTC else BTC] != Position()
            or cancelled != (Decimal("0.001") if partial else 0)):
        raise ValueError("unreconciled opening")
    return Opening(portfolio, limits, trial["journal_sha256"], at, fill["order_id"],
                   format(quantity, ".3f"), format(cancelled, ".3f"))
