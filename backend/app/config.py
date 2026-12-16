from decimal import Decimal
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="AUTOTRADER_", extra="ignore")

    # Deliberately no live mode in M1, even via environment overrides.
    mode: Literal["paper"] = "paper"
    database_url: str = "sqlite:///./autotrader.db"
    starting_capital_aud: Decimal = Field(
        default=Decimal("50.00"), gt=0, max_digits=12, decimal_places=2
    )
