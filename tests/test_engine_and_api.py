"""Unit and integration tests for DeltaGuard backend."""

from __future__ import annotations

import hashlib
import hmac
import json
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from config import Settings
from delta_client import DeltaExchangeClient, generate_hmac_signature, serialize_payload
from main import app
from model_engine import build_market_snapshot, evaluate_trade, walk_orderbook
from schemas import DecisionType, EvaluateRequest, MarketScenarioOverride, OrderSide, OrderType


SAMPLE_TICKER = {
    "product_id": 27,
    "symbol": "BTCUSD",
    "contract_type": "perpetual_futures",
    "description": "Bitcoin Perpetual",
    "close": 45000.0,
    "mark_price": "45000.0",
    "spot_price": "45010.0",
    "high": 45600.0,
    "low": 44200.0,
    "funding_rate": "0.01",
    "contract_value": "0.001",
    "tick_size": "0.5",
    "leverage": 200,
    "oi_value_usd": "40000000",
    "turnover_usd": 1500000000.0,
    "quotes": {
        "best_bid": "44999.5",
        "best_ask": "45000.5",
        "mark_iv": "-0.5",
    },
    "greeks": None,
}

SAMPLE_PRODUCT = {
    "id": 27,
    "symbol": "BTCUSD",
    "contract_type": "perpetual_futures",
    "description": "Bitcoin Perpetual",
    "contract_value": "0.001",
    "tick_size": "0.5",
    "initial_margin": "0.5",
    "maintenance_margin": "0.25",
    "default_leverage": "200.0",
    "annualized_funding": "10.95",
}

SAMPLE_ORDERBOOK = {
    "symbol": "BTCUSD",
    "buy": [
        {"price": "44999.5", "size": 200, "depth": "200"},
        {"price": "44990.0", "size": 300, "depth": "500"},
        {"price": "44950.0", "size": 500, "depth": "1000"},
    ],
    "sell": [
        {"price": "45000.5", "size": 200, "depth": "200"},
        {"price": "45010.0", "size": 300, "depth": "500"},
        {"price": "45080.0", "size": 500, "depth": "1000"},
    ],
}


def test_hmac_sha256_signature_matches_delta_spec() -> None:
    payload = serialize_payload({"product_id": 27, "size": 5, "side": "buy", "order_type": "market_order"})
    ts = "1730000000"
    sig, returned_ts = generate_hmac_signature(
        method="POST",
        path="/v2/orders",
        query_string="",
        payload=payload,
        api_secret="test_secret_123",
        timestamp=ts,
    )
    expected_msg = f"POST{ts}/v2/orders{payload}".encode("utf-8")
    expected_sig = hmac.new(b"test_secret_123", expected_msg, hashlib.sha256).hexdigest()
    assert returned_ts == ts
    assert sig == expected_sig


def test_build_snapshot_and_walk_orderbook() -> None:
    snap = build_market_snapshot(SAMPLE_TICKER, SAMPLE_PRODUCT, SAMPLE_ORDERBOOK)
    assert snap.symbol == "BTCUSD"
    assert snap.spread_bps > 0
    assert snap.mark_iv is None  # perp placeholder negative IV should be ignored

    fill, slip_bps, exhausted, fillable = walk_orderbook(
        levels=snap.top_asks,
        size=100,
        mid_price=45000.0,
        side=OrderSide.BUY,
        order_type=OrderType.MARKET,
        limit_price=None,
    )
    assert fill == 45000.5
    assert slip_bps < 1.0
    assert exhausted is False
    assert fillable == 1000


