"""Hermetic pytest defaults so local `.env` secrets never leak into unit tests."""

from __future__ import annotations

import pytest

from config import get_settings


@pytest.fixture(autouse=True)
def _isolate_tests_from_local_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in (
        "SARVAM_API_KEY",
        "GROQ_API_KEY",
        "GEMINI_API_KEY",
        "LLM_API_KEY",
        "DELTA_API_KEY",
        "DELTA_API_SECRET",
        "TELEGRAM_BOT_TOKEN",
        "TELEGRAM_CHAT_ID",
    ):
        monkeypatch.setenv(key, "")
    monkeypatch.setenv("DRY_RUN", "true")
    monkeypatch.setenv("BACKGROUND_MONITOR_ENABLED", "false")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
