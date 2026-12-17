"""Async Telegram Bot notifier for live Stryke risk & anomaly alerts.

Uses the official Telegram Bot HTTP API (`sendMessage`) over a pooled `httpx.AsyncClient`.
Never logs or exposes the bot token in responses, status payloads, or error messages.
"""

from __future__ import annotations

import html
import logging
import time
from datetime import datetime, timezone
from typing import Any, Optional

import httpx

from config import Settings
from schemas import MonitorAlert, TelegramStatusResponse

logger = logging.getLogger(__name__)

SEVERITY_RANK = {"info": 1, "warn": 2, "critical": 3}
SEVERITY_BADGE = {"info": "INFO", "warn": "WARN", "critical": "CRITICAL"}


def mask_chat_id(chat_id: str) -> str:
    """Safely mask a Telegram chat ID for UI display."""
    clean = chat_id.strip()
    if not clean:
        return "not-set"
    if len(clean) <= 4:
        return "*" * len(clean)
    return f"...{clean[-4:]}"


class TelegramNotifier:
    """Sends rate-limited, HTML-escaped risk & anomaly notifications via Telegram Bot API."""

    def __init__(
        self,
        settings: Settings,
        transport: Optional[httpx.AsyncBaseTransport] = None,
    ) -> None:
        self.settings = settings
        self._bot_token: str = settings.telegram_bot_token.strip()
        self.chat_id: str = settings.telegram_chat_id.strip()
        self.enabled: bool = bool(settings.telegram_alerts_enabled)
        sev = (settings.telegram_min_severity or "warn").strip().lower()
        self.min_severity: str = sev if sev in SEVERITY_RANK else "warn"

        self.sent_count: int = 0
        self.failed_count: int = 0
        self.last_sent_at: Optional[datetime] = None
        self.last_error: Optional[str] = None
        self._last_key_ts: dict[str, float] = {}
        self._last_any_ts: float = 0.0

        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(8.0),
            limits=httpx.Limits(max_connections=4, max_keepalive_connections=2),
            transport=transport,
        )

    @property
    def token_configured(self) -> bool:
        return bool(self._bot_token)

    @property
    def chat_id_configured(self) -> bool:
        return bool(self.chat_id)

    @property
    def is_configured(self) -> bool:
        return bool(self._bot_token and self.chat_id)

    async def close(self) -> None:
        await self._client.aclose()

    def _redact(self, text: str) -> str:
        if self._bot_token and self._bot_token in text:
            return text.replace(self._bot_token, "[REDACTED]")
        return text

    def update_config(
        self,
        chat_id: Optional[str] = None,
        min_severity: Optional[str] = None,
        enabled: Optional[bool] = None,
    ) -> TelegramStatusResponse:
        """Update non-secret notification preferences at runtime."""
        if chat_id is not None:
            self.chat_id = chat_id.strip()
        if min_severity is not None and min_severity.lower() in SEVERITY_RANK:
            self.min_severity = min_severity.lower()
        if enabled is not None:
            self.enabled = bool(enabled)
        return self.get_status()

    def get_status(self) -> TelegramStatusResponse:
        return TelegramStatusResponse(
            token_configured=self.token_configured,
            chat_id_configured=self.chat_id_configured,
            configured=self.is_configured,
            enabled=self.enabled,
            min_severity=self.min_severity,
            chat_id_masked=mask_chat_id(self.chat_id),
            sent_count=self.sent_count,
            failed_count=self.failed_count,
            last_sent_at=self.last_sent_at,
            last_error=self.last_error,
        )

    def _check_cooldown(self, dedupe_key: Optional[str], cooldown_sec: float) -> Optional[str]:
        now = time.monotonic()
        if self._last_any_ts and (now - self._last_any_ts) < 1.0:
            return "Rate-limited briefly to prevent notification flood."
        if dedupe_key:
            prev = self._last_key_ts.get(dedupe_key)
            if prev is not None and (now - prev) < cooldown_sec:
                return "Alert suppressed by deduplication cooldown."
        return None

    async def send_html(
        self,
        html_text: str,
        chat_id: Optional[str] = None,
        dedupe_key: Optional[str] = None,
        cooldown_sec: float = 0.0,
    ) -> dict[str, Any]:
        """Send an HTML-formatted message via Telegram Bot API without leaking token details."""
        target_chat = (chat_id or self.chat_id).strip()
        if not self.enabled and dedupe_key is not None:
            return {"sent": False, "reason": "Telegram notifications are paused.", "message_id": None}
        if not self._bot_token:
            return {
                "sent": False,
                "reason": "TELEGRAM_BOT_TOKEN is not set in .env (create a bot via @BotFather).",
                "message_id": None,
            }
        if not target_chat:
            return {
                "sent": False,
                "reason": "Enter your Telegram Chat ID (or set TELEGRAM_CHAT_ID in .env).",
                "message_id": None,
            }
        if cooldown_sec > 0:
            skip_reason = self._check_cooldown(dedupe_key, cooldown_sec)
            if skip_reason:
                return {"sent": False, "reason": skip_reason, "message_id": None}

        url = f"https://api.telegram.org/bot{self._bot_token}/sendMessage"
        payload = {
            "chat_id": target_chat,
            "text": html_text[:3900],
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        try:
            resp = await self._client.post(url, json=payload)
        except Exception as exc:
            err = f"Telegram network error ({type(exc).__name__})"
            self.failed_count += 1
            self.last_error = err
            logger.warning(err)
            return {"sent": False, "reason": err, "message_id": None}

        try:
            data = resp.json()
        except ValueError:
            data = {}

        if resp.status_code >= 400 or not data.get("ok", False):
            desc = self._redact(str(data.get("description") or f"HTTP {resp.status_code}"))
            err = f"Telegram API error ({resp.status_code}): {desc[:140]}"
            self.failed_count += 1
            self.last_error = err
            logger.warning(err)
            return {"sent": False, "reason": err, "message_id": None}

        now_mono = time.monotonic()
        self._last_any_ts = now_mono
        if dedupe_key:
            self._last_key_ts[dedupe_key] = now_mono
        self.sent_count += 1
        self.last_error = None
        self.last_sent_at = datetime.now(timezone.utc)
        message_id = (data.get("result") or {}).get("message_id")
        return {"sent": True, "reason": "Notification delivered to Telegram.", "message_id": message_id}

    async def send_alert(self, alert: MonitorAlert, chat_id: Optional[str] = None) -> dict[str, Any]:
        """Format and deliver a watchdog anomaly alert if severity meets threshold."""
        if not self.enabled:
            return {"sent": False, "reason": "Telegram notifications are paused.", "message_id": None}
        alert_rank = SEVERITY_RANK.get(alert.severity.lower(), 1)
        min_rank = SEVERITY_RANK.get(self.min_severity, 2)
        if alert_rank < min_rank:
            return {
                "sent": False,
                "reason": f"Skipped ({alert.severity} below min_severity={self.min_severity}).",
                "message_id": None,
            }
        badge = SEVERITY_BADGE.get(alert.severity.lower(), "ALERT")
        text = (
            f"<b>STRYKE [{badge}] &bull; {html.escape(alert.symbol)}</b>\n"
            f"<b>Type:</b> <code>{html.escape(alert.kind)}</code>\n"
            f"{html.escape(alert.message)}\n"
            f"<b>Action:</b> {html.escape(alert.recommended_action)}"
        )
        return await self.send_html(
            text,
            chat_id=chat_id,
            dedupe_key=f"alert:{alert.kind}:{alert.symbol}",
            cooldown_sec=90.0,
        )

    async def send_trade_alert(
        self,
        symbol: str,
        decision: str,
        risk_score: float,
        summary: str,
        chat_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """Send an on-demand pre-trade verdict summary to Telegram."""
        text = (
            f"<b>STRYKE RISK GUARD &bull; {html.escape(decision.upper())}</b>\n"
            f"<b>Contract:</b> <code>{html.escape(symbol.upper())}</code> | "
            f"<b>Risk Score:</b> <code>{risk_score:.1f}/100</code>\n"
            f"{html.escape(summary[:900])}"
        )
        return await self.send_html(text, chat_id=chat_id)

    async def send_test_notification(self, chat_id: Optional[str] = None) -> dict[str, Any]:
        """Send a confirmation test ping to verify bot connectivity."""
        ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        text = (
            "<b>STRYKE Telegram Alerts Connected</b>\n"
            f"You will receive live <code>{html.escape(self.min_severity.upper())}+</code> "
            "market anomaly &amp; liquidation alerts here.\n"
            f"<i>Test ping sent at {ts}</i>"
        )
        return await self.send_html(text, chat_id=chat_id)
