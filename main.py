"""FastAPI application entrypoint for DeltaGuard Pre-Trade Risk & Volatility Guard."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from fastapi import Depends, FastAPI, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from ai_copilot import chat_with_copilot
from ai_router import AIRouter
from background_handler import BackgroundDeltaHandler
from config import Settings, get_settings
from delta_client import DeltaAPIError, DeltaExchangeClient
from execution_optimizer import generate_plan_for_trade
from model_engine import _to_float, build_market_snapshot, evaluate_trade
from telegram_notifier import TelegramNotifier
from schemas import (
    BackgroundMonitorStatus,
    CopilotChatRequest,
    CopilotChatResponse,
    EvaluateRequest,
    EvaluationResponse,
    ExecutePlanRequest,
    ExecutePlanResponse,
    ExecutionPlanRequest,
    ExecutionPlanResponse,
    ExplainBriefRequest,
    ExplainBriefResponse,
    HealthResponse,
    MarketEndpointResponse,
    MonitorStartRequest,
    MonitorWatchRequest,
    ProductSummary,
    TelegramConfigRequest,
    TelegramSendResponse,
    TelegramStatusResponse,
    TelegramTestRequest,
    TelegramTradeAlertRequest,
)

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage shared DeltaExchangeClient, AIRouter, TelegramNotifier, and monitor lifecycle."""
    settings = get_settings()
    client = DeltaExchangeClient(settings=settings)
    ai_router = AIRouter(settings=settings)
    telegram_notifier = TelegramNotifier(settings=settings)
    monitor = BackgroundDeltaHandler(
        settings=settings,
        delta_client=client,
        telegram_notifier=telegram_notifier,
    )
    app.state.delta_client = client
    app.state.ai_router = ai_router
    app.state.telegram_notifier = telegram_notifier
    app.state.monitor = monitor
    if settings.background_monitor_enabled:
        monitor.start()
    try:
        yield
    finally:
        await monitor.stop()
        await telegram_notifier.close()
        await ai_router.close()
        await client.close()


app = FastAPI(
    title="DeltaGuard — Pre-Trade Risk & Volatility Guard",
    description=(
        "Production-ready FastAPI quantitative risk engine integrated with Delta Exchange REST APIs. "
        "Evaluates live L2 orderbook liquidity, volatility/VaR, funding, and liquidation buffers to "
        "PLACE, RESIZE, HEDGE, or BLOCK orders."
    ),
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


def get_delta_client(request: Request) -> DeltaExchangeClient:
    """Dependency providing the active DeltaExchangeClient."""
    return request.app.state.delta_client


def get_monitor(request: Request) -> BackgroundDeltaHandler:
    """Dependency providing the active BackgroundDeltaHandler."""
    return request.app.state.monitor


def get_ai_router(request: Request) -> Optional[AIRouter]:
    """Dependency providing the shared connection-pooled AIRouter."""
    return getattr(request.app.state, "ai_router", None)


def get_telegram_notifier(request: Request) -> TelegramNotifier:
    """Dependency providing the shared TelegramNotifier."""
    return request.app.state.telegram_notifier


@app.exception_handler(DeltaAPIError)
async def delta_api_error_handler(_: Request, exc: DeltaAPIError) -> JSONResponse:
    """Translate Delta Exchange errors into structured HTTP JSON responses."""
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": exc.message,
            "details": exc.details,
        },
    )


