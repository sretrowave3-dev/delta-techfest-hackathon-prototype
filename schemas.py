"""Pydantic schemas for DeltaGuard Pre-Trade Risk & Volatility Guard."""

from datetime import datetime
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field, field_validator


class OrderSide(str, Enum):
    BUY = "buy"
    SELL = "sell"


class OrderType(str, Enum):
    LIMIT = "limit_order"
    MARKET = "market_order"


class DecisionType(str, Enum):
    PLACE = "PLACE"
    RESIZE = "RESIZE"
    HEDGE = "HEDGE"
    BLOCK = "BLOCK"


class MarketScenarioOverride(BaseModel):
    """Optional stress-test overrides applied cleanly on top of live Delta market data."""

    volatility_shock_pct: float = Field(
        default=0.0,
        ge=-80.0,
        le=500.0,
        description="Relative shock applied to intraday volatility / IV (e.g., 150 = +150% vol spike).",
    )
    liquidity_haircut_pct: float = Field(
        default=0.0,
        ge=0.0,
        le=95.0,
        description="Percentage reduction applied to live L2 orderbook level sizes (0-95%).",
    )
    funding_rate_override_pct: Optional[float] = Field(
        default=None,
        ge=-5.0,
        le=5.0,
        description="Optional override for 8h funding rate in % (e.g., 0.15 for 0.15%/8h).",
    )
    mark_price_shock_pct: float = Field(
        default=0.0,
        ge=-50.0,
        le=50.0,
        description="Simulated sudden mark price shock in %.",
    )

    @property
    def is_active(self) -> bool:
        return (
            self.volatility_shock_pct != 0.0
            or self.liquidity_haircut_pct != 0.0
            or self.funding_rate_override_pct is not None
            or self.mark_price_shock_pct != 0.0
        )


class EvaluateRequest(BaseModel):
    """Dynamic pre-trade evaluation request from trader or hackathon judge."""

    symbol: str = Field(default="BTCUSD", min_length=2, max_length=64)
    side: OrderSide = Field(default=OrderSide.BUY)
    size: int = Field(default=50, ge=1, le=10_000_000, description="Number of Delta contracts.")
    leverage: float = Field(default=10.0, ge=1.0, le=200.0)
    order_type: OrderType = Field(default=OrderType.MARKET)
    limit_price: Optional[float] = Field(default=None, gt=0.0)
    account_equity_usd: float = Field(default=5000.0, gt=10.0, le=100_000_000.0)
    max_risk_pct: float = Field(
        default=5.0,
        gt=0.1,
        le=100.0,
        description="Maximum acceptable 1-day 95% VaR as % of account equity.",
    )
    max_slippage_bps: float = Field(
        default=15.0,
        ge=0.5,
        le=500.0,
        description="Maximum acceptable orderbook slippage in basis points.",
    )
    hedge_symbol: Optional[str] = Field(
        default=None,
        description="Optional hedge instrument symbol (defaults to same symbol / spot-perp offset).",
    )
    dry_run: Optional[bool] = Field(
        default=None,
        description="Optional per-request override; can only enforce dry-run safety, never bypass global DRY_RUN=true.",
    )
    scenario_override: Optional[MarketScenarioOverride] = Field(default=None)

    @field_validator("symbol")
    @classmethod
    def normalize_symbol(cls, value: str) -> str:
        return value.strip().upper()


class OrderbookLevelSummary(BaseModel):
    price: float
    size: float
    cumulative_size: float
    notional_usd: float


