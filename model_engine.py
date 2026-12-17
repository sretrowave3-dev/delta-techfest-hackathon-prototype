"""Quantitative Pre-Trade Risk & Volatility Guard engine with optional LLM briefing."""

from __future__ import annotations

import logging
import math
import time
from datetime import datetime, timezone
from typing import Any, Optional

import httpx

from config import Settings
from delta_client import DeltaExchangeClient
from schemas import (
    DecisionType,
    DeltaOrderPayload,
    DeltaOrderSpec,
    DeltaValueMetrics,
    DetectedSignal,
    EvaluateRequest,
    EvaluationResponse,
    MarketScenarioOverride,
    MarketSnapshot,
    OrderbookLevelSummary,
    OrderSide,
    OrderType,
    SignedHeadersPreview,
)

logger = logging.getLogger(__name__)


def _to_float(value: Any, default: float = 0.0) -> float:
    """Safely parse numeric strings/numbers returned by Delta Exchange APIs."""
    if value is None or value == "":
        return default
    try:
        parsed = float(value)
        return parsed if math.isfinite(parsed) else default
    except (TypeError, ValueError):
        return default


def _round_to_tick(price: float, tick_size: float) -> float:
    """Round a price to the nearest valid Delta Exchange tick size."""
    if tick_size <= 0:
        return round(price, 2)
    steps = round(price / tick_size)
    decimals = max(0, len(f"{tick_size:.10f}".rstrip("0").split(".")[1]) if "." in f"{tick_size:.10f}".rstrip("0") else 0)
    return round(steps * tick_size, min(decimals, 8))


def _format_limit_price(price: float, tick_size: float) -> str:
    """Format rounded price as a clean decimal string for Delta `/v2/orders`."""
    rounded = _round_to_tick(price, tick_size)
    text = f"{rounded:.8f}".rstrip("0").rstrip(".")
    return text or "0"


def _notional_per_contract(snapshot: MarketSnapshot) -> float:
    """Compute USD notional value per single Delta contract."""
    if snapshot.mark_price <= 0:
        return 0.0
    if "option" in snapshot.contract_type.lower():
        # Option risk exposure reflects both premium and delta-adjusted underlying notional
        delta = abs(_to_float((snapshot.greeks or {}).get("delta"), 0.5))
        underlying_equiv = snapshot.contract_value * snapshot.spot_price * max(delta, 0.15)
        premium_notional = snapshot.contract_value * snapshot.mark_price
        return max(premium_notional, underlying_equiv)
    return snapshot.contract_value * snapshot.mark_price


