"""Tests for backend bug fixes, smart execution optimizer, background handler, and AI copilot."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from ai_copilot import chat_with_copilot
from ai_router import AIRouter, classify_routing_tier
from background_handler import BackgroundDeltaHandler
from config import Settings
from delta_client import DeltaAPIError, DeltaExchangeClient, DeltaSymbolNotFoundError
from execution_optimizer import (
    build_execution_plan,
    compute_basis_divergence_bps,
    compute_liquidity_cliff_bps,
    compute_orderbook_imbalance,
)
from main import app
from model_engine import build_market_snapshot, evaluate_trade
from schemas import (
    CopilotChatRequest,
    DecisionType,
    EvaluateRequest,
    ExecutePlanRequest,
    ExecutionStrategy,
    MarketScenarioOverride,
    OrderSide,
    OrderType,
)


TICKER = {
    "product_id": 27,
    "symbol": "BTCUSD",
    "contract_type": "perpetual_futures",
    "description": "Bitcoin Perpetual",
    "close": 45000.0,
    "mark_price": "45000.0",
    "spot_price": "44850.0",  # +33.4 bps basis divergence
    "high": 45900.0,
    "low": 44100.0,
    "funding_rate": "0.01",
    "contract_value": "0.001",
    "tick_size": "0.5",
    "leverage": 100,
    "oi_value_usd": "40000000",
    "turnover_usd": 1500000000.0,
    "quotes": {"best_bid": "44999.5", "best_ask": "45000.5", "mark_iv": "-0.5"},
    "greeks": None,
}

PRODUCT = {
    "id": 27,
    "symbol": "BTCUSD",
    "contract_type": "perpetual_futures",
    "description": "Bitcoin Perpetual",
    "contract_value": "0.001",
    "tick_size": "0.5",
    "initial_margin": "1.0",
    "maintenance_margin": "0.5",
    "default_leverage": "100.0",
    "annualized_funding": "10.95",
}

ORDERBOOK_DEEP = {
    "symbol": "BTCUSD",
    "buy": [
        {"price": "44999.5", "size": 250},
        {"price": "44998.5", "size": 250},
        {"price": "44997.0", "size": 500},
    ],
    "sell": [
        {"price": "45000.5", "size": 50},
        {"price": "45015.0", "size": 60},
        {"price": "45080.0", "size": 120},
        {"price": "45200.0", "size": 500},
    ],
}

ORDERBOOK_WIDE_SPREAD = {
    "symbol": "BTCUSD",
    "buy": [{"price": "44970.0", "size": 400}, {"price": "44950.0", "size": 400}],
    "sell": [{"price": "45030.0", "size": 400}, {"price": "45050.0", "size": 400}],
}


def _mock_delta_transport(
    orderbook: dict[str, Any] = ORDERBOOK_DEEP,
    ticker: dict[str, Any] = TICKER,
    positions: list[dict[str, Any]] | None = None,
    order_capture: list[dict[str, Any]] | None = None,
) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path in ("/v2/tickers/BTCUSD", "/v2/tickers/SOLUSD"):
            sym = path.split("/")[-1]
            t = dict(ticker)
            t["symbol"] = sym
            return httpx.Response(200, json={"success": True, "result": t})
        if path in ("/v2/products/BTCUSD", "/v2/products/SOLUSD"):
            sym = path.split("/")[-1]
            p = dict(PRODUCT)
            p["symbol"] = sym
            return httpx.Response(200, json={"success": True, "result": p})
        if path in ("/v2/l2orderbook/BTCUSD", "/v2/l2orderbook/SOLUSD"):
            ob = dict(orderbook)
            ob["symbol"] = path.split("/")[-1]
            return httpx.Response(200, json={"success": True, "result": ob})
        if path == "/v2/tickers":
            return httpx.Response(200, json={"success": True, "result": [ticker]})
        if path == "/v2/positions/margined":
            return httpx.Response(200, json={"success": True, "result": positions or []})
        if path == "/v2/orders" and request.method == "POST":
            if order_capture is not None:
                order_capture.append(json.loads(request.content.decode("utf-8")))
            return httpx.Response(200, json={"success": True, "result": {"id": 4242, "state": "open"}})
        if "BADSYM" in path:
            return httpx.Response(400, json={"error": {"code": "invalid_contract"}, "success": False})
        return httpx.Response(404, json={"success": False, "error": {"code": "not_found"}})

    return httpx.MockTransport(handler)


@pytest.mark.asyncio
async def test_invalid_contract_400_maps_to_404_and_clean_error_message() -> None:
    client = DeltaExchangeClient(settings=Settings(DRY_RUN=True), transport=_mock_delta_transport())
    try:
        with pytest.raises(DeltaSymbolNotFoundError) as exc_info:
            await client.get_ticker("BADSYM")
        assert exc_info.value.status_code == 404
        assert "BADSYM" in exc_info.value.message
        assert "{'code'" not in exc_info.value.message

        msg = DeltaExchangeClient._extract_error_message({"error": {"code": "invalid_contract"}}, 400)
        assert msg == "Delta API error (400) [invalid_contract]"
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_transient_get_retry_and_no_post_retry() -> None:
    attempts = {"get": 0, "post": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path == "/v2/products/BTCUSD":
            attempts["get"] += 1
            if attempts["get"] == 1:
                return httpx.Response(503, json={"success": False, "error": {"code": "unavailable"}})
            return httpx.Response(200, json={"success": True, "result": PRODUCT})
        if request.method == "POST" and request.url.path == "/v2/orders":
            attempts["post"] += 1
            return httpx.Response(503, json={"success": False, "error": {"code": "unavailable"}})
        return httpx.Response(404, json={"success": False})

    settings = Settings(DELTA_API_KEY="k123456", DELTA_API_SECRET="s123456", DRY_RUN=False)
    client = DeltaExchangeClient(settings=settings, transport=httpx.MockTransport(handler))
    try:
        prod = await client.get_product("BTCUSD")
        assert prod["symbol"] == "BTCUSD"
        assert attempts["get"] == 2

        with pytest.raises(DeltaAPIError):
            await client.place_order({"product_id": 27, "size": 1, "side": "buy", "order_type": "market_order"})
        assert attempts["post"] == 1
    finally:
        await client.close()


def test_mark_price_shock_scales_high_and_low_consistently() -> None:
    base = build_market_snapshot(TICKER, PRODUCT, ORDERBOOK_DEEP)
    shocked = build_market_snapshot(
        TICKER,
        PRODUCT,
        ORDERBOOK_DEEP,
        scenario=MarketScenarioOverride(mark_price_shock_pct=-20.0),
    )
    assert shocked.intraday_range_pct == pytest.approx(base.intraday_range_pct, abs=0.05)


@pytest.mark.asyncio
async def test_lowercase_tif_and_signed_hedge_preview() -> None:
    settings = Settings(DELTA_API_KEY="demo_key_1234", DELTA_API_SECRET="demo_sec_5678", DRY_RUN=True)
    client = DeltaExchangeClient(settings=settings)
    try:
        scenario = MarketScenarioOverride(volatility_shock_pct=250.0, funding_rate_override_pct=0.09)
        snap = build_market_snapshot(TICKER, PRODUCT, ORDERBOOK_WIDE_SPREAD, scenario=scenario)
        req = EvaluateRequest(
            symbol="BTCUSD",
            side=OrderSide.BUY,
            size=80,
            leverage=6.0,
            account_equity_usd=5000.0,
            max_risk_pct=4.0,
            max_slippage_bps=30.0,
            scenario_override=scenario,
        )
        res = await evaluate_trade(req, snap, settings, client)
        assert res.decision == DecisionType.HEDGE
        assert res.delta_order_payload.primary_order is not None
        assert res.delta_order_payload.primary_order.time_in_force == "ioc"
        assert res.delta_order_payload.hedge_order is not None
        assert res.delta_order_payload.hedge_order.time_in_force == "ioc"
        assert res.delta_order_payload.hedge_signed_headers_preview is not None
        assert res.delta_order_payload.hedge_signed_headers_preview.signed is True
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_execution_optimizer_post_only_and_iceberg_slicing() -> None:
    settings = Settings(DELTA_API_KEY="k123456", DELTA_API_SECRET="s123456", DRY_RUN=True)
    client = DeltaExchangeClient(settings=settings)
    try:
        # 1. Wide spread -> POST_ONLY_MAKER with strictly non-crossing tick-rounded price
        wide_snap = build_market_snapshot(TICKER, PRODUCT, ORDERBOOK_WIDE_SPREAD)
        req_small = EvaluateRequest(symbol="BTCUSD", side=OrderSide.BUY, size=10, leverage=5.0, account_equity_usd=5000.0)
        eval_small = await evaluate_trade(req_small, wide_snap, settings, client)
        plan_maker = build_execution_plan(req_small, eval_small, settings, client, prefer_maker=True)
        assert plan_maker.strategy == ExecutionStrategy.POST_ONLY_MAKER
        assert len(plan_maker.slices) == 1
        s0 = plan_maker.slices[0]
        assert s0.post_only is True
        assert s0.time_in_force == "gtc"
        assert float(s0.target_price) < wide_snap.best_ask
        assert plan_maker.net_execution_savings_usd > 0

        # 2. Thin top-of-book & large size (300 / 730 = 41% of visible asks, crosses cliff) -> ICEBERG_MAKER / TWAP_SLICE
        deep_snap = build_market_snapshot(TICKER, PRODUCT, ORDERBOOK_DEEP)
        req_large = EvaluateRequest(
            symbol="BTCUSD",
            side=OrderSide.BUY,
            size=300,
            leverage=5.0,
            account_equity_usd=30000.0,
            max_risk_pct=15.0,
            max_slippage_bps=30.0,
        )
        eval_large = await evaluate_trade(req_large, deep_snap, settings, client)
        plan_ice = build_execution_plan(req_large, eval_large, settings, client, max_slices=5, prefer_maker=True)
        assert plan_ice.strategy == ExecutionStrategy.ICEBERG_MAKER
        assert len(plan_ice.slices) >= 2
        assert sum(s.size for s in plan_ice.slices) == plan_ice.planned_size
        assert all(s.post_only and s.time_in_force == "gtc" for s in plan_ice.slices)

        plan_twap = build_execution_plan(req_large, eval_large, settings, client, max_slices=5, prefer_maker=False)
        assert plan_twap.strategy == ExecutionStrategy.TWAP_SLICE
        assert len(plan_twap.slices) >= 2
        assert sum(s.size for s in plan_twap.slices) == plan_twap.planned_size
        assert all((not s.post_only) and s.time_in_force == "ioc" for s in plan_twap.slices)

        assert compute_orderbook_imbalance(deep_snap) > 0.0
        assert compute_basis_divergence_bps(deep_snap) > 30.0
        assert compute_liquidity_cliff_bps(deep_snap.top_asks, 45000.0, OrderSide.BUY) is not None
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_background_monitor_alerts_isolation_and_guarded_execution() -> None:
    captured_orders: list[dict[str, Any]] = []
    risky_ticker = dict(TICKER)
    risky_ticker["funding_rate"] = "0.08"  # extreme funding spike
    risky_ticker["spot_price"] = "44000.0"  # big basis divergence

    positions = [
        {"product_symbol": "BTCUSD", "size": 50, "entry_price": "45000", "liquidation_price": "43900"}
    ]

    settings_dry = Settings(
        DELTA_API_KEY="k123456",
        DELTA_API_SECRET="s123456",
        DRY_RUN=True,
        MONITOR_DEFAULT_SYMBOLS="BTCUSD,BADSYM",
    )
    client = DeltaExchangeClient(
        settings=settings_dry,
        transport=_mock_delta_transport(
            orderbook=ORDERBOOK_WIDE_SPREAD,
            ticker=risky_ticker,
            positions=positions,
            order_capture=captured_orders,
        ),
    )
    monitor = BackgroundDeltaHandler(settings=settings_dry, delta_client=client)
    try:
        status = await monitor.poll_once()
        assert status.poll_count == 1
        assert status.positions_count == 1
        kinds = {a.kind for a in status.active_alerts}
        assert "feed_error" in kinds
        assert "basis_divergence" in kinds
        assert "funding_pressure" in kinds
        assert "liquidation_proximity" in kinds

        # Start / stop lifecycle cleanly terminates background task
        monitor.start(interval_seconds=60.0)
        assert monitor.is_running is True
        await monitor.stop()
        assert monitor.is_running is False

        # Guarded execution strictly blocked by server DRY_RUN=true even with confirmed=True
        exec_res = await monitor.execute_plan_slice(
            ExecutePlanRequest(
                trade=EvaluateRequest(symbol="BTCUSD", size=10, leverage=5.0, account_equity_usd=5000.0),
                confirmed=True,
                dry_run=False,
            )
        )
        assert exec_res.executed is False
        assert exec_res.dry_run is True
        assert len(captured_orders) == 0
    finally:
        await monitor.stop()
        await client.close()

    # Now verify execution proceeds only when server DRY_RUN=false AND confirmed=true AND req.dry_run=false
    settings_live = Settings(DELTA_API_KEY="k123456", DELTA_API_SECRET="s123456", DRY_RUN=False)
    live_client = DeltaExchangeClient(
        settings=settings_live,
        transport=_mock_delta_transport(orderbook=ORDERBOOK_WIDE_SPREAD, order_capture=captured_orders),
    )
    live_monitor = BackgroundDeltaHandler(settings=settings_live, delta_client=live_client)
    try:
        unconfirmed = await live_monitor.execute_plan_slice(
            ExecutePlanRequest(
                trade=EvaluateRequest(symbol="BTCUSD", size=10, leverage=5.0, account_equity_usd=5000.0),
                confirmed=False,
                dry_run=False,
            )
        )
        assert unconfirmed.executed is False
        assert len(captured_orders) == 0

        confirmed = await live_monitor.execute_plan_slice(
            ExecutePlanRequest(
                trade=EvaluateRequest(symbol="BTCUSD", size=10, leverage=5.0, account_equity_usd=5000.0),
                confirmed=True,
                dry_run=False,
            )
        )
        assert confirmed.executed is True
        assert len(captured_orders) == 1
        assert captured_orders[0]["time_in_force"] == "gtc"
        assert captured_orders[0]["post_only"] is True
    finally:
        await live_client.close()


@pytest.mark.asyncio
async def test_copilot_local_and_llm_tool_calling_and_fallback() -> None:
    settings_local = Settings(DRY_RUN=True, LLM_API_KEY="")
    delta_client = DeltaExchangeClient(settings=settings_local, transport=_mock_delta_transport(orderbook=ORDERBOOK_WIDE_SPREAD))
    monitor = BackgroundDeltaHandler(settings=settings_local, delta_client=delta_client)
    try:
        # Local copilot: trade optimization intent with gerund ("buying 120")
        resp = await chat_with_copilot(
            CopilotChatRequest(message="Optimize slippage for buying 120 BTCUSD at 5x"),
            settings=settings_local,
            delta_client=delta_client,
            monitor=monitor,
        )
        assert resp.provider == "local_copilot"
        assert resp.execution_plan is not None
        assert resp.evaluation is not None
        assert resp.suggested_trade is not None
        assert resp.suggested_trade.size == 120
        assert len(resp.tool_traces) == 1
        assert resp.tool_traces[0].tool_name == "evaluate_and_optimize_trade"

        # Local copilot: stress-test parser handles "thin book 80%" and "vol spike 150%"
        stress_resp = await chat_with_copilot(
            CopilotChatRequest(message="Stress-test thin book 80% and vol spike 150%"),
            settings=settings_local,
            delta_client=delta_client,
            monitor=monitor,
        )
        assert stress_resp.suggested_trade is not None
        assert stress_resp.suggested_trade.scenario_override is not None
        assert stress_resp.suggested_trade.scenario_override.liquidity_haircut_pct == 80.0
        assert stress_resp.suggested_trade.scenario_override.volatility_shock_pct == 150.0

        # Local copilot: status query does not accidentally invoke manage_monitor
        status_resp = await chat_with_copilot(
            CopilotChatRequest(message="Check monitor alerts and positions"),
            settings=settings_local,
            delta_client=delta_client,
            monitor=monitor,
        )
        assert [t.tool_name for t in status_resp.tool_traces] == ["get_monitor_and_positions"]

        # Local copilot: watch symbol intent
        watch_resp = await chat_with_copilot(
            CopilotChatRequest(message="watch SOLUSD"),
            settings=settings_local,
            delta_client=delta_client,
            monitor=monitor,
        )
        assert "SOLUSD" in monitor.watched_symbols
        assert any(t.tool_name == "manage_monitor" for t in watch_resp.tool_traces)

        # LLM tool-calling loop with mocked OpenAI-compatible server
        llm_calls = {"count": 0}

        def llm_handler(request: httpx.Request) -> httpx.Response:
            llm_calls["count"] += 1
            if llm_calls["count"] == 1:
                return httpx.Response(
                    200,
                    json={
                        "choices": [
                            {
                                "message": {
                                    "role": "assistant",
                                    "content": None,
                                    "tool_calls": [
                                        {
                                            "id": "call_1",
                                            "type": "function",
                                            "function": {
                                                "name": "get_live_market",
                                                "arguments": json.dumps({"symbol": "BTCUSD"}),
                                            },
                                        }
                                    ],
                                }
                            }
                        ]
                    },
                )
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "BTCUSD mark is $45,000 with +33.4 bps basis divergence.",
                            }
                        }
                    ]
                },
            )

        settings_llm = Settings(DRY_RUN=True, LLM_API_KEY="sk-test-123", LLM_MODEL="test-model")
        llm_resp = await chat_with_copilot(
            CopilotChatRequest(message="How is BTCUSD looking right now?"),
            settings=settings_llm,
            delta_client=delta_client,
            monitor=monitor,
            transport=httpx.MockTransport(llm_handler),
        )
        assert llm_resp.provider == "openai_compat"
        assert llm_resp.model == "test-model"
        assert llm_resp.routing_tier in ("fast", "reasoning")
        assert llm_resp.latency_ms is not None
        assert "45,000" in llm_resp.reply
        assert len(llm_resp.tool_traces) == 1
        assert llm_resp.tool_traces[0].tool_name == "get_live_market"

        # LLM error falls back gracefully to local copilot
        def failing_llm(_: httpx.Request) -> httpx.Response:
            return httpx.Response(500, json={"error": "upstream down"})

        fallback_resp = await chat_with_copilot(
            CopilotChatRequest(message="check status and alerts"),
            settings=settings_llm,
            delta_client=delta_client,
            monitor=monitor,
            transport=httpx.MockTransport(failing_llm),
        )
        assert fallback_resp.provider == "local_copilot"
        assert fallback_resp.note is not None
    finally:
        await delta_client.close()


def test_new_fastapi_routes_end_to_end_with_mocks() -> None:
    with TestClient(app) as tc:
        mock_client = DeltaExchangeClient(
            settings=Settings(DRY_RUN=True),
            transport=_mock_delta_transport(orderbook=ORDERBOOK_WIDE_SPREAD),
        )
        app.state.delta_client = mock_client
        app.state.monitor = BackgroundDeltaHandler(settings=Settings(DRY_RUN=True), delta_client=mock_client)

        h = tc.get("/health")
        assert h.status_code == 200
        assert h.json()["copilot_mode"] == "local_copilot"
        assert h.json()["monitor_running"] is False

        bad = tc.get("/api/market/BADSYM")
        assert bad.status_code == 404

        plan_resp = tc.post(
            "/api/execution-plan",
            json={"trade": {"symbol": "BTCUSD", "side": "buy", "size": 25, "leverage": 5, "account_equity_usd": 5000}},
        )
        assert plan_resp.status_code == 200
        plan = plan_resp.json()["execution_plan"]
        assert plan["dry_run"] is True
        assert plan["strategy"] == "POST_ONLY_MAKER"
        assert plan["slices"][0]["time_in_force"] == "gtc"

        exec_resp = tc.post(
            "/api/execution-plan/execute",
            json={"trade": {"symbol": "BTCUSD", "side": "buy", "size": 25, "leverage": 5, "account_equity_usd": 5000}, "confirmed": True, "dry_run": False},
        )
        assert exec_resp.status_code == 200
        assert exec_resp.json()["executed"] is False
        assert exec_resp.json()["dry_run"] is True

        poll_resp = tc.post("/api/monitor/poll")
        assert poll_resp.status_code == 200
        assert poll_resp.json()["poll_count"] == 1

        watch_add = tc.post("/api/monitor/watch", json={"symbol": "SOLUSD", "action": "add"})
        assert watch_add.status_code == 200
        assert "SOLUSD" in watch_add.json()["watched_symbols"]

        chat_resp = tc.post(
            "/api/copilot/chat",
            json={"message": "Optimize slippage for buying 20 BTCUSD at 5x"},
        )
        assert chat_resp.status_code == 200
        chat_body = chat_resp.json()
        assert chat_body["provider"] == "local_copilot"
        assert chat_body["execution_plan"]["strategy"] == "POST_ONLY_MAKER"
        assert len(chat_body["tool_traces"]) >= 1

        ai_status = tc.get("/api/ai/status")
        assert ai_status.status_code == 200
        assert "routes" in ai_status.json()


@pytest.mark.asyncio
async def test_ai_router_tier_classification_sarvam_header_and_failover() -> None:
    assert classify_routing_tier("BTC price?") == "fast"
    assert classify_routing_tier("Check alerts and positions") == "fast"
    assert classify_routing_tier("Optimize slippage for buying 120 BTCUSD at 5x") == "reasoning"
    assert classify_routing_tier("Stress-test thin book 80%") == "reasoning"

    seen_calls: list[tuple[str, str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        model = body["model"]
        auth_header = "api-subscription-key" if "api-subscription-key" in request.headers else "Authorization"
        seen_calls.append((str(request.url), auth_header, model))
        # Simulate primary fast model returning 429 -> automatic failover to gemma4
        if model == "sarvam-105b-conversations":
            return httpx.Response(429, json={"error": "rate_limited"})
        if model == "sarvam-105b":
            return httpx.Response(
                200,
                json={"choices": [{"message": {"role": "assistant", "content": "Deep analysis ready."}}]},
            )
        return httpx.Response(
            200,
            json={"choices": [{"message": {"role": "assistant", "content": "Fast failover OK"}}]},
        )

    settings = Settings(
        _env_file=None,
        SARVAM_API_KEY="sarvam_test_key",
        GROQ_API_KEY="groq_test_key",
        AI_AUTO_ROUTING=True,
    )
    router = AIRouter(settings=settings, transport=httpx.MockTransport(handler))
    try:
        fast_res = await router.complete(
            messages=[{"role": "user", "content": "status"}],
            tier="fast",
        )
        assert fast_res.provider in ("sarvam", "groq")
        assert fast_res.failover_used is True
        assert fast_res.content == "Fast failover OK"
        assert seen_calls[0][1] == "api-subscription-key"
        assert seen_calls[0][2] == "sarvam-105b-conversations"

        # Subsequent fast call skips cooling sarvam-105b-conversations immediately!
        seen_calls.clear()
        fast_res2 = await router.complete(
            messages=[{"role": "user", "content": "status"}],
            tier="fast",
        )
        assert fast_res2.failover_used is False
        assert seen_calls[0][2] != "sarvam-105b-conversations"

        # Reasoning tier picks fast non-thinking gemma4 directly (thinking sarvam-105b is fallback)
        seen_calls.clear()
        deep_res = await router.complete(
            messages=[{"role": "user", "content": "optimize slippage"}],
            tier="reasoning",
        )
        assert deep_res.model == "gemma4"
        assert deep_res.content == "Fast failover OK"

        # Non-blocking /api/ai/explain falls back cleanly when no key is set
        status = router.get_status()
        assert status["auto_routing_enabled"] is True
        assert "sarvam" in status["providers_configured"]
        assert "groq" in status["providers_configured"]
        assert "sarvam_test_key" not in json.dumps(status)
    finally:
        await router.close()
