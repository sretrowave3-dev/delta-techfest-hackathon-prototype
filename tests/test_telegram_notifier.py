"""Tests for TelegramNotifier, watchdog alert delivery, token redaction, and API routes."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from background_handler import BackgroundDeltaHandler
from config import Settings
from delta_client import DeltaExchangeClient
from main import app
from schemas import MonitorAlert
from telegram_notifier import TelegramNotifier


SECRET_TOKEN = "123456:FAKE_TELEGRAM_TOKEN_XYZ"


def _make_alert(severity: str = "warn", kind: str = "spread_spike", msg: str = "Spread > 20 bps & <risk>") -> MonitorAlert:
    return MonitorAlert(
        id="a1",
        severity=severity,
        kind=kind,
        symbol="BTCUSD",
        message=msg,
        metric_value=22.5,
        threshold=15.0,
        recommended_action="Switch to post_only limit_order.",
        created_at=datetime.now(timezone.utc),
    )


@pytest.mark.asyncio
async def test_telegram_html_escape_severity_filter_and_cooldown() -> None:
    sent_payloads: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert SECRET_TOKEN in str(request.url)
        sent_payloads.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 77}})

    settings = Settings(
        TELEGRAM_BOT_TOKEN=SECRET_TOKEN,
        TELEGRAM_CHAT_ID="987654321",
        TELEGRAM_MIN_SEVERITY="warn",
        TELEGRAM_ALERTS_ENABLED=True,
    )
    notifier = TelegramNotifier(settings=settings, transport=httpx.MockTransport(handler))
    try:
        # Below min_severity -> skipped
        info_res = await notifier.send_alert(_make_alert(severity="info"))
        assert info_res["sent"] is False
        assert len(sent_payloads) == 0

        # Warn -> delivered with HTML escaping
        warn_res = await notifier.send_alert(_make_alert(severity="warn"))
        assert warn_res["sent"] is True
        assert warn_res["message_id"] == 77
        assert "&lt;risk&gt;" in sent_payloads[0]["text"]
        assert "&amp;" in sent_payloads[0]["text"]

        # Duplicate immediately -> suppressed by cooldown
        dup_res = await notifier.send_alert(_make_alert(severity="warn"))
        assert dup_res["sent"] is False
        assert len(sent_payloads) == 1

        # Token must never leak in status
        status_json = notifier.get_status().model_dump_json()
        assert SECRET_TOKEN not in status_json
        assert "987654321" not in status_json
        assert "...4321" in status_json
    finally:
        await notifier.close()


@pytest.mark.asyncio
async def test_telegram_token_redacted_on_error() -> None:
    def failing_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"ok": False, "description": f"Unauthorized for {SECRET_TOKEN}"})

    settings = Settings(TELEGRAM_BOT_TOKEN=SECRET_TOKEN, TELEGRAM_CHAT_ID="111222333")
    notifier = TelegramNotifier(settings=settings, transport=httpx.MockTransport(failing_handler))
    try:
        res = await notifier.send_test_notification()
        assert res["sent"] is False
        assert SECRET_TOKEN not in res["reason"]
        assert "[REDACTED]" in res["reason"]
        assert notifier.failed_count == 1
        assert SECRET_TOKEN not in (notifier.last_error or "")
    finally:
        await notifier.close()


@pytest.mark.asyncio
async def test_watchdog_triggers_telegram_alert_non_blockingly() -> None:
    delivered: list[str] = []

    def tg_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        delivered.append(body["text"])
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 9}})

    def delta_handler(request: httpx.Request) -> httpx.Response:
        if "/tickers/" in request.url.path:
            return httpx.Response(
                200,
                json={
                    "success": True,
                    "result": {
                        "product_id": 27,
                        "symbol": "BTCUSD",
                        "contract_type": "perpetual_futures",
                        "mark_price": "45000",
                        "spot_price": "44000",  # triggers basis_divergence (warn)
                        "funding_rate": "0.09",  # triggers funding_pressure (warn)
                        "quotes": {"best_bid": "44999", "best_ask": "45001"},
                    },
                },
            )
        if "/products/" in request.url.path:
            return httpx.Response(
                200,
                json={
                    "success": True,
                    "result": {"id": 27, "symbol": "BTCUSD", "contract_value": "0.001", "tick_size": "0.5"},
                },
            )
        if "/l2orderbook/" in request.url.path:
            return httpx.Response(
                200,
                json={
                    "success": True,
                    "result": {
                        "symbol": "BTCUSD",
                        "buy": [{"price": "44999", "size": 200}],
                        "sell": [{"price": "45001", "size": 200}],
                    },
                },
            )
        return httpx.Response(404, json={"success": False})

    settings = Settings(
        TELEGRAM_BOT_TOKEN=SECRET_TOKEN,
        TELEGRAM_CHAT_ID="555666777",
        MONITOR_DEFAULT_SYMBOLS="BTCUSD",
    )
    tg = TelegramNotifier(settings=settings, transport=httpx.MockTransport(tg_handler))
    dc = DeltaExchangeClient(settings=settings, transport=httpx.MockTransport(delta_handler))
    monitor = BackgroundDeltaHandler(settings=settings, delta_client=dc, telegram_notifier=tg)
    try:
        await monitor.poll_once()
        await asyncio.sleep(0.05)
        assert len(delivered) >= 1
        assert "BTCUSD" in delivered[0]
    finally:
        await monitor.stop()
        await tg.close()
        await dc.close()


def test_telegram_fastapi_endpoints() -> None:
    def tg_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 101}})

    with TestClient(app) as tc:
        # Default unconfigured state
        h = tc.get("/health").json()
        assert h["telegram_configured"] is False

        st = tc.get("/api/telegram/status").json()
        assert st["configured"] is False

        unconf = tc.post("/api/telegram/test", json={}).json()
        assert unconf["sent"] is False
        assert "TELEGRAM_BOT_TOKEN" in unconf["reason"]

        # Swap in mocked configured notifier
        mock_notifier = TelegramNotifier(
            settings=Settings(TELEGRAM_BOT_TOKEN=SECRET_TOKEN, TELEGRAM_CHAT_ID="123456"),
            transport=httpx.MockTransport(tg_handler),
        )
        app.state.telegram_notifier = mock_notifier

        cfg = tc.post("/api/telegram/config", json={"min_severity": "critical", "enabled": True})
        assert cfg.status_code == 200
        assert cfg.json()["min_severity"] == "critical"

        test_send = tc.post("/api/telegram/test", json={})
        assert test_send.status_code == 200
        assert test_send.json()["sent"] is True
        assert test_send.json()["message_id"] == 101

        verdict = tc.post(
            "/api/telegram/send-alert",
            json={"symbol": "BTCUSD", "decision": "BLOCK", "risk_score": 94.0, "summary": "Thin book & 50x"},
        )
        assert verdict.status_code == 200
        assert verdict.json()["sent"] is True