@pytest.mark.asyncio
async def test_decision_place_and_dry_run_signed_preview() -> None:
    settings = Settings(
        DELTA_API_KEY="demo_key_123456",
        DELTA_API_SECRET="demo_secret_xyz",
        DRY_RUN=True,
    )
    client = DeltaExchangeClient(settings=settings)
    try:
        snap = build_market_snapshot(SAMPLE_TICKER, SAMPLE_PRODUCT, SAMPLE_ORDERBOOK)
        req = EvaluateRequest(
            symbol="BTCUSD",
            side=OrderSide.BUY,
            size=20,  # ~$900 notional
            leverage=5.0,
            account_equity_usd=5000.0,
            max_risk_pct=5.0,
            max_slippage_bps=15.0,
        )
        res = await evaluate_trade(req, snap, settings, client)
        assert res.decision == DecisionType.PLACE
        assert res.delta_order_payload.dry_run is True
        assert res.delta_order_payload.executed is False
        assert res.delta_order_payload.raw_v2_orders_json is not None
        assert res.delta_order_payload.raw_v2_orders_json["size"] == 20
        assert res.delta_order_payload.signed_headers_preview is not None
        assert res.delta_order_payload.signed_headers_preview.signed is True
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_decision_resize_when_size_exceeds_var_and_slippage() -> None:
    settings = Settings(DRY_RUN=True)
    client = DeltaExchangeClient(settings=settings)
    try:
        snap = build_market_snapshot(SAMPLE_TICKER, SAMPLE_PRODUCT, SAMPLE_ORDERBOOK)
        req = EvaluateRequest(
            symbol="BTCUSD",
            side=OrderSide.BUY,
            size=400,  # ~$18,000 notional -> breaches VaR & L2 slippage
            leverage=10.0,
            account_equity_usd=3000.0,
            max_risk_pct=3.0,
            max_slippage_bps=2.0,
        )
        res = await evaluate_trade(req, snap, settings, client)
        assert res.decision == DecisionType.RESIZE
        assert 1 <= res.detected_signal.recommended_size_contracts < 400
        assert res.delta_value_metrics.var_reduction_usd > 0
        assert res.delta_order_payload.raw_v2_orders_json["size"] == res.detected_signal.recommended_size_contracts
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_decision_hedge_under_volatility_and_funding_spike() -> None:
    settings = Settings(DRY_RUN=True)
    client = DeltaExchangeClient(settings=settings)
    try:
        scenario = MarketScenarioOverride(
            volatility_shock_pct=250.0,
            funding_rate_override_pct=0.09,
        )
        snap = build_market_snapshot(SAMPLE_TICKER, SAMPLE_PRODUCT, SAMPLE_ORDERBOOK, scenario=scenario)
        req = EvaluateRequest(
            symbol="BTCUSD",
            side=OrderSide.BUY,
            size=80,
            leverage=6.0,
            account_equity_usd=5000.0,
            max_risk_pct=4.0,
            max_slippage_bps=20.0,
            scenario_override=scenario,
        )
        res = await evaluate_trade(req, snap, settings, client)
        assert res.decision == DecisionType.HEDGE
        assert res.delta_order_payload.hedge_order is not None
        assert res.delta_order_payload.hedge_order.side == "sell"
        assert res.delta_value_metrics.var_reduction_usd > 0
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_decision_block_on_extreme_leverage_and_exhausted_book() -> None:
    settings = Settings(DRY_RUN=True)
    client = DeltaExchangeClient(settings=settings)
    try:
        scenario = MarketScenarioOverride(liquidity_haircut_pct=85.0, volatility_shock_pct=150.0)
        snap = build_market_snapshot(SAMPLE_TICKER, SAMPLE_PRODUCT, SAMPLE_ORDERBOOK, scenario=scenario)
        req = EvaluateRequest(
            symbol="BTCUSD",
            side=OrderSide.BUY,
            size=900,
            leverage=80.0,
            account_equity_usd=500.0,
            max_risk_pct=5.0,
            max_slippage_bps=10.0,
            scenario_override=scenario,
        )
        res = await evaluate_trade(req, snap, settings, client)
        assert res.decision == DecisionType.BLOCK
        assert res.delta_order_payload.executed is False
        assert res.delta_order_payload.primary_order is None
        assert res.delta_value_metrics.prevented_liquidation_risk_usd > 0
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_live_order_submission_when_dry_run_false() -> None:
    captured: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v2/orders" and request.method == "POST":
            captured.append(
                {
                    "headers": dict(request.headers),
                    "body": json.loads(request.content.decode("utf-8")),
                }
            )
            return httpx.Response(200, json={"success": True, "result": {"id": 999111, "state": "open"}})
        return httpx.Response(404, json={"success": False})

    settings = Settings(
        DELTA_API_KEY="live_key_1234",
        DELTA_API_SECRET="live_secret_5678",
        DRY_RUN=False,
    )
    client = DeltaExchangeClient(settings=settings, transport=httpx.MockTransport(handler))
    try:
        snap = build_market_snapshot(SAMPLE_TICKER, SAMPLE_PRODUCT, SAMPLE_ORDERBOOK)
        req = EvaluateRequest(symbol="BTCUSD", side=OrderSide.BUY, size=10, leverage=5.0, account_equity_usd=5000.0)
        res = await evaluate_trade(req, snap, settings, client)
        assert res.decision == DecisionType.PLACE
        assert res.delta_order_payload.executed is True
        assert res.delta_order_payload.exchange_response == {"id": 999111, "state": "open"}
        assert len(captured) == 1
        assert "signature" in captured[0]["headers"]
        assert captured[0]["body"]["product_id"] == 27
    finally:
        await client.close()


def test_fastapi_endpoints_with_mock_delta_transport() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v2/tickers/BTCUSD":
            return httpx.Response(200, json={"success": True, "result": SAMPLE_TICKER})
        if request.url.path == "/v2/products/BTCUSD":
            return httpx.Response(200, json={"success": True, "result": SAMPLE_PRODUCT})
        if request.url.path == "/v2/l2orderbook/BTCUSD":
            return httpx.Response(200, json={"success": True, "result": SAMPLE_ORDERBOOK})
        return httpx.Response(404, json={"success": False, "error": {"message": "not found"}})

    with TestClient(app) as test_client:
        app.state.delta_client = DeltaExchangeClient(
            settings=Settings(DRY_RUN=True),
            transport=httpx.MockTransport(handler),
        )

        health_resp = test_client.get("/health")
        assert health_resp.status_code == 200
        assert health_resp.json()["status"] == "ok"

        mkt_resp = test_client.get("/api/market/BTCUSD")
        assert mkt_resp.status_code == 200
        assert mkt_resp.json()["market_snapshot"]["symbol"] == "BTCUSD"

        eval_resp = test_client.post(
            "/api/evaluate",
            json={"symbol": "BTCUSD", "side": "buy", "size": 25, "leverage": 5, "account_equity_usd": 5000},
        )
        assert eval_resp.status_code == 200
        body = eval_resp.json()
        for key in (
            "market_snapshot",
            "detected_signal",
            "decision",
            "explanation",
            "delta_order_payload",
            "delta_value_metrics",
        ):
            assert key in body
        assert body["decision"] in ("PLACE", "RESIZE", "HEDGE", "BLOCK")
