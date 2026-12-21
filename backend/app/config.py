import re
from decimal import Decimal
from typing import Literal

from pydantic import Field, field_validator, model_validator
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
    micro_data_enabled: bool = False
    depth_data_enabled: bool = False
    depth_sample_ms: int = Field(default=5000, ge=250, le=5000)
    aud_book_enabled: bool = False
    aud_stream_enabled: bool = False
    aud_venues_enabled: bool = False
    aud_quote_enabled: bool = False
    aud_reference_enabled: bool = False
    redundant_reference_enabled: bool = False
    reference_max_deviation_bps: int = Field(default=100, ge=10, le=100)
    depth_retention_hours: int = Field(default=24, ge=1, le=168)
    depth_row_cap: int = Field(default=10_000, ge=1000, le=50_000)
    micro_retention_hours: int = Field(default=24, ge=1, le=168)
    micro_row_cap: int = Field(default=100_000, ge=1000, le=250_000)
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

    @model_validator(mode="after")
    def validate_micro_config(self) -> "Settings":
        if self.redundant_reference_enabled and not self.micro_data_enabled:
            raise ValueError("Redundant reference requires primary microstructure enabled")
        if self.aud_book_enabled and not self.aud_quote_enabled:
            raise ValueError("AUD book requires AUD quotes enabled")
        if self.aud_stream_enabled and not self.aud_reference_enabled:
            raise ValueError("AUD stream requires AUD reference enabled")
        if self.aud_venues_enabled and not self.aud_reference_enabled:
            raise ValueError("AUD venues require AUD reference enabled")
        if self.aud_quote_enabled and not self.aud_reference_enabled:
            raise ValueError("AUD quotes require AUD reference enabled")
        if self.aud_reference_enabled and not self.market_data_enabled:
            raise ValueError("AUD reference requires market data enabled")
        if self.depth_data_enabled and not self.market_data_enabled:
            raise ValueError("Depth collection requires market data enabled")
        if self.micro_data_enabled and not self.market_data_enabled:
            raise ValueError("Microstructure collection requires market data enabled")
        return self
