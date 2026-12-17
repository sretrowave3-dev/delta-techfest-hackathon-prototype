"""Application configuration loaded from environment variables."""

from functools import lru_cache
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed application settings loaded from `.env` and environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    delta_base_url: str = Field(
        default="https://api.india.delta.exchange",
        alias="DELTA_BASE_URL",
    )
    delta_api_key: str = Field(default="", alias="DELTA_API_KEY")
    delta_api_secret: str = Field(default="", alias="DELTA_API_SECRET")
    dry_run: bool = Field(default=True, alias="DRY_RUN")

    llm_api_key: str = Field(default="", alias="LLM_API_KEY")
    llm_base_url: str = Field(default="https://api.openai.com/v1", alias="LLM_BASE_URL")
    llm_model: str = Field(default="gpt-4o-mini", alias="LLM_MODEL")

    http_timeout_seconds: float = Field(default=10.0, alias="HTTP_TIMEOUT_SECONDS")

    # Execution optimizer defaults (configurable fee assumptions in bps)
    default_maker_fee_bps: float = Field(default=2.0, alias="DEFAULT_MAKER_FEE_BPS")
    default_taker_fee_bps: float = Field(default=5.0, alias="DEFAULT_TAKER_FEE_BPS")

    # Background Delta handler (disabled by default to keep tests deterministic; toggleable via API/UI)
    background_monitor_enabled: bool = Field(default=False, alias="BACKGROUND_MONITOR_ENABLED")
    monitor_interval_seconds: float = Field(default=15.0, ge=3.0, le=300.0, alias="MONITOR_INTERVAL_SECONDS")
    monitor_default_symbols: str = Field(default="BTCUSD,ETHUSD", alias="MONITOR_DEFAULT_SYMBOLS")

    @property
    def has_delta_credentials(self) -> bool:
        """Return True when both Delta API key and secret are configured."""
        return bool(self.delta_api_key.strip() and self.delta_api_secret.strip())

    @property
    def has_llm_credentials(self) -> bool:
        """Return True when an optional LLM API key is configured."""
        return bool(self.llm_api_key.strip())


@lru_cache
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