@app.get("/", include_in_schema=False)
async def serve_dashboard() -> FileResponse:
    """Serve the interactive DeltaGuard web dashboard."""
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health", response_model=HealthResponse, tags=["System"])
async def health_check(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> HealthResponse:
    """Report service health and active Delta Exchange / Copilot / Monitor configuration."""
    monitor: Optional[BackgroundDeltaHandler] = getattr(request.app.state, "monitor", None)
    return HealthResponse(
        status="ok",
        delta_base_url=settings.delta_base_url,
        dry_run=settings.dry_run,
        delta_credentials_configured=settings.has_delta_credentials,
        llm_configured=settings.has_llm_credentials,
        copilot_mode="llm" if settings.has_llm_credentials else "local_copilot",
        ai_providers=settings.configured_ai_providers,
        auto_routing=settings.ai_auto_routing,
        monitor_running=bool(monitor and monitor.is_running),
        telegram_configured=bool(settings.has_telegram_credentials),
        timestamp=datetime.now(timezone.utc),
    )


@app.get("/api/ai/status", tags=["AI Copilot"])
async def ai_router_status(
    settings: Settings = Depends(get_settings),
    ai_router: Optional[AIRouter] = Depends(get_ai_router),
) -> dict[str, Any]:
    """Return active AI provider auto-routing table, latencies, and cooldown health (no secrets)."""
    if ai_router is not None:
        return ai_router.get_status()
    temp_router = AIRouter(settings=settings)
    try:
        return temp_router.get_status()
    finally:
        await temp_router.close()


@app.get("/api/products", response_model=list[ProductSummary], tags=["Market Data"])
async def list_products(
    contract_types: str = Query(default="perpetual_futures", description="Comma-separated Delta contract types."),
    search: Optional[str] = Query(default=None, description="Optional symbol or description filter."),
    limit: int = Query(default=40, ge=1, le=200),
    delta_client: DeltaExchangeClient = Depends(get_delta_client),
) -> list[ProductSummary]:
    """Return live tradable contracts sorted by 24h USD turnover."""
    tickers = await delta_client.get_tickers(contract_types=contract_types)
    query = (search or "").strip().lower()

    summaries: list[ProductSummary] = []
    for item in tickers:
        symbol = str(item.get("symbol") or "")
        desc = str(item.get("description") or "")
        if query and query not in symbol.lower() and query not in desc.lower():
            continue
        quotes = item.get("quotes") if isinstance(item.get("quotes"), dict) else {}
        contract_type = str(item.get("contract_type") or "")
        raw_mark_iv = _to_float(quotes.get("mark_iv"), 0.0)
        mark_iv = raw_mark_iv if ("option" in contract_type.lower() and raw_mark_iv > 0) else None
        summaries.append(
            ProductSummary(
                product_id=int(item.get("product_id") or 0),
                symbol=symbol,
                description=desc,
                contract_type=contract_type,
                mark_price=_to_float(item.get("mark_price") or item.get("close")),
                spot_price=_to_float(item.get("spot_price")),
                turnover_usd=_to_float(item.get("turnover_usd") or item.get("turnover")),
                funding_rate_8h_pct=_to_float(item.get("funding_rate")),
                mark_iv=mark_iv,
            )
        )

    summaries.sort(key=lambda x: x.turnover_usd, reverse=True)
    return summaries[:limit]


@app.get("/api/market/{symbol}", response_model=MarketEndpointResponse, tags=["Market Data"])
async def get_live_market(
    symbol: str,
    delta_client: DeltaExchangeClient = Depends(get_delta_client),
) -> MarketEndpointResponse:
    """Fetch live ticker, product specs, and L2 orderbook depth from Delta Exchange."""
    clean_symbol = symbol.strip().upper()
    ticker, product, orderbook = await asyncio.gather(
        delta_client.get_ticker(clean_symbol),
        delta_client.get_product(clean_symbol),
        delta_client.get_l2_orderbook(clean_symbol),
    )
    snapshot = build_market_snapshot(ticker=ticker, product=product, orderbook=orderbook)
    return MarketEndpointResponse(
        market_snapshot=snapshot,
        source_url=f"{delta_client.base_url}/v2/tickers/{clean_symbol}",
    )


@app.get("/api/positions", tags=["Account"])
async def get_open_positions(
    settings: Settings = Depends(get_settings),
    delta_client: DeltaExchangeClient = Depends(get_delta_client),
) -> dict[str, Any]:
    """Fetch authenticated margined positions when API credentials are configured."""
    if not settings.has_delta_credentials:
        return {
            "configured": False,
            "positions": [],
            "note": "DELTA_API_KEY and DELTA_API_SECRET are not set; public live market mode active.",
        }
    positions = await delta_client.get_margined_positions()
    return {
        "configured": True,
        "count": len(positions),
        "positions": positions,
    }


@app.post("/api/evaluate", response_model=EvaluationResponse, tags=["Risk Engine"])
async def evaluate_pre_trade_risk(
    payload: EvaluateRequest,
    settings: Settings = Depends(get_settings),
    delta_client: DeltaExchangeClient = Depends(get_delta_client),
    ai_router: Optional[AIRouter] = Depends(get_ai_router),
) -> EvaluationResponse:
    """Evaluate an order against live Delta Exchange market data and decide PLACE/RESIZE/HEDGE/BLOCK."""
    ticker, product, orderbook = await asyncio.gather(
        delta_client.get_ticker(payload.symbol),
        delta_client.get_product(payload.symbol),
        delta_client.get_l2_orderbook(payload.symbol),
    )
    snapshot = build_market_snapshot(
        ticker=ticker,
        product=product,
        orderbook=orderbook,
        scenario=payload.scenario_override,
    )
    return await evaluate_trade(
        request=payload,
        snapshot=snapshot,
        settings=settings,
        delta_client=delta_client,
        ai_router=ai_router,
    )


@app.post("/api/execution-plan", response_model=ExecutionPlanResponse, tags=["Execution Optimizer"])
async def create_execution_plan(
    payload: ExecutionPlanRequest,
    settings: Settings = Depends(get_settings),
    delta_client: DeltaExchangeClient = Depends(get_delta_client),
    ai_router: Optional[AIRouter] = Depends(get_ai_router),
) -> ExecutionPlanResponse:
    """Build a slippage-minimizing execution plan (post-only maker, TWAP, iceberg) on live L2 depth."""
    trade = payload.trade
    ticker, product, orderbook = await asyncio.gather(
        delta_client.get_ticker(trade.symbol),
        delta_client.get_product(trade.symbol),
        delta_client.get_l2_orderbook(trade.symbol),
    )
    snapshot = build_market_snapshot(
        ticker=ticker,
        product=product,
        orderbook=orderbook,
        scenario=trade.scenario_override,
    )
    evaluation, plan = await generate_plan_for_trade(
        request=trade,
        snapshot=snapshot,
        settings=settings,
        delta_client=delta_client,
        max_slices=payload.max_slices,
        slice_interval_seconds=payload.slice_interval_seconds,
        maker_fee_bps=payload.maker_fee_bps,
        taker_fee_bps=payload.taker_fee_bps,
        prefer_maker=payload.prefer_maker,
        ai_router=ai_router,
    )
    return ExecutionPlanResponse(evaluation=evaluation, execution_plan=plan)


@app.post("/api/execution-plan/execute", response_model=ExecutePlanResponse, tags=["Execution Optimizer"])
async def execute_planned_slice(
    payload: ExecutePlanRequest,
    monitor: BackgroundDeltaHandler = Depends(get_monitor),
) -> ExecutePlanResponse:
    """Guarded slice execution: stays strictly dry-run unless server DRY_RUN=false and confirmed=true."""
    return await monitor.execute_plan_slice(payload)


@app.get("/api/monitor/status", response_model=BackgroundMonitorStatus, tags=["Background Handler"])
async def monitor_status(
    monitor: BackgroundDeltaHandler = Depends(get_monitor),
) -> BackgroundMonitorStatus:
    """Return live telemetry, market microstructure health, and anomaly alerts from the background handler."""
    return monitor.get_status()


@app.post("/api/monitor/start", response_model=BackgroundMonitorStatus, tags=["Background Handler"])
async def start_monitor(
    payload: Optional[MonitorStartRequest] = None,
    monitor: BackgroundDeltaHandler = Depends(get_monitor),
) -> BackgroundMonitorStatus:
    """Start the background Delta Exchange anomaly monitor loop."""
    return monitor.start(
        symbols=payload.symbols if payload else None,
        interval_seconds=payload.interval_seconds if payload else None,
    )


@app.post("/api/monitor/stop", response_model=BackgroundMonitorStatus, tags=["Background Handler"])
async def stop_monitor(
    monitor: BackgroundDeltaHandler = Depends(get_monitor),
) -> BackgroundMonitorStatus:
    """Stop the background Delta Exchange anomaly monitor loop."""
    return await monitor.stop()


@app.post("/api/monitor/poll", response_model=BackgroundMonitorStatus, tags=["Background Handler"])
async def poll_monitor_now(
    monitor: BackgroundDeltaHandler = Depends(get_monitor),
) -> BackgroundMonitorStatus:
    """Trigger one immediate live poll across watched symbols and authenticated positions."""
    return await monitor.poll_once()


@app.post("/api/monitor/watch", response_model=BackgroundMonitorStatus, tags=["Background Handler"])
async def watch_symbol(
    payload: MonitorWatchRequest,
    monitor: BackgroundDeltaHandler = Depends(get_monitor),
) -> BackgroundMonitorStatus:
    """Add or remove a contract symbol from the background monitor watchlist."""
    monitor.update_watchlist(payload.symbol, action=payload.action)
    if payload.action == "add":
        return await monitor.poll_once()
    return monitor.get_status()


@app.post("/api/ai/explain", response_model=ExplainBriefResponse, tags=["AI Copilot"])
async def explain_risk_brief_async(
    payload: ExplainBriefRequest,
    settings: Settings = Depends(get_settings),
    ai_router: Optional[AIRouter] = Depends(get_ai_router),
) -> ExplainBriefResponse:
    """Non-blocking endpoint to polish a deterministic risk brief on the fast AI tier."""
    if not settings.has_llm_credentials and not (ai_router and ai_router.has_routes):
        return ExplainBriefResponse(
            explanation=payload.fallback_explanation,
            provider="local_quant",
            model="deterministic",
            latency_ms=0.0,
        )
    prompt = (
        "You are a senior quantitative risk officer on a crypto derivatives desk. "
        "Write a concise 2-sentence plain-language explanation for a trader using ONLY the exact numbers below.\n\n"
        f"Decision: {payload.decision.value}\n"
        f"Symbol: {payload.symbol} ({payload.side.value.upper()} {payload.size} contracts @ {payload.leverage}x)\n"
        f"Mark Price: ${payload.mark_price:,.2f} | Daily Vol: {payload.estimated_daily_vol_pct:.2f}% | "
        f"8h Funding: {payload.funding_rate_8h_pct:+.4f}% ({payload.annualized_funding_pct:+.1f}% ann.)\n"
        f"Notional: ${payload.notional_usd:,.2f} | 95% 1d VaR: ${payload.parametric_var_95_usd:,.2f} ({payload.var_to_equity_pct:.2f}% equity)\n"
        f"Slippage: {payload.orderbook_slippage_bps:.2f} bps (limit {payload.max_slippage_bps:.1f} bps) | "
        f"Liq Distance: {payload.liquidation_distance_pct:.2f}%\n"
        f"Recommended Size: {payload.recommended_size_contracts} cts | Hedge Ratio: {payload.hedge_ratio_suggestion:.0%}\n"
        f"Triggers: {', '.join(payload.primary_triggers)}"
    )
    owns_router = ai_router is None
    router = ai_router or AIRouter(settings=settings)
    try:
        res = await router.complete(
            messages=[{"role": "user", "content": prompt}],
            tier="fast",
            temperature=0.2,
            max_tokens=180,
            max_total_seconds=4.5,
        )
        return ExplainBriefResponse(
            explanation=res.content.strip() or payload.fallback_explanation,
            provider=res.provider,
            model=res.model,
            latency_ms=res.latency_ms,
        )
    except Exception:
        return ExplainBriefResponse(
            explanation=payload.fallback_explanation,
            provider="local_quant",
            model="deterministic-fallback",
            latency_ms=None,
        )
    finally:
        if owns_router:
            await router.close()


@app.post("/api/copilot/chat", response_model=CopilotChatResponse, tags=["AI Copilot"])
async def copilot_chat(
    payload: CopilotChatRequest,
    settings: Settings = Depends(get_settings),
    delta_client: DeltaExchangeClient = Depends(get_delta_client),
    monitor: BackgroundDeltaHandler = Depends(get_monitor),
    ai_router: Optional[AIRouter] = Depends(get_ai_router),
) -> CopilotChatResponse:
    """Chat with the unified DeltaGuard AI Copilot backed by live Delta tools and fast auto-routing."""
    return await chat_with_copilot(
        request=payload,
        settings=settings,
        delta_client=delta_client,
        monitor=monitor,
        ai_router=ai_router,
    )


@app.get("/api/telegram/status", response_model=TelegramStatusResponse, tags=["Telegram Alerts"])
async def telegram_status(
    notifier: TelegramNotifier = Depends(get_telegram_notifier),
) -> TelegramStatusResponse:
    """Return safe Telegram notification status (never exposes bot token)."""
    return notifier.get_status()


@app.post("/api/telegram/config", response_model=TelegramStatusResponse, tags=["Telegram Alerts"])
async def update_telegram_config(
    payload: TelegramConfigRequest,
    notifier: TelegramNotifier = Depends(get_telegram_notifier),
) -> TelegramStatusResponse:
    """Update Telegram chat ID, minimum alert severity, or enabled toggle at runtime."""
    return notifier.update_config(
        chat_id=payload.chat_id,
        min_severity=payload.min_severity,
        enabled=payload.enabled,
    )


@app.post("/api/telegram/test", response_model=TelegramSendResponse, tags=["Telegram Alerts"])
async def test_telegram_notification(
    payload: Optional[TelegramTestRequest] = None,
    notifier: TelegramNotifier = Depends(get_telegram_notifier),
) -> TelegramSendResponse:
    """Send a test ping to verify Telegram Bot notification delivery."""
    res = await notifier.send_test_notification(chat_id=payload.chat_id if payload else None)
    return TelegramSendResponse(
        sent=res["sent"],
        reason=res["reason"],
        message_id=res["message_id"],
        status=notifier.get_status(),
    )


@app.post("/api/telegram/send-alert", response_model=TelegramSendResponse, tags=["Telegram Alerts"])
async def send_telegram_trade_alert(
    payload: TelegramTradeAlertRequest,
    notifier: TelegramNotifier = Depends(get_telegram_notifier),
) -> TelegramSendResponse:
    """Send the current pre-trade Risk Guard verdict directly to Telegram."""
    res = await notifier.send_trade_alert(
        symbol=payload.symbol,
        decision=payload.decision.value,
        risk_score=payload.risk_score,
        summary=payload.summary,
        chat_id=payload.chat_id,
    )
    return TelegramSendResponse(
        sent=res["sent"],
        reason=res["reason"],
        message_id=res["message_id"],
        status=notifier.get_status(),
    )
