from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore", populate_by_name=True)

    app_name: str = "Crysim"
    app_env: Literal["development", "test", "production"] = "development"
    api_prefix: str = "/v1"
    app_api_key: str = Field(default="change-me", alias="APP_API_KEY")
    app_secret_key: str = Field(default="change-me-too", alias="APP_SECRET_KEY")
    database_url: str = Field(
        default="sqlite:///./crysim.db",
        alias="DATABASE_URL",
    )
    redis_url: str = Field(default="redis://localhost:6379/0", alias="REDIS_URL")
    coinbase_api_base_url: str = Field(default="https://api.coinbase.com", alias="COINBASE_API_BASE_URL")
    coinbase_bearer_token: str | None = Field(default=None, alias="COINBASE_BEARER_TOKEN")
    run_jobs_inline: bool = Field(default=False, alias="RUN_JOBS_INLINE")
    default_fee_bps: int = Field(default=60, alias="DEFAULT_FEE_BPS")
    default_slippage_bps: int = Field(default=8, alias="DEFAULT_SLIPPAGE_BPS")
    market_freshness_seconds: int = Field(default=180, alias="MARKET_FRESHNESS_SECONDS")
    prometheus_enabled: bool = Field(default=True, alias="PROMETHEUS_ENABLED")
    default_timeframes: list[str] = ["1m", "5m", "1h"]
    ops_cookie_name: str = "crysim_ops_api_key"
    seed_assets: list[tuple[str, str, int]] = [
        ("BTC", "Bitcoin", 8),
        ("ETH", "Ethereum", 8),
        ("DOGE", "Dogecoin", 8),
        ("DAI", "Dai Stablecoin", 8),
        ("USD", "US Dollar", 2),
    ]


@lru_cache
def get_settings() -> Settings:
    return Settings()
