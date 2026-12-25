"""Small offline example. All prices and provider observations are synthetic."""

import json
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

from sqlalchemy import select

from app.db import Base, make_engine
from app.market_data.archive import capture
from app.market_data.aud_quote import AudQuote, save_quote
from app.market_data.depth_storage import save_depth
from app.market_data.models import SOURCE
from app.paper.history import LimitDecision
from app.paper.venue import Limit, Rules
from app.risk.engine import run
from app.risk.evidence import Observation, Reference
from app.risk.journal import entries

START = 1_800_000_000_000
BTC = "BTCUSDT"
ETH = "ETHUSDT"


def rules(symbol: str) -> Rules:
    return Rules.parse(dict(
        symbol=symbol, status="TRADING", isSpotTradingAllowed=True,
        baseAsset=symbol[:-4], quoteAsset="USDT", orderTypes=["LIMIT"],
        filters=[
            dict(filterType="PRICE_FILTER", minPrice="0.01", maxPrice="1000000", tickSize="0.01"),
            dict(filterType="LOT_SIZE", minQty="0.001", maxQty="2", stepSize="0.001"),
            dict(filterType="NOTIONAL", minNotional="5", maxNotional="200"),
        ],
    ))


def example() -> tuple[list[bytes], tuple[Observation, ...], tuple[LimitDecision, ...]]:
    raw = make_engine("sqlite://")
    observations = []
    try:
        Base.metadata.create_all(raw)
        save_quote(raw, AudQuote(START, START, "1.499", "1.500", "100", "100"))
        for i in range(6):
            stamp = START + 300 * i
            references = {}
            for symbol in (BTC, ETH):
                ask = Decimal("100")
                save_depth(raw, dict(
                    symbol=symbol, update_id=i + 1, event_ms=stamp, received_ms=stamp,
                    bids=[[str(ask - Decimal("0.01") - j), "1"] for j in range(20)],
                    asks=[[str(ask + j), "1"] for j in range(20)],
                    known_bid_levels=20, known_ask_levels=20, snapshot_limit_per_side=1000,
                    display_levels_per_side=20,
                ), stamp)
                references[symbol] = Reference(i + 1, SOURCE, True, False, ("okx_spot",))
            observations.append(Observation(
                stamp, references, "kraken_spot", START, True, True, False, True,
            ))
        segments = [capture(raw, s, START, START + 1600) for s in (BTC, ETH)]
    finally:
        raw.dispose()
    orders = (
        LimitDecision("too-large", ETH, "buy", "0.10", START, Limit("100", "FOK")),
        LimitDecision("enter", BTC, "buy", "0.06", START + 300, Limit("100", "FOK")),
        LimitDecision("exit", BTC, "sell", "0.06", START + 900, Limit("99.99", "FOK")),
    )
    return segments, tuple(observations), orders


def main() -> None:
    args = example()
    instruments = {s: rules(s) for s in (BTC, ETH)}
    tick = Decimal("0.00001")
    with TemporaryDirectory() as folder:
        db = make_engine(f"sqlite:///{Path(folder) / 'example.db'}")
        try:
            result = run(db, *args, mode="new", rules=instruments, fx_tick=tick)
            db.dispose()
            if run(db, *args, mode="verify", rules=instruments, fx_tick=tick) != result:
                raise ValueError("verification failed")
            with db.connect() as conn:
                query = select(entries.c.record).order_by(entries.c.sequence)
                for item in conn.execute(query):
                    row = json.loads(item.record)
                    for phase in ("decision", "outcome"):
                        if phase in row:
                            print(json.dumps({phase: row[phase]}, sort_keys=True))
            print(json.dumps(dict(synthetic=True, verified=True, **result), sort_keys=True))
        finally:
            db.dispose()


if __name__ == "__main__":
    main()