def build_market_snapshot(
    ticker: dict[str, Any],
    product: dict[str, Any],
    orderbook: dict[str, Any],
    scenario: Optional[MarketScenarioOverride] = None,
) -> MarketSnapshot:
    """Transform raw Delta Exchange ticker, product, and L2 book into a MarketSnapshot."""
    symbol = str(ticker.get("symbol") or product.get("symbol") or "").upper()
    product_id = int(ticker.get("product_id") or product.get("id") or 0)
    contract_type = str(ticker.get("contract_type") or product.get("contract_type") or "perpetual_futures")
    description = str(ticker.get("description") or product.get("description") or symbol)

    last_price = _to_float(ticker.get("close"))
    mark_price = _to_float(ticker.get("mark_price"), last_price)
    spot_price = _to_float(ticker.get("spot_price"), mark_price)
    high_24h = _to_float(ticker.get("high"), mark_price)
    low_24h = _to_float(ticker.get("low"), mark_price)

    quotes = ticker.get("quotes") if isinstance(ticker.get("quotes"), dict) else {}
    raw_bids = orderbook.get("buy") if isinstance(orderbook.get("buy"), list) else []
    raw_asks = orderbook.get("sell") if isinstance(orderbook.get("sell"), list) else []

    scenario_notes: list[str] = []
    price_mult = 1.0
    liq_mult = 1.0
    if scenario and scenario.is_active:
        if scenario.mark_price_shock_pct != 0.0:
            price_mult = 1.0 + (scenario.mark_price_shock_pct / 100.0)
            scenario_notes.append(f"Mark price shocked by {scenario.mark_price_shock_pct:+.1f}%")
        if scenario.liquidity_haircut_pct > 0.0:
            liq_mult = max(0.05, 1.0 - (scenario.liquidity_haircut_pct / 100.0))
            scenario_notes.append(f"L2 orderbook depth reduced by {scenario.liquidity_haircut_pct:.0f}%")

    mark_price *= price_mult
    last_price *= price_mult
    spot_price *= price_mult
    high_24h *= price_mult
    low_24h *= price_mult

    contract_value = _to_float(product.get("contract_value") or ticker.get("contract_value"), 1.0)
    tick_size = _to_float(product.get("tick_size") or ticker.get("tick_size"), 0.5)

    def parse_side(levels: list[dict[str, Any]], reverse: bool) -> list[OrderbookLevelSummary]:
        parsed: list[tuple[float, float]] = []
        for lvl in levels:
            p = _to_float(lvl.get("price")) * price_mult
            s = _to_float(lvl.get("size")) * liq_mult
            if p > 0 and s > 0:
                parsed.append((p, s))
        parsed.sort(key=lambda x: x[0], reverse=reverse)
        summaries: list[OrderbookLevelSummary] = []
        cum = 0.0
        for p, s in parsed:
            cum += s
            notional = s * contract_value * p
            summaries.append(
                OrderbookLevelSummary(
                    price=round(p, 6),
                    size=round(s, 4),
                    cumulative_size=round(cum, 4),
                    notional_usd=round(notional, 2),
                )
            )
        return summaries

    bids = parse_side(raw_bids, reverse=True)
    asks = parse_side(raw_asks, reverse=False)

    best_bid = bids[0].price if bids else _to_float(quotes.get("best_bid"), mark_price) * price_mult
    best_ask = asks[0].price if asks else _to_float(quotes.get("best_ask"), mark_price) * price_mult
    mid_price = (best_bid + best_ask) / 2.0 if (best_bid > 0 and best_ask > 0) else max(mark_price, 1e-6)
    spread_bps = max(0.0, ((best_ask - best_bid) / mid_price) * 10_000.0) if mid_price > 0 else 0.0

    bid_depth_1pct_usd = sum(lvl.notional_usd for lvl in bids if lvl.price >= best_bid * 0.99)
    ask_depth_1pct_usd = sum(lvl.notional_usd for lvl in asks if lvl.price <= best_ask * 1.01)

    raw_funding = ticker.get("funding_rate")
    funding_rate_8h_pct = _to_float(raw_funding, 0.0)
    if scenario and scenario.funding_rate_override_pct is not None:
        funding_rate_8h_pct = scenario.funding_rate_override_pct
        scenario_notes.append(f"8h funding rate overridden to {funding_rate_8h_pct:+.4f}%")
        annualized_funding_pct = funding_rate_8h_pct * 3.0 * 365.0
    elif raw_funding is not None and raw_funding != "":
        # Prefer live ticker funding rate over static product annualized_funding cache
        annualized_funding_pct = funding_rate_8h_pct * 3.0 * 365.0
    else:
        annualized_funding_pct = _to_float(product.get("annualized_funding"), funding_rate_8h_pct * 3.0 * 365.0)

    intraday_range_pct = ((high_24h - low_24h) / mid_price * 100.0) if (mid_price > 0 and high_24h > low_24h) else 1.5
    # Parkinson volatility estimator from 24h high-low range
    if high_24h > low_24h > 0:
        parkinson_daily_vol = math.log(high_24h / low_24h) / (2.0 * math.sqrt(math.log(2.0)))
    else:
        parkinson_daily_vol = 0.015

    raw_greeks = ticker.get("greeks") if isinstance(ticker.get("greeks"), dict) else None
    parsed_greeks = (
        {k: _to_float(v) for k, v in raw_greeks.items() if v is not None}
        if raw_greeks
        else None
    )

    is_option = "option" in contract_type.lower()
    raw_mark_iv = _to_float(quotes.get("mark_iv"), 0.0)
    raw_bid_iv = _to_float(quotes.get("bid_iv"), 0.0)
    raw_ask_iv = _to_float(quotes.get("ask_iv"), 0.0)

    mark_iv = raw_mark_iv if (is_option and raw_mark_iv > 0) else None
    bid_iv = raw_bid_iv if (is_option and raw_bid_iv > 0) else None
    ask_iv = raw_ask_iv if (is_option and raw_ask_iv > 0) else None
    iv_spread_pct = round((ask_iv - bid_iv) * 100.0, 2) if (bid_iv and ask_iv and ask_iv >= bid_iv) else None

    if mark_iv is not None and mark_iv > 0:
        base_daily_vol = max(parkinson_daily_vol, mark_iv / math.sqrt(365.0))
    else:
        base_daily_vol = max(parkinson_daily_vol, 0.008)

    vol_mult = 1.0
    if scenario and scenario.volatility_shock_pct != 0.0:
        vol_mult = max(0.2, 1.0 + (scenario.volatility_shock_pct / 100.0))
        scenario_notes.append(f"Volatility shocked by {scenario.volatility_shock_pct:+.0f}%")

    estimated_daily_vol_pct = round(base_daily_vol * vol_mult * 100.0, 2)

    initial_margin_pct = _to_float(product.get("initial_margin"), 0.5)
    maintenance_margin_pct = _to_float(product.get("maintenance_margin"), 0.25)
    max_leverage = _to_float(ticker.get("leverage") or product.get("default_leverage"), 100.0 / max(initial_margin_pct, 0.5))

    return MarketSnapshot(
        symbol=symbol,
        product_id=product_id,
        contract_type=contract_type,
        description=description,
        last_price=round(last_price, 6),
        mark_price=round(mark_price, 6),
        spot_price=round(spot_price, 6),
        best_bid=round(best_bid, 6),
        best_ask=round(best_ask, 6),
        spread_bps=round(spread_bps, 2),
        bid_depth_1pct_usd=round(bid_depth_1pct_usd, 2),
        ask_depth_1pct_usd=round(ask_depth_1pct_usd, 2),
        funding_rate_8h_pct=round(funding_rate_8h_pct, 6),
        annualized_funding_pct=round(annualized_funding_pct, 2),
        intraday_range_pct=round(intraday_range_pct, 2),
        estimated_daily_vol_pct=estimated_daily_vol_pct,
        mark_iv=round(mark_iv, 4) if mark_iv is not None else None,
        bid_iv=round(bid_iv, 4) if bid_iv is not None else None,
        ask_iv=round(ask_iv, 4) if ask_iv is not None else None,
        iv_spread_pct=iv_spread_pct,
        greeks=parsed_greeks,
        contract_value=contract_value,
        tick_size=tick_size,
        max_leverage=round(max_leverage, 1),
        initial_margin_pct=round(initial_margin_pct, 4),
        maintenance_margin_pct=round(maintenance_margin_pct, 4),
        open_interest_usd=round(_to_float(ticker.get("oi_value_usd")), 2),
        turnover_24h_usd=round(_to_float(ticker.get("turnover_usd") or ticker.get("turnover")), 2),
        top_bids=bids[:12],
        top_asks=asks[:12],
        fetched_at=datetime.now(timezone.utc),
        scenario_applied=bool(scenario and scenario.is_active),
        scenario_notes=scenario_notes,
    )


