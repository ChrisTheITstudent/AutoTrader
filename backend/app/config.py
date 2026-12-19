import re
from decimal import Decimal
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="AUTOTRADER_", extra="ignore")

    # Deliberately no live mode in M1, even via environment overrides.
    mode: Literal["paper"] = "paper"
    database_url: str = "sqlite:///./autotrader.db"
    starting_capital_aud: Decimal = Field(
        default=Decimal("50.00"), gt=0, max_digits=12, decimal_places=2
    )


    market_data_enabled: bool = False
    market_data_symbols: tuple[str, ...] = ("BTCUSDT", "ETHUSDT")
    market_data_history_limit: int = Field(default=241, ge=2, le=1000)
    market_data_stale_seconds: int = Field(default=15, ge=5, le=120)

    @field_validator("market_data_symbols")
    @classmethod
    def validate_symbols(cls, symbols: tuple[str, ...]) -> tuple[str, ...]:
        if not 1 <= len(symbols) <= 5 or len(set(symbols)) != len(symbols):
            raise ValueError("Choose 1-5 unique symbols")
        if any(not re.fullmatch(r"[A-Z0-9]{5,20}", symbol) for symbol in symbols):
            raise ValueError("Symbols must be uppercase alphanumeric")
        return symbols