class MarketSnapshot(BaseModel):
    """Live market & liquidity snapshot derived from Delta Exchange REST APIs."""

    symbol: str
    product_id: int
    contract_type: str
    description: str
    last_price: float
    mark_price: float
    spot_price: float
    best_bid: float
    best_ask: float
    spread_bps: float
    bid_depth_1pct_usd: float
    ask_depth_1pct_usd: float
    funding_rate_8h_pct: float
    annualized_funding_pct: float
    intraday_range_pct: float
    estimated_daily_vol_pct: float
    mark_iv: Optional[float] = None
    bid_iv: Optional[float] = None
    ask_iv: Optional[float] = None
    iv_spread_pct: Optional[float] = None
    greeks: Optional[dict[str, float]] = None
    contract_value: float
    tick_size: float
    max_leverage: float
    initial_margin_pct: float
    maintenance_margin_pct: float
    open_interest_usd: float
    turnover_24h_usd: float
    top_bids: list[OrderbookLevelSummary] = Field(default_factory=list)
    top_asks: list[OrderbookLevelSummary] = Field(default_factory=list)
    fetched_at: datetime
    scenario_applied: bool = False
    scenario_notes: list[str] = Field(default_factory=list)


class DetectedSignal(BaseModel):
    """Quantitative signals detected from live market data and order parameters."""

    risk_score: float = Field(ge=0.0, le=100.0)
    regime: str
    primary_triggers: list[str]
    orderbook_slippage_bps: float
    estimated_fill_price: float
    l2_depth_exhausted: bool
    notional_usd: float
    required_margin_usd: float
    equity_utilization_pct: float
    liquidation_price: float
    liquidation_distance_pct: float
    parametric_var_95_usd: float
    var_to_equity_pct: float
    funding_cost_24h_usd: float
    recommended_size_contracts: int
    hedge_ratio_suggestion: float


class SignedHeadersPreview(BaseModel):
    """Preview of HMAC-SHA256 authentication headers (API key masked)."""

    endpoint: str
    method: str
    timestamp: str
    api_key_masked: str
    signature_hex: Optional[str] = None
    signed: bool
    note: str


class DeltaOrderSpec(BaseModel):
    """Exact JSON payload schema expected by Delta Exchange `POST /v2/orders`."""

    product_id: int
    size: int
    side: str
    order_type: str
    limit_price: Optional[str] = None
    time_in_force: str = "GTC"
    reduce_only: bool = False
    client_order_id: Optional[str] = None


class DeltaOrderPayload(BaseModel):
    """Executable/dry-run order package plus optional hedge leg."""

    primary_order: Optional[DeltaOrderSpec] = None
    hedge_order: Optional[DeltaOrderSpec] = None
    raw_v2_orders_json: Optional[dict[str, Any]] = None
    signed_headers_preview: Optional[SignedHeadersPreview] = None
    dry_run: bool
    executed: bool
    execution_status: str
    exchange_response: Optional[dict[str, Any]] = None


class DeltaValueMetrics(BaseModel):
    """Quantified risk reduction and value preserved by DeltaGuard."""

    prevented_liquidation_risk_usd: float
    safer_order_volume_contracts: int
    safer_order_notional_usd: float
    retained_volume_pct: float
    slippage_saved_usd: float
    var_reduction_usd: float
    liquidation_buffer_gain_pct: float


class EvaluationResponse(BaseModel):
    """Required structured response returned by `/api/evaluate`."""

    market_snapshot: MarketSnapshot
    detected_signal: DetectedSignal
    decision: DecisionType
    explanation: str
    delta_order_payload: DeltaOrderPayload
    delta_value_metrics: DeltaValueMetrics


class MarketEndpointResponse(BaseModel):
    """Response for `GET /api/market/{symbol}`."""

    market_snapshot: MarketSnapshot
    source_url: str


class ProductSummary(BaseModel):
    product_id: int
    symbol: str
    description: str
    contract_type: str
    mark_price: float
    spot_price: float
    turnover_usd: float
    funding_rate_8h_pct: float
    mark_iv: Optional[float] = None


class HealthResponse(BaseModel):
    status: str
    delta_base_url: str
    dry_run: bool
    delta_credentials_configured: bool
    llm_configured: bool
    timestamp: datetime