def walk_orderbook(
    levels: list[OrderbookLevelSummary],
    size: int,
    mid_price: float,
    side: OrderSide,
    order_type: OrderType,
    limit_price: Optional[float],
) -> tuple[float, float, bool, int]:
    """Walk L2 orderbook levels to compute VWAP fill price, slippage bps, exhaustion, and fillable size."""
    if size <= 0 or mid_price <= 0:
        return mid_price, 0.0, False, 0
    if not levels:
        return mid_price, 999.0, True, 0

    remaining = float(size)
    cost_sum = 0.0
    filled = 0.0

    for lvl in levels:
        if order_type == OrderType.LIMIT and limit_price is not None:
            if side == OrderSide.BUY and lvl.price > limit_price:
                break
            if side == OrderSide.SELL and lvl.price < limit_price:
                break
        take = min(remaining, lvl.size)
        cost_sum += take * lvl.price
        filled += take
        remaining -= take
        if remaining <= 1e-9:
            break

    exhausted = remaining > 1e-6 and order_type == OrderType.MARKET
    if order_type == OrderType.LIMIT and limit_price is not None and remaining > 0:
        # Resting limit remainder assumes execution at user's limit price without crossing further
        cost_sum += remaining * limit_price
        filled += remaining
        exhausted = False

    if filled <= 0:
        return mid_price, 999.0, True, 0

    vwap = cost_sum / filled
    if exhausted:
        # Penalize unfilled tail linearly beyond deepest visible level
        tail_price = levels[-1].price * (1.03 if side == OrderSide.BUY else 0.97)
        total_cost = cost_sum + remaining * tail_price
        vwap = total_cost / float(size)

    if side == OrderSide.BUY:
        slippage_bps = max(0.0, ((vwap - mid_price) / mid_price) * 10_000.0)
    else:
        slippage_bps = max(0.0, ((mid_price - vwap) / mid_price) * 10_000.0)

    fillable_int = int(math.floor(sum(lvl.size for lvl in levels)))
    return round(vwap, 6), round(slippage_bps, 2), exhausted, fillable_int


