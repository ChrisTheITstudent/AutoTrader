"""One private observation. Missing inputs stay missing."""
from dataclasses import dataclass
from typing import Literal

from app.market_data.aud_quote import AudQuote
from app.market_data.micro_models import BookQuote


@dataclass(frozen=True, slots=True)
class Frame:
    slot: int
    at_ms: int
    btc: BookQuote | None
    eth: BookQuote | None
    fx: AudQuote | None
    source: Literal["kraken_spot", "independent_reserve"] | None
    reasons: tuple[str, ...] = ()

    @property
    def complete(self) -> bool:
        return all((self.btc, self.eth, self.fx, self.source)) and not self.reasons
