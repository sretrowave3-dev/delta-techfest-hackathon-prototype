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
    use_ai_explanation: bool = Field(
        default=False,
        description="When False (default), returns the instant deterministic quant brief so UI never blocks on LLM latency.",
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
    time_in_force: str = "gtc"
    post_only: Optional[bool] = None
    reduce_only: bool = False
    client_order_id: Optional[str] = None


class DeltaOrderPayload(BaseModel):
    """Executable/dry-run order package plus optional hedge leg."""

    primary_order: Optional[DeltaOrderSpec] = None
    hedge_order: Optional[DeltaOrderSpec] = None
    raw_v2_orders_json: Optional[dict[str, Any]] = None
    signed_headers_preview: Optional[SignedHeadersPreview] = None
    hedge_signed_headers_preview: Optional[SignedHeadersPreview] = None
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


class ExplainBriefRequest(BaseModel):
    """Non-blocking request to upgrade a deterministic risk brief using the fast AI tier."""

    decision: DecisionType
    symbol: str
    side: OrderSide
    size: int
    leverage: float
    mark_price: float
    estimated_daily_vol_pct: float
    funding_rate_8h_pct: float
    annualized_funding_pct: float
    notional_usd: float
    parametric_var_95_usd: float
    var_to_equity_pct: float
    orderbook_slippage_bps: float
    max_slippage_bps: float
    liquidation_distance_pct: float
    recommended_size_contracts: int
    hedge_ratio_suggestion: float = 0.0
    primary_triggers: list[str] = Field(default_factory=list)
    fallback_explanation: str = ""


class ExplainBriefResponse(BaseModel):
    explanation: str
    provider: str
    model: str
    latency_ms: Optional[float] = None


class HealthResponse(BaseModel):
    status: str
    delta_base_url: str
    dry_run: bool
    delta_credentials_configured: bool
    llm_configured: bool
    copilot_mode: str = "local_copilot"
    ai_providers: list[str] = Field(default_factory=list)
    auto_routing: bool = True
    monitor_running: bool = False
    telegram_configured: bool = False
    timestamp: datetime


class TelegramStatusResponse(BaseModel):
    token_configured: bool
    chat_id_configured: bool
    configured: bool
    enabled: bool
    min_severity: str
    chat_id_masked: str
    sent_count: int
    failed_count: int
    last_sent_at: Optional[datetime] = None
    last_error: Optional[str] = None


class TelegramConfigRequest(BaseModel):
    chat_id: Optional[str] = Field(default=None, max_length=64)
    min_severity: Optional[str] = Field(default=None, pattern="^(info|warn|critical)$")
    enabled: Optional[bool] = None


class TelegramTestRequest(BaseModel):
    chat_id: Optional[str] = Field(default=None, max_length=64)


class TelegramTradeAlertRequest(BaseModel):
    symbol: str = Field(min_length=2, max_length=64)
    decision: DecisionType
    risk_score: float = Field(ge=0.0, le=100.0)
    summary: str = Field(min_length=1, max_length=1200)
    chat_id: Optional[str] = Field(default=None, max_length=64)


class TelegramSendResponse(BaseModel):
    sent: bool
    reason: str
    message_id: Optional[int] = None
    status: TelegramStatusResponse


class ExecutionStrategy(str, Enum):
    SINGLE_TAKER = "SINGLE_TAKER"
    POST_ONLY_MAKER = "POST_ONLY_MAKER"
    TWAP_SLICE = "TWAP_SLICE"
    ICEBERG_MAKER = "ICEBERG_MAKER"
    BLOCKED = "BLOCKED"


class ExecutionSlice(BaseModel):
    """Single child order in a smart sliced / maker execution schedule."""

    slice_index: int
    size: int
    order_type: str
    time_in_force: str
    post_only: bool = False
    target_price: Optional[str] = None
    delay_seconds: int = 0
    est_slippage_bps: float = 0.0
    notional_usd: float = 0.0
    delta_order: dict[str, Any]
    signed_headers_preview: SignedHeadersPreview


class ExecutionPlanRequest(BaseModel):
    """Request to build a slippage-minimizing execution plan against live L2 depth."""

    trade: EvaluateRequest
    max_slices: int = Field(default=6, ge=2, le=12)
    slice_interval_seconds: Optional[int] = Field(default=None, ge=5, le=300)
    maker_fee_bps: Optional[float] = Field(default=None, ge=-5.0, le=50.0)
    taker_fee_bps: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    prefer_maker: bool = Field(default=True)


class ExecutionPlan(BaseModel):
    """Optimized execution schedule comparing single-shot market vs maker/sliced routing."""

    symbol: str
    strategy: ExecutionStrategy
    side: OrderSide
    requested_size: int
    planned_size: int
    risk_decision: DecisionType
    single_shot_slippage_bps: float
    planned_slippage_bps: float
    slippage_savings_bps: float
    slippage_savings_usd: float
    maker_fee_bps: float
    taker_fee_bps: float
    single_shot_fee_usd: float
    planned_fee_usd: float
    fee_delta_usd: float
    net_execution_savings_usd: float
    single_shot_all_in_bps: float
    planned_all_in_bps: float
    orderbook_imbalance: float
    liquidity_cliff_bps: Optional[float] = None
    basis_divergence_bps: float
    funding_drag_24h_usd: float
    replenishment_assumption_pct: float = 60.0
    estimated_duration_seconds: int = 0
    rationale: str
    alerts: list[str] = Field(default_factory=list)
    slices: list[ExecutionSlice] = Field(default_factory=list)
    dry_run: bool = True
    executed: bool = False
    execution_status: str = "PLAN_READY_DRY_RUN"
    generated_at: datetime


class ExecutionPlanResponse(BaseModel):
    """Combined response for `POST /api/execution-plan`."""

    evaluation: EvaluationResponse
    execution_plan: ExecutionPlan


class ExecutePlanRequest(BaseModel):
    """Explicit confirmation payload for executing a planned order or slice."""

    trade: EvaluateRequest
    slice_index: int = Field(default=1, ge=1, le=12)
    confirmed: bool = Field(default=False)
    dry_run: bool = Field(default=True)
    prefer_maker: bool = Field(default=True)


class ExecutePlanResponse(BaseModel):
    """Result of guarded execution attempt (never submits live when DRY_RUN=true)."""

    executed: bool
    dry_run: bool
    execution_status: str
    reason: str
    slice: Optional[ExecutionSlice] = None
    exchange_response: Optional[dict[str, Any]] = None


class MonitorAlert(BaseModel):
    """Structured anomaly or risk alert emitted by the background Delta handler."""

    id: str
    severity: str  # info | warn | critical
    kind: str
    symbol: str
    message: str
    metric_value: Optional[float] = None
    threshold: Optional[float] = None
    recommended_action: str
    created_at: datetime


class MarketHealthState(BaseModel):
    """Latest microstructure snapshot tracked per watched symbol."""

    symbol: str
    mark_price: float
    spot_price: float
    spread_bps: float
    basis_divergence_bps: float
    orderbook_imbalance: float
    bid_depth_1pct_usd: float
    ask_depth_1pct_usd: float
    funding_rate_8h_pct: float
    annualized_funding_pct: float
    estimated_daily_vol_pct: float
    liquidity_cliff_bps: Optional[float] = None
    health_status: str = "healthy"
    updated_at: datetime
    last_error: Optional[str] = None


class BackgroundMonitorStatus(BaseModel):
    """Live telemetry for the async background Delta monitor & watchdog."""

    running: bool
    auto_enabled: bool
    interval_seconds: float
    watched_symbols: list[str]
    poll_count: int
    last_poll_at: Optional[datetime] = None
    last_error: Optional[str] = None
    clock_skew_seconds: Optional[float] = None
    credentials_active: bool
    positions_count: int = 0
    market_states: list[MarketHealthState] = Field(default_factory=list)
    active_alerts: list[MonitorAlert] = Field(default_factory=list)


class MonitorStartRequest(BaseModel):
    symbols: Optional[list[str]] = None
    interval_seconds: Optional[float] = Field(default=None, ge=3.0, le=300.0)


class MonitorWatchRequest(BaseModel):
    symbol: str = Field(min_length=2, max_length=64)
    action: str = Field(default="add", pattern="^(add|remove)$")

    @field_validator("symbol")
    @classmethod
    def normalize_watch_symbol(cls, value: str) -> str:
        return value.strip().upper()


class CopilotChatMessage(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(min_length=1, max_length=4000)


class CopilotToolTrace(BaseModel):
    """Transparent record of live Delta tools invoked by the copilot."""

    tool_name: str
    summary: str
    data: dict[str, Any] = Field(default_factory=dict)


class CopilotChatRequest(BaseModel):
    """Interactive chat request for the unified DeltaGuard AI Copilot."""

    message: str = Field(min_length=1, max_length=2000)
    history: list[CopilotChatMessage] = Field(default_factory=list)
    current_trade: Optional[EvaluateRequest] = None


class CopilotChatResponse(BaseModel):
    """Structured AI copilot reply with live tool traces, routing telemetry, and actionable state."""

    reply: str
    provider: str  # "sarvam" | "groq" | "gemini" | "openai_compat" | "local_copilot"
    model: str
    routing_tier: str = "local"  # "fast" | "reasoning" | "local"
    latency_ms: Optional[float] = None
    failover_used: bool = False
    attempted_routes: list[str] = Field(default_factory=list)
    suggested_trade: Optional[EvaluateRequest] = None
    evaluation: Optional[EvaluationResponse] = None
    execution_plan: Optional[ExecutionPlan] = None
    tool_traces: list[CopilotToolTrace] = Field(default_factory=list)
    alerts: list[MonitorAlert] = Field(default_factory=list)
    note: Optional[str] = None