def _max_size_within_slippage(
    levels: list[OrderbookLevelSummary],
    mid_price: float,
    side: OrderSide,
    max_slippage_bps: float,
    requested_size: int,
) -> int:
    """Find largest integer contract count whose L2 VWAP slippage stays <= max_slippage_bps."""
    if not levels or mid_price <= 0:
        return 0
    low, high = 1, requested_size
    best = 0
    while low <= high:
        mid = (low + high) // 2
        _, slip, exhausted, _ = walk_orderbook(
            levels=levels,
            size=mid,
            mid_price=mid_price,
            side=side,
            order_type=OrderType.MARKET,
            limit_price=None,
        )
        if not exhausted and slip <= max_slippage_bps:
            best = mid
            low = mid + 1
        else:
            high = mid - 1
    return best


def _calculate_liquidation(
    mark_price: float,
    side: OrderSide,
    leverage: float,
    maintenance_margin_pct: float,
) -> tuple[float, float]:
    """Compute estimated isolated liquidation price and percentage buffer from mark price."""
    mm_frac = max(0.001, maintenance_margin_pct / 100.0)
    im_frac = 1.0 / max(leverage, 1.0)
    net_buffer = max(0.0, im_frac - mm_frac)
    if side == OrderSide.BUY:
        liq_price = max(0.0, mark_price * (1.0 - net_buffer))
    else:
        liq_price = mark_price * (1.0 + net_buffer)
    liq_dist_pct = (abs(mark_price - liq_price) / mark_price * 100.0) if mark_price > 0 else 0.0
    return round(liq_price, 4), round(liq_dist_pct, 2)


async def _generate_llm_explanation(
    settings: Settings,
    request: EvaluateRequest,
    snapshot: MarketSnapshot,
    signal: DetectedSignal,
    decision: DecisionType,
    fallback_text: str,
) -> str:
    """Optionally call an OpenAI-compatible LLM for plain-language trader reasoning."""
    if not settings.has_llm_credentials:
        return fallback_text

    prompt = (
        "You are a senior quantitative risk officer on a crypto derivatives desk. "
        "Write a concise 2-3 sentence plain-language explanation for a trader explaining the pre-trade decision below. "
        "Use ONLY the exact numbers provided—never invent metrics.\n\n"
        f"Decision: {decision.value}\n"
        f"Symbol: {snapshot.symbol} ({request.side.value.upper()} {request.size} contracts @ {request.leverage}x)\n"
        f"Mark Price: ${snapshot.mark_price:,.2f} | Daily Vol: {snapshot.estimated_daily_vol_pct:.2f}% | "
        f"8h Funding: {snapshot.funding_rate_8h_pct:+.4f}% ({snapshot.annualized_funding_pct:+.1f}% ann.)\n"
        f"Notional: ${signal.notional_usd:,.2f} | 95% 1d VaR: ${signal.parametric_var_95_usd:,.2f} ({signal.var_to_equity_pct:.2f}% equity)\n"
        f"Orderbook Slippage: {signal.orderbook_slippage_bps:.2f} bps (limit {request.max_slippage_bps:.1f} bps) | "
        f"Liq Distance: {signal.liquidation_distance_pct:.2f}%\n"
        f"Recommended Size: {signal.recommended_size_contracts} contracts | Hedge Ratio: {signal.hedge_ratio_suggestion:.0%}\n"
        f"Triggers: {', '.join(signal.primary_triggers)}"
    )
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.post(
                f"{settings.llm_base_url.rstrip('/')}/chat/completions",
                headers={
                    "Authorization": f"Bearer {settings.llm_api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": settings.llm_model,
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0.2,
                    "max_tokens": 180,
                },
            )
            resp.raise_for_status()
            data = resp.json()
            text = data["choices"][0]["message"]["content"].strip()
            return text or fallback_text
    except Exception as exc:
        logger.warning("LLM explanation fallback triggered: %s", exc)
        return fallback_text


