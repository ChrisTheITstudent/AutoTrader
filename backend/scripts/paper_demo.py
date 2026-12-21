"""Exercise the offline simulator on synthetic observations without starting the app."""

import json
import time
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path
from typing import Literal

from app.market_data.aud_quote import AudQuote
from app.paper.replay import Intent, Sample, replay


def scenario(index: int, side: Literal["buy", "sell"], quantity: str) -> Sample:
    decision = 1000 * index
    book = {
        "symbol": "BTCUSDT",
        "update_id": index,
        "event_ms": decision + 260,
        "received_ms": decision + 290,
        "bids": [[str(99990 - i * 10), "0.001"] for i in range(20)],
        "asks": [[str(100010 + i * 10), "0.00005"] for i in range(20)],
    }
    return Sample(
        Intent(f"demo-{index}", side, quantity, decision, "100000"),
        book,
        AudQuote(decision, decision, "1.499", "1.500", "100", "100"),
        "kraken_spot",
    )


def main() -> None:
    orders = [
        scenario(1, "buy", "0.0002"),
        scenario(2, "buy", "0.0001"),
        scenario(3, "sell", "0.0001"),
    ]
    result = replay("BTCUSDT", orders)
    directory = Path(__file__).resolve().parents[1] / "logs"
    directory.mkdir(exist_ok=True)
    path = directory / f"paper-synthetic-{time.time_ns()}.jsonl"
    with path.open("x", encoding="utf-8") as stream:
        for row in result.journal:
            stream.write(row + "\n")
    print(
        json.dumps(
            dict(
                synthetic=True,
                initial_aud=str(Decimal("50.00")),
                outcomes=[json.loads(r).get("reason", "filled") for r in result.journal],
                balance=asdict(result.balance),
                journal=path.name,
            ),
            default=str,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
