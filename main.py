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

from config import Settings, get_settings
from delta_client import DeltaAPIError, DeltaExchangeClient
from model_engine import _to_float, build_market_snapshot, evaluate_trade
from schemas import (
    EvaluateRequest,
    EvaluationResponse,
    HealthResponse,
    MarketEndpointResponse,
    ProductSummary,
)

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage shared DeltaExchangeClient lifecycle across FastAPI startup/shutdown."""
    settings = get_settings()
    client = DeltaExchangeClient(settings=settings)
    app.state.delta_client = client
    try:
        yield
    finally:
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
async def health_check(settings: Settings = Depends(get_settings)) -> HealthResponse:
    """Report service health and active Delta Exchange / DRY_RUN configuration."""
    return HealthResponse(
        status="ok",
        delta_base_url=settings.delta_base_url,
        dry_run=settings.dry_run,
        delta_credentials_configured=settings.has_delta_credentials,
        llm_configured=settings.has_llm_credentials,
        timestamp=datetime.now(timezone.utc),
    )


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
    )