def _build_deterministic_explanation(
    request: EvaluateRequest,
    snapshot: MarketSnapshot,
    signal: DetectedSignal,
    decision: DecisionType,
    value_metrics: DeltaValueMetrics,
) -> str:
    """Build crisp, plain-language quantitative reasoning grounded in live Delta metrics."""
    triggers = "; ".join(signal.primary_triggers)
    if decision == DecisionType.BLOCK:
        return (
            f"Order BLOCKED on {snapshot.symbol} ({request.side.value.upper()} {request.size} contracts at {request.leverage:.1f}x). "
            f"Risk score reached {signal.risk_score:.0f}/100 due to: {triggers}. "
            f"Submitting this trade would expose ${signal.notional_usd:,.2f} notional with a {signal.liquidation_distance_pct:.2f}% "
            f"liquidation buffer against {snapshot.estimated_daily_vol_pct:.2f}% daily volatility, creating severe forced-liquidation risk."
        )
    if decision == DecisionType.HEDGE:
        hedge_contracts = max(1, round(signal.recommended_size_contracts * signal.hedge_ratio_suggestion))
        return (
            f"Order routed with protective HEDGE on {snapshot.symbol}. Live regime shows {snapshot.estimated_daily_vol_pct:.2f}% daily volatility "
            f"and {snapshot.annualized_funding_pct:+.1f}% annualized funding ({triggers}). "
            f"Executing {signal.recommended_size_contracts} contracts paired with an offsetting {hedge_contracts}-contract hedge leg "
            f"cuts 1-day 95% VaR by ${value_metrics.var_reduction_usd:,.2f} while preserving directional participation."
        )
    if decision == DecisionType.RESIZE:
        return (
            f"Order RESIZED from {request.size} to {signal.recommended_size_contracts} contracts ({value_metrics.retained_volume_pct:.1f}% retained) "
            f"on {snapshot.symbol}. At full size, {triggers}, pushing slippage to {signal.orderbook_slippage_bps:.1f} bps and 95% VaR to "
            f"{signal.var_to_equity_pct:.1f}% of equity. Resizing saves ${value_metrics.slippage_saved_usd:,.2f} in L2 market impact "
            f"and reduces VaR by ${value_metrics.var_reduction_usd:,.2f}."
        )
    return (
        f"Order APPROVED to PLACE ({request.side.value.upper()} {request.size} {snapshot.symbol} contracts at {request.leverage:.1f}x). "
        f"Live L2 orderbook absorbs ${signal.notional_usd:,.2f} notional with {signal.orderbook_slippage_bps:.2f} bps slippage "
        f"(limit {request.max_slippage_bps:.1f} bps), 95% 1-day VaR is {signal.var_to_equity_pct:.2f}% of equity, and the "
        f"{signal.liquidation_distance_pct:.2f}% liquidation buffer comfortably clears {snapshot.estimated_daily_vol_pct:.2f}% daily volatility."
    )


