"""Two invented, clock-aligned market archives with a precisely known source outage."""

import hashlib
from dataclasses import dataclass

from app.influences.registry import SYMBOLS
from app.market_data import archive
from app.market_data.depth_models import SNAPSHOT_LIMIT, TOP_LEVELS
from app.market_data.models import SOURCE

START = 1_800_000_000_000 - 60_000  # The UTC hour changes halfway through.
SECONDS = 120
GAP_AT = 30
_STREAMS = ("trade", "depth")


@dataclass(frozen=True, slots=True)
class Scenario:
    """Drop source events in [GAP_AT, GAP_AT + gap_seconds), keeping all other IDs."""

    gap_seconds: int = 30
    stream: str = "both"
    symbol: str = "both"

    def __post_init__(self) -> None:
        if type(self.gap_seconds) is not int or not 0 <= self.gap_seconds <= SECONDS - GAP_AT:
            raise ValueError("invalid synthetic outage duration")
        if type(self.stream) is not str or self.stream not in (*_STREAMS, "both"):
            raise ValueError("invalid synthetic outage stream")
        if type(self.symbol) is not str or self.symbol not in (*SYMBOLS, "both"):
            raise ValueError("invalid synthetic outage symbol")

    def omitted(self, symbol: str, stream: str, second: int) -> bool:
        if (
            type(symbol) is not str or symbol not in SYMBOLS
            or type(stream) is not str or stream not in _STREAMS
            or type(second) is not int or not 0 <= second < SECONDS
        ):
            raise ValueError("invalid synthetic event")
        return (
            self.symbol in (symbol, "both") and self.stream in (stream, "both")
            and GAP_AT <= second < GAP_AT + self.gap_seconds
        )


def _segment(scenario: Scenario, symbol: str) -> bytes:
    # The final sample at second 120 is inside the archive. Its last event is at 119.
    body = bytearray(archive.line(archive.header(symbol, START, START + SECONDS * 1000 + 1)))
    count = 0
    for i in range(SECONDS):
        at = START + i * 1000
        price = 100 + i % 7 if symbol == "BTCUSDT" else 200 - i % 7
        if not scenario.omitted(symbol, "trade", i):
            body.extend(archive.line({
                "kind": "trade", "available_ms": at + 10,
                "data": {
                    "symbol": symbol, "source": SOURCE, "origin": "websocket",
                    "trade_id": i, "first_id": i, "last_id": i, "buyer_maker": i % 2 == 0,
                    "trade_ms": at, "event_ms": at, "received_ms": at + 10,
                    "price": str(price), "quantity": str(1 + i % 3),
                },
            }))
            count += 1
        if not scenario.omitted(symbol, "depth", i):
            body.extend(archive.line({
                "kind": "depth", "available_ms": at + 50,
                "data": {
                    "symbol": symbol, "source": SOURCE, "update_id": i,
                    "event_ms": at, "received_ms": at + 20, "sampled_ms": at + 50,
                    "bids": [[str(price - j), str(j + i % 4)] for j in range(1, 6)],
                    "asks": [[str(price + j), str(j + (i + 2) % 4)] for j in range(1, 6)],
                    "known_bid_levels": 5, "known_ask_levels": 5,
                    "snapshot_limit_per_side": SNAPSHOT_LIMIT,
                    "display_levels_per_side": TOP_LEVELS,
                },
            }))
            count += 1
    return bytes(body) + archive.line({"count": count, "sha256": hashlib.sha256(body).hexdigest()})


def segments(scenario: Scenario) -> tuple[bytes, ...]:
    """Generate immutable M2 inputs from the scenario alone, without clocks or services."""
    if type(scenario) is not Scenario:
        raise ValueError("expected synthetic scenario")
    return tuple(_segment(scenario, symbol) for symbol in SYMBOLS)
