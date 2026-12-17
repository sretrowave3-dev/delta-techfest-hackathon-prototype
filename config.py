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
    llm_fast_model: str = Field(default="", alias="LLM_FAST_MODEL")

    # Sarvam AI v2 (OpenAI-compatible + api-subscription-key header)
    # Non-thinking fast models first for crisp UX; thinking models kept as fallback.
    sarvam_api_key: str = Field(default="", alias="SARVAM_API_KEY")
    sarvam_base_url: str = Field(default="https://api.sarvam.ai/v2", alias="SARVAM_BASE_URL")
    sarvam_fast_model: str = Field(default="sarvam-105b-conversations", alias="SARVAM_FAST_MODEL")
    sarvam_reasoning_model: str = Field(default="gemma4", alias="SARVAM_REASONING_MODEL")
    sarvam_fallback_models: str = Field(default="sarvam-105b,qwen38-27b,glm5.3-flash", alias="SARVAM_FALLBACK_MODELS")

    # Optional additional fast providers for automatic cross-provider failover
    groq_api_key: str = Field(default="", alias="GROQ_API_KEY")
    groq_base_url: str = Field(default="https://api.groq.com/openai/v1", alias="GROQ_BASE_URL")
    groq_fast_model: str = Field(default="llama-3.1-8b-instant", alias="GROQ_FAST_MODEL")
    groq_reasoning_model: str = Field(default="llama-3.3-70b-versatile", alias="GROQ_REASONING_MODEL")

    gemini_api_key: str = Field(default="", alias="GEMINI_API_KEY")
    gemini_base_url: str = Field(
        default="https://generativelanguage.googleapis.com/v1beta/openai",
        alias="GEMINI_BASE_URL",
    )
    gemini_fast_model: str = Field(default="gemini-2.5-flash", alias="GEMINI_FAST_MODEL")
    gemini_reasoning_model: str = Field(default="gemini-2.5-flash", alias="GEMINI_REASONING_MODEL")

    # Adaptive fast auto-routing settings (tight budgets prevent UI stalls)
    ai_auto_routing: bool = Field(default=True, alias="AI_AUTO_ROUTING")
    ai_fast_timeout_seconds: float = Field(default=4.5, ge=1.5, le=30.0, alias="AI_FAST_TIMEOUT_SECONDS")
    ai_reasoning_timeout_seconds: float = Field(default=7.0, ge=2.0, le=60.0, alias="AI_REASONING_TIMEOUT_SECONDS")
    ai_max_total_timeout_seconds: float = Field(default=9.0, ge=2.0, le=90.0, alias="AI_MAX_TOTAL_TIMEOUT_SECONDS")

    http_timeout_seconds: float = Field(default=10.0, alias="HTTP_TIMEOUT_SECONDS")

    # Execution optimizer defaults (configurable fee assumptions in bps)
    default_maker_fee_bps: float = Field(default=2.0, alias="DEFAULT_MAKER_FEE_BPS")
    default_taker_fee_bps: float = Field(default=5.0, alias="DEFAULT_TAKER_FEE_BPS")

    # Background Delta handler (disabled by default to keep tests deterministic; toggleable via API/UI)
    background_monitor_enabled: bool = Field(default=False, alias="BACKGROUND_MONITOR_ENABLED")
    monitor_interval_seconds: float = Field(default=15.0, ge=3.0, le=300.0, alias="MONITOR_INTERVAL_SECONDS")
    monitor_default_symbols: str = Field(default="BTCUSD,ETHUSD", alias="MONITOR_DEFAULT_SYMBOLS")

    # Telegram Bot push notifications (optional; create bot via @BotFather)
    telegram_bot_token: str = Field(default="", alias="TELEGRAM_BOT_TOKEN")
    telegram_chat_id: str = Field(default="", alias="TELEGRAM_CHAT_ID")
    telegram_alerts_enabled: bool = Field(default=True, alias="TELEGRAM_ALERTS_ENABLED")
    telegram_min_severity: str = Field(default="warn", alias="TELEGRAM_MIN_SEVERITY")

    @property
    def has_telegram_credentials(self) -> bool:
        """Return True when both Telegram bot token and chat ID are configured."""
        return bool(self.telegram_bot_token.strip() and self.telegram_chat_id.strip())

    @property
    def has_delta_credentials(self) -> bool:
        """Return True when both Delta API key and secret are configured."""
        return bool(self.delta_api_key.strip() and self.delta_api_secret.strip())

    @property
    def configured_ai_providers(self) -> list[str]:
        """Return ordered names of configured cloud AI providers (never exposes keys)."""
        providers: list[str] = []
        if self.sarvam_api_key.strip():
            providers.append("sarvam")
        if self.groq_api_key.strip():
            providers.append("groq")
        if self.gemini_api_key.strip():
            providers.append("gemini")
        if self.llm_api_key.strip():
            providers.append("openai_compat")
        return providers

    @property
    def has_llm_credentials(self) -> bool:
        """Return True when any supported AI provider API key is configured."""
        return bool(self.configured_ai_providers)


@lru_cache
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