async def evaluate_trade(
    request: EvaluateRequest,
    snapshot: MarketSnapshot,
    settings: Settings,
    delta_client: DeltaExchangeClient,
) -> EvaluationResponse:
    """Run live Pre-Trade Risk & Volatility Guard evaluation and construct Delta `/v2/orders` payload."""
    levels = snapshot.top_asks if request.side == OrderSide.BUY else snapshot.top_bids
    mid_price = (snapshot.best_bid + snapshot.best_ask) / 2.0 if (snapshot.best_bid > 0 and snapshot.best_ask > 0) else snapshot.mark_price

    est_fill, slippage_bps, l2_exhausted, fillable_contracts = walk_orderbook(
        levels=levels,
        size=request.size,
        mid_price=mid_price,
        side=request.side,
        order_type=request.order_type,
        limit_price=request.limit_price,
    )

    notional_per_unit = _notional_per_contract(snapshot)
    notional_usd = request.size * notional_per_unit
    eff_leverage = min(request.leverage, snapshot.max_leverage)
    required_margin_usd = notional_usd / max(eff_leverage, 1.0)
    equity_utilization_pct = (required_margin_usd / request.account_equity_usd) * 100.0

    liq_price, liq_dist_pct = _calculate_liquidation(
        mark_price=snapshot.mark_price,
        side=request.side,
        leverage=eff_leverage,
        maintenance_margin_pct=snapshot.maintenance_margin_pct,
    )

    daily_vol_frac = snapshot.estimated_daily_vol_pct / 100.0
    var_95_usd = notional_usd * daily_vol_frac * 1.64485
    var_to_equity_pct = (var_95_usd / request.account_equity_usd) * 100.0

    # Positive funding_rate_8h_pct means longs pay shorts
    funding_sign = 1.0 if request.side == OrderSide.BUY else -1.0
    funding_cost_24h_usd = notional_usd * (snapshot.funding_rate_8h_pct / 100.0) * 3.0 * funding_sign

    triggers: list[str] = []
    risk_score = 10.0

    # 1. Leverage & Margin Safety
    if request.leverage > snapshot.max_leverage:
        triggers.append(f"Requested leverage {request.leverage:.1f}x exceeds exchange cap {snapshot.max_leverage:.1f}x")
        risk_score += 40.0
    if equity_utilization_pct > 95.0:
        triggers.append(f"Required margin ${required_margin_usd:,.2f} exceeds 95% of equity (${request.account_equity_usd:,.2f})")
        risk_score += 45.0
    elif equity_utilization_pct > 70.0:
        triggers.append(f"High margin utilization ({equity_utilization_pct:.1f}% of equity)")
        risk_score += 20.0

    if liq_dist_pct < 2.0:
        triggers.append(f"Critical liquidation distance ({liq_dist_pct:.2f}% vs {snapshot.estimated_daily_vol_pct:.2f}% 1d vol)")
        risk_score += 45.0
    elif liq_dist_pct < max(5.0, snapshot.estimated_daily_vol_pct * 1.5):
        triggers.append(f"Tight liquidation buffer ({liq_dist_pct:.2f}% vs {snapshot.estimated_daily_vol_pct:.2f}% daily vol)")
        risk_score += 22.0

    # 2. Orderbook Liquidity & Slippage
    if l2_exhausted:
        triggers.append(f"Order size ({request.size}) exhausts visible L2 book depth ({fillable_contracts} contracts)")
        risk_score += 38.0
    elif slippage_bps > request.max_slippage_bps:
        triggers.append(f"Estimated L2 slippage {slippage_bps:.1f} bps exceeds limit ({request.max_slippage_bps:.1f} bps)")
        risk_score += min(35.0, (slippage_bps / max(request.max_slippage_bps, 1.0)) * 14.0)

    # 3. Volatility & Parametric VaR
    if var_to_equity_pct > request.max_risk_pct:
        triggers.append(f"1-day 95% VaR ({var_to_equity_pct:.1f}% equity) exceeds budget ({request.max_risk_pct:.1f}%)")
        risk_score += min(35.0, (var_to_equity_pct / max(request.max_risk_pct, 0.5)) * 12.0)

    if snapshot.estimated_daily_vol_pct >= 5.5:
        triggers.append(f"Elevated volatility regime ({snapshot.estimated_daily_vol_pct:.2f}% daily vol)")
        risk_score += 18.0

    # 4. Funding & IV Skew
    if funding_cost_24h_usd > request.account_equity_usd * 0.005 or abs(snapshot.annualized_funding_pct) >= 35.0:
        triggers.append(f"Elevated funding pressure ({snapshot.annualized_funding_pct:+.1f}% annualized)")
        risk_score += 14.0

    if snapshot.iv_spread_pct is not None and snapshot.iv_spread_pct > 5.0:
        triggers.append(f"Wide options IV spread ({snapshot.iv_spread_pct:.2f}%)")
        risk_score += 12.0

    if not triggers:
        triggers.append("All liquidity, VaR, funding, and liquidation thresholds within limits")

    risk_score = min(100.0, round(risk_score, 1))

    # Determine volatility/liquidity regime label
    if risk_score >= 78 or liq_dist_pct < 2.0 or l2_exhausted:
        regime = "CRITICAL_STRESS"
    elif snapshot.estimated_daily_vol_pct >= 5.5 or abs(snapshot.annualized_funding_pct) >= 35.0:
        regime = "HIGH_VOLATILITY"
    elif slippage_bps > request.max_slippage_bps or var_to_equity_pct > request.max_risk_pct:
        regime = "ELEVATED_IMPACT"
    else:
        regime = "NORMAL_LIQUID"

    # Compute maximum safe contract count respecting VaR budget, margin utilization (70%), and L2 slippage
    max_notional_var = (request.account_equity_usd * (request.max_risk_pct / 100.0)) / max(daily_vol_frac * 1.64485, 1e-6)
    max_notional_margin = request.account_equity_usd * 0.70 * eff_leverage
    max_safe_notional = min(max_notional_var, max_notional_margin)
    size_cap_risk = int(math.floor(max_safe_notional / max(notional_per_unit, 1e-6)))

    if request.order_type == OrderType.MARKET:
        size_cap_slip = _max_size_within_slippage(
            levels=levels,
            mid_price=mid_price,
            side=request.side,
            max_slippage_bps=request.max_slippage_bps,
            requested_size=request.size,
        )
    else:
        size_cap_slip = request.size

    safer_size = min(request.size, size_cap_risk, size_cap_slip)

    # Decision Selection Logic: BLOCK -> HEDGE -> RESIZE -> PLACE
    hard_block = (
        request.leverage > snapshot.max_leverage
        or equity_utilization_pct > 95.0
        or liq_dist_pct < 2.0
        or (l2_exhausted and fillable_contracts < max(1, int(request.size * 0.35)))
        or (safer_size < 1 and (var_to_equity_pct > request.max_risk_pct * 1.5 or slippage_bps > request.max_slippage_bps * 2.0))
    )

    hedge_ratio = 0.0
    if hard_block:
        decision = DecisionType.BLOCK
        recommended_size = 0
    elif (
        (snapshot.estimated_daily_vol_pct >= 5.5 or abs(snapshot.annualized_funding_pct) >= 35.0)
        and var_to_equity_pct > request.max_risk_pct * 0.85
        and size_cap_slip >= max(1, int(request.size * 0.5))
        and equity_utilization_pct <= 75.0
    ):
        decision = DecisionType.HEDGE
        # Size primary leg to book liquidity cap and pair with protective hedge leg
        recommended_size = max(1, min(request.size, size_cap_slip if size_cap_slip > 0 else request.size))
        excess_ratio = max(0.35, min(0.75, 1.0 - (request.max_risk_pct / max(var_to_equity_pct, 1.0))))
        hedge_ratio = round(excess_ratio, 2)
    elif safer_size < request.size:
        if safer_size < 1:
            decision = DecisionType.BLOCK
            recommended_size = 0
        else:
            decision = DecisionType.RESIZE
            recommended_size = safer_size
    else:
        decision = DecisionType.PLACE
        recommended_size = request.size

    # Compute Quantified Value Impact Metrics
    safer_notional = recommended_size * notional_per_unit
    retained_pct = (recommended_size / request.size * 100.0) if request.size > 0 else 0.0

    if decision == DecisionType.BLOCK:
        prevented_liq = notional_usd
        slippage_saved = notional_usd * (slippage_bps / 10_000.0)
        var_reduction = var_95_usd
        liq_gain = max(0.0, 100.0 - liq_dist_pct)
    elif decision == DecisionType.HEDGE:
        hedge_contracts = max(1, round(recommended_size * hedge_ratio))
        net_contracts = max(0, recommended_size - hedge_contracts)
        new_notional = net_contracts * notional_per_unit
        new_var = new_notional * daily_vol_frac * 1.64485
        var_reduction = max(0.0, var_95_usd - new_var)
        prevented_liq = max(0.0, notional_usd - new_notional)
        _, new_slip, _, _ = walk_orderbook(levels, recommended_size, mid_price, request.side, request.order_type, request.limit_price)
        slippage_saved = max(0.0, (notional_usd * slippage_bps - safer_notional * new_slip) / 10_000.0)
        liq_gain = round(hedge_ratio * 15.0, 2)
    elif decision == DecisionType.RESIZE:
        new_var = safer_notional * daily_vol_frac * 1.64485
        var_reduction = max(0.0, var_95_usd - new_var)
        prevented_liq = max(0.0, notional_usd - safer_notional)
        _, new_slip, _, _ = walk_orderbook(levels, recommended_size, mid_price, request.side, request.order_type, request.limit_price)
        slippage_saved = max(0.0, (notional_usd * slippage_bps - safer_notional * new_slip) / 10_000.0)
        liq_gain = round((1.0 - recommended_size / request.size) * 12.0, 2)
    else:
        prevented_liq = 0.0
        slippage_saved = 0.0
        var_reduction = 0.0
        liq_gain = 0.0

    value_metrics = DeltaValueMetrics(
        prevented_liquidation_risk_usd=round(prevented_liq, 2),
        safer_order_volume_contracts=recommended_size,
        safer_order_notional_usd=round(safer_notional, 2),
        retained_volume_pct=round(retained_pct, 2),
        slippage_saved_usd=round(slippage_saved, 2),
        var_reduction_usd=round(var_reduction, 2),
        liquidation_buffer_gain_pct=round(liq_gain, 2),
    )

    signal = DetectedSignal(
        risk_score=risk_score,
        regime=regime,
        primary_triggers=triggers,
        orderbook_slippage_bps=slippage_bps,
        estimated_fill_price=est_fill,
        l2_depth_exhausted=l2_exhausted,
        notional_usd=round(notional_usd, 2),
        required_margin_usd=round(required_margin_usd, 2),
        equity_utilization_pct=round(equity_utilization_pct, 2),
        liquidation_price=liq_price,
        liquidation_distance_pct=liq_dist_pct,
        parametric_var_95_usd=round(var_95_usd, 2),
        var_to_equity_pct=round(var_to_equity_pct, 2),
        funding_cost_24h_usd=round(funding_cost_24h_usd, 2),
        recommended_size_contracts=recommended_size,
        hedge_ratio_suggestion=hedge_ratio,
    )

    # Construct exact Delta Exchange `/v2/orders` payload & handle DRY_RUN execution
    effective_dry_run = settings.dry_run or bool(request.dry_run)
    primary_spec: Optional[DeltaOrderSpec] = None
    hedge_spec: Optional[DeltaOrderSpec] = None
    raw_order_json: Optional[dict[str, Any]] = None
    headers_preview: Optional[SignedHeadersPreview] = None
    hedge_headers_preview: Optional[SignedHeadersPreview] = None
    executed = False
    execution_status = "BLOCKED_BY_RISK_GUARD"
    exchange_response: Optional[dict[str, Any]] = None

    if decision != DecisionType.BLOCK and recommended_size >= 1:
        ts_tag = int(time.time())
        limit_str = (
            _format_limit_price(request.limit_price or est_fill, snapshot.tick_size)
            if request.order_type == OrderType.LIMIT
            else None
        )
        primary_spec = DeltaOrderSpec(
            product_id=snapshot.product_id,
            size=recommended_size,
            side=request.side.value,
            order_type=request.order_type.value,
            limit_price=limit_str,
            time_in_force="gtc" if request.order_type == OrderType.LIMIT else "ioc",
            reduce_only=False,
            client_order_id=f"dg_{snapshot.symbol}_{ts_tag}",
        )
        raw_order_json = primary_spec.model_dump(exclude_none=True)

        if decision == DecisionType.HEDGE and hedge_ratio > 0:
            hedge_side = OrderSide.SELL.value if request.side == OrderSide.BUY else OrderSide.BUY.value
            hedge_size = max(1, round(recommended_size * hedge_ratio))
            hedge_product_id = snapshot.product_id
            if request.hedge_symbol and request.hedge_symbol.strip().upper() != snapshot.symbol:
                try:
                    hedge_prod = await delta_client.get_product(request.hedge_symbol.strip().upper())
                    hedge_product_id = int(hedge_prod.get("id") or snapshot.product_id)
                except Exception:
                    hedge_product_id = snapshot.product_id
            hedge_spec = DeltaOrderSpec(
                product_id=hedge_product_id,
                size=hedge_size,
                side=hedge_side,
                order_type="market_order",
                time_in_force="ioc",
                reduce_only=(hedge_product_id == snapshot.product_id),
                client_order_id=f"dg_hedge_{ts_tag}",
            )
            hedge_preview_dict = delta_client.preview_order_signature(hedge_spec.model_dump(exclude_none=True))
            hedge_headers_preview = SignedHeadersPreview(**hedge_preview_dict)

        preview_dict = delta_client.preview_order_signature(raw_order_json)
        headers_preview = SignedHeadersPreview(**preview_dict)

        if effective_dry_run:
            execution_status = "DRY_RUN_SIGNED_READY" if headers_preview.signed else "DRY_RUN_PAYLOAD_READY"
        else:
            exchange_response = await delta_client.place_order(raw_order_json)
            executed = True
            execution_status = "SUBMITTED_TO_DELTA"

    order_payload = DeltaOrderPayload(
        primary_order=primary_spec,
        hedge_order=hedge_spec,
        raw_v2_orders_json=raw_order_json,
        signed_headers_preview=headers_preview,
        hedge_signed_headers_preview=hedge_headers_preview,
        dry_run=effective_dry_run,
        executed=executed,
        execution_status=execution_status,
        exchange_response=exchange_response,
    )

    fallback_explanation = _build_deterministic_explanation(
        request=request,
        snapshot=snapshot,
        signal=signal,
        decision=decision,
        value_metrics=value_metrics,
    )
    explanation = await _generate_llm_explanation(
        settings=settings,
        request=request,
        snapshot=snapshot,
        signal=signal,
        decision=decision,
        fallback_text=fallback_explanation,
    )

    return EvaluationResponse(
        market_snapshot=snapshot,
        detected_signal=signal,
        decision=decision,
        explanation=explanation,
        delta_order_payload=order_payload,
        delta_value_metrics=value_metrics,
    )
