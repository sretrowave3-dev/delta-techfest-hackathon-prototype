"""Unified AI Copilot powering chat + live Delta tool calling with smart local fallback."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any, Optional

import httpx

from ai_router import AIRouter, classify_routing_tier
from background_handler import BackgroundDeltaHandler
from config import Settings
from delta_client import DeltaExchangeClient
from execution_optimizer import (
    compute_basis_divergence_bps,
    compute_liquidity_cliff_bps,
    compute_orderbook_imbalance,
    generate_plan_for_trade,
)
from model_engine import _to_float, build_market_snapshot
from schemas import (
    CopilotChatRequest,
    CopilotChatResponse,
    CopilotToolTrace,
    EvaluateRequest,
    EvaluationResponse,
    ExecutionPlan,
    MarketScenarioOverride,
    MonitorAlert,
    OrderSide,
    OrderType,
)

logger = logging.getLogger(__name__)

COPILOT_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "get_live_market",
            "description": "Fetch live Delta Exchange ticker, L2 orderbook depth, spread, basis divergence, orderbook imbalance, funding, and volatility for a symbol.",
            "parameters": {
                "type": "object",
                "properties": {
                    "symbol": {"type": "string", "description": "Delta contract symbol, e.g. BTCUSD, ETHUSD, SOLUSD, or an option symbol."}
                },
                "required": ["symbol"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_top_products",
            "description": "List top live Delta Exchange contracts sorted by 24h USD turnover.",
            "parameters": {
                "type": "object",
                "properties": {
                    "contract_types": {
                        "type": "string",
                        "description": "Comma-separated contract types, e.g. perpetual_futures or call_options,put_options.",
                    },
                    "limit": {"type": "integer", "minimum": 1, "maximum": 15},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "evaluate_and_optimize_trade",
            "description": "Run the live DeltaGuard risk engine (PLACE/RESIZE/HEDGE/BLOCK) AND build a slippage-minimizing execution plan (post-only maker, TWAP, iceberg) in safe dry-run mode.",
            "parameters": {
                "type": "object",
                "properties": {
                    "symbol": {"type": "string"},
                    "side": {"type": "string", "enum": ["buy", "sell"]},
                    "size": {"type": "integer", "minimum": 1},
                    "leverage": {"type": "number", "minimum": 1, "maximum": 200},
                    "order_type": {"type": "string", "enum": ["market_order", "limit_order"]},
                    "account_equity_usd": {"type": "number", "minimum": 50},
                    "max_risk_pct": {"type": "number", "minimum": 0.5, "maximum": 100},
                    "max_slippage_bps": {"type": "number", "minimum": 0.5, "maximum": 500},
                    "volatility_shock_pct": {"type": "number"},
                    "liquidity_haircut_pct": {"type": "number"},
                    "funding_rate_override_pct": {"type": "number"},
                    "mark_price_shock_pct": {"type": "number"},
                },
                "required": ["symbol"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_monitor_and_positions",
            "description": "Get live background Delta handler status, anomaly alerts (spread spikes, liquidity vacuums, basis divergence, funding bleed), and authenticated open position count.",
            "parameters": {
                "type": "object",
                "properties": {
                    "poll_now": {"type": "boolean", "description": "Set true to trigger an immediate live poll before returning alerts."}
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "manage_monitor",
            "description": "Add or remove a symbol from the background Delta handler watchlist, or start/stop the monitor loop.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["add", "remove", "start", "stop"]},
                    "symbol": {"type": "string"},
                },
                "required": ["action"],
            },
        },
    },
]

SYSTEM_PROMPT = (
    "You are DeltaGuard AI Copilot — a crisp, quantitative trading & execution co-pilot integrated directly "
    "with Delta Exchange REST APIs and a background dry-run risk handler. "
    "Always use tools to pull live numbers before answering market, risk, slicing, or position questions. "
    "Never invent prices, slippage, funding, or alerts. "
    "Unit note: fields ending in `_pct` (e.g., funding_rate_8h_pct, annualized_funding_pct, estimated_daily_vol_pct) "
    "are already in percent — e.g., 0.0068 means 0.0068%, NOT 0.68%. Do not multiply `_pct` fields by 100. "
    "Remember: execution is strictly dry-run/plan-only unless the server has DRY_RUN=false and the user explicitly confirms. "
    "Keep responses concise, structured, and trader-friendly (3-6 sentences or tight bullets)."
)

KNOWN_SHORTHANDS = {
    "btc": "BTCUSD",
    "bitcoin": "BTCUSD",
    "eth": "ETHUSD",
    "ethereum": "ETHUSD",
    "sol": "SOLUSD",
    "solana": "SOLUSD",
    "xrp": "XRPUSD",
    "doge": "DOGEUSD",
    "bnb": "BNBUSD",
    "paxg": "PAXGUSD",
    "xaut": "XAUTUSD",
}


class _ToolContext:
    """Collects side-effect artifacts returned cleanly alongside the copilot reply."""

    def __init__(self) -> None:
        self.traces: list[CopilotToolTrace] = []
        self.suggested_trade: Optional[EvaluateRequest] = None
        self.evaluation: Optional[EvaluationResponse] = None
        self.execution_plan: Optional[ExecutionPlan] = None
        self.alerts: list[MonitorAlert] = []


async def _fetch_live_snapshot(
    delta_client: DeltaExchangeClient,
    symbol: str,
    scenario: Optional[MarketScenarioOverride] = None,
):
    clean = symbol.strip().upper()
    ticker, product, orderbook = await asyncio.gather(
        delta_client.get_ticker(clean),
        delta_client.get_product(clean),
        delta_client.get_l2_orderbook(clean),
    )
    return build_market_snapshot(ticker=ticker, product=product, orderbook=orderbook, scenario=scenario)


async def _execute_tool(
    name: str,
    args: dict[str, Any],
    settings: Settings,
    delta_client: DeltaExchangeClient,
    monitor: BackgroundDeltaHandler,
    current_trade: Optional[EvaluateRequest],
    ctx: _ToolContext,
) -> dict[str, Any]:
    if name == "get_live_market":
        symbol = str(args.get("symbol") or (current_trade.symbol if current_trade else "BTCUSD")).upper()
        snap = await _fetch_live_snapshot(delta_client, symbol)
        imbalance = compute_orderbook_imbalance(snap)
        basis_bps = compute_basis_divergence_bps(snap)
        mid = (snap.best_bid + snap.best_ask) / 2.0 if (snap.best_bid > 0 and snap.best_ask > 0) else snap.mark_price
        cliff = compute_liquidity_cliff_bps(snap.top_asks, mid, OrderSide.BUY)
        payload = {
            "symbol": snap.symbol,
            "product_id": snap.product_id,
            "contract_type": snap.contract_type,
            "mark_price": snap.mark_price,
            "spot_price": snap.spot_price,
            "best_bid": snap.best_bid,
            "best_ask": snap.best_ask,
            "spread_bps": snap.spread_bps,
            "basis_divergence_bps": basis_bps,
            "orderbook_imbalance": imbalance,
            "liquidity_cliff_bps": cliff,
            "bid_depth_1pct_usd": snap.bid_depth_1pct_usd,
            "ask_depth_1pct_usd": snap.ask_depth_1pct_usd,
            "funding_rate_8h_pct": snap.funding_rate_8h_pct,
            "annualized_funding_pct": snap.annualized_funding_pct,
            "estimated_daily_vol_pct": snap.estimated_daily_vol_pct,
            "mark_iv": snap.mark_iv,
            "iv_spread_pct": snap.iv_spread_pct,
            "greeks": snap.greeks,
        }
        ctx.traces.append(
            CopilotToolTrace(
                tool_name=name,
                summary=f"Fetched live {snap.symbol}: mark ${snap.mark_price:,.2f}, spread {snap.spread_bps:.2f} bps, basis {basis_bps:+.1f} bps",
                data={"symbol": snap.symbol, "mark_price": snap.mark_price, "spread_bps": snap.spread_bps},
            )
        )
        return payload

    if name == "list_top_products":
        ctype = str(args.get("contract_types") or "perpetual_futures")
        limit = max(1, min(15, int(args.get("limit") or 6)))
        tickers = await delta_client.get_tickers(contract_types=ctype)
        items = sorted(
            tickers,
            key=lambda x: _to_float(x.get("turnover_usd") or x.get("turnover")),
            reverse=True,
        )[:limit]
        summary_list = [
            {
                "symbol": str(t.get("symbol") or ""),
                "mark_price": _to_float(t.get("mark_price") or t.get("close")),
                "turnover_usd": round(_to_float(t.get("turnover_usd") or t.get("turnover")), 2),
                "funding_rate_8h_pct": _to_float(t.get("funding_rate")),
                "mark_iv": _to_float((t.get("quotes") or {}).get("mark_iv")) if "option" in str(t.get("contract_type") or "") else None,
            }
            for t in items
        ]
        ctx.traces.append(
            CopilotToolTrace(
                tool_name=name,
                summary=f"Listed top {len(summary_list)} live {ctype} contracts by 24h turnover",
                data={"symbols": [x["symbol"] for x in summary_list]},
            )
        )
        return {"contract_types": ctype, "products": summary_list}

    if name == "evaluate_and_optimize_trade":
        base = current_trade or EvaluateRequest()
        scenario = MarketScenarioOverride(
            volatility_shock_pct=float(args.get("volatility_shock_pct") or 0.0),
            liquidity_haircut_pct=float(args.get("liquidity_haircut_pct") or 0.0),
            funding_rate_override_pct=(
                float(args["funding_rate_override_pct"])
                if args.get("funding_rate_override_pct") is not None
                else None
            ),
            mark_price_shock_pct=float(args.get("mark_price_shock_pct") or 0.0),
        )
        trade = EvaluateRequest(
            symbol=str(args.get("symbol") or base.symbol).upper(),
            side=OrderSide(args.get("side") or base.side.value),
            size=int(args.get("size") or base.size),
            leverage=float(args.get("leverage") or base.leverage),
            order_type=OrderType(args.get("order_type") or base.order_type.value),
            account_equity_usd=float(args.get("account_equity_usd") or base.account_equity_usd),
            max_risk_pct=float(args.get("max_risk_pct") or base.max_risk_pct),
            max_slippage_bps=float(args.get("max_slippage_bps") or base.max_slippage_bps),
            dry_run=True,
            use_ai_explanation=False,
            scenario_override=scenario if scenario.is_active else base.scenario_override,
        )
        snap = await _fetch_live_snapshot(delta_client, trade.symbol, scenario=trade.scenario_override)
        evaluation, plan = await generate_plan_for_trade(
            request=trade,
            snapshot=snap,
            settings=settings,
            delta_client=delta_client,
        )
        ctx.suggested_trade = trade
        ctx.evaluation = evaluation
        ctx.execution_plan = plan
        ctx.traces.append(
            CopilotToolTrace(
                tool_name=name,
                summary=(
                    f"{trade.symbol} {trade.side.value.upper()} {trade.size} @ {trade.leverage:g}x -> "
                    f"{evaluation.decision.value} | Strategy: {plan.strategy.value} ({len(plan.slices)} slice(s))"
                ),
                data={
                    "decision": evaluation.decision.value,
                    "risk_score": evaluation.detected_signal.risk_score,
                    "strategy": plan.strategy.value,
                    "planned_size": plan.planned_size,
                    "net_savings_usd": plan.net_execution_savings_usd,
                },
            )
        )
        return {
            "decision": evaluation.decision.value,
            "risk_score": evaluation.detected_signal.risk_score,
            "regime": evaluation.detected_signal.regime,
            "triggers": evaluation.detected_signal.primary_triggers,
            "notional_usd": evaluation.detected_signal.notional_usd,
            "var_to_equity_pct": evaluation.detected_signal.var_to_equity_pct,
            "liquidation_distance_pct": evaluation.detected_signal.liquidation_distance_pct,
            "strategy": plan.strategy.value,
            "planned_size": plan.planned_size,
            "single_shot_slippage_bps": plan.single_shot_slippage_bps,
            "planned_slippage_bps": plan.planned_slippage_bps,
            "net_execution_savings_usd": plan.net_execution_savings_usd,
            "slice_count": len(plan.slices),
            "orderbook_imbalance": plan.orderbook_imbalance,
            "basis_divergence_bps": plan.basis_divergence_bps,
            "alerts": plan.alerts,
            "rationale": plan.rationale,
            "dry_run": True,
        }

    if name == "get_monitor_and_positions":
        poll_now = bool(args.get("poll_now", False))
        status = await monitor.poll_once() if poll_now else monitor.get_status()
        ctx.alerts = status.active_alerts
        positions_detail: list[dict[str, Any]] = []
        if settings.has_delta_credentials:
            try:
                raw_pos = await delta_client.get_margined_positions()
                positions_detail = [
                    {
                        "symbol": str(p.get("product_symbol") or p.get("symbol") or ""),
                        "size": _to_float(p.get("size")),
                        "entry_price": _to_float(p.get("entry_price")),
                        "liquidation_price": _to_float(p.get("liquidation_price")),
                    }
                    for p in raw_pos
                    if abs(_to_float(p.get("size"))) > 0
                ]
            except Exception as exc:
                positions_detail = [{"error": str(exc)}]
        ctx.traces.append(
            CopilotToolTrace(
                tool_name=name,
                summary=(
                    f"Monitor running={status.running}, polls={status.poll_count}, "
                    f"alerts={len(status.active_alerts)}, positions={len(positions_detail)}"
                ),
                data={"watched_symbols": status.watched_symbols, "alerts_count": len(status.active_alerts)},
            )
        )
        return {
            "running": status.running,
            "watched_symbols": status.watched_symbols,
            "poll_count": status.poll_count,
            "credentials_active": status.credentials_active,
            "clock_skew_seconds": status.clock_skew_seconds,
            "positions": positions_detail,
            "alerts": [a.model_dump(mode="json") for a in status.active_alerts[:8]],
        }

    if name == "manage_monitor":
        action = str(args.get("action") or "start")
        symbol = args.get("symbol")
        if action in ("add", "remove") and symbol:
            monitor.update_watchlist(str(symbol), action=action)
            status = await monitor.poll_once() if action == "add" else monitor.get_status()
        elif action == "start":
            status = monitor.start(symbols=[str(symbol)] if symbol else None)
        elif action == "stop":
            status = await monitor.stop()
        else:
            status = monitor.get_status()
        ctx.alerts = status.active_alerts
        ctx.traces.append(
            CopilotToolTrace(
                tool_name=name,
                summary=f"Monitor action '{action}'" + (f" ({str(symbol).upper()})" if symbol else "") + f" -> watching {status.watched_symbols}",
                data={"running": status.running, "watched_symbols": status.watched_symbols},
            )
        )
        return {"running": status.running, "watched_symbols": status.watched_symbols, "alerts_count": len(status.active_alerts)}

    return {"error": f"Unknown tool: {name}"}


def _extract_symbol(message: str, default_symbol: str) -> str:
    # Explicit option or perp ticker symbols (e.g. C-BTC-46000-171226, SOLUSD)
    opt_match = re.search(r"\b([CP]-[A-Z]{2,8}-\d+-\d{6})\b", message.upper())
    if opt_match:
        return opt_match.group(1)
    pair_match = re.search(r"\b([A-Z]{2,8}USD[T]?)\b", message.upper())
    if pair_match:
        return pair_match.group(1)
    lower = message.lower()
    for word, sym in KNOWN_SHORTHANDS.items():
        if re.search(rf"\b{word}\b", lower):
            return sym
    return default_symbol.upper()


def _parse_trade_overrides(message: str, base: EvaluateRequest) -> tuple[EvaluateRequest, bool]:
    """Parse explicit trade/scenario parameters from natural language."""
    lower = message.lower()
    changed = False

    symbol = _extract_symbol(message, base.symbol)
    if symbol != base.symbol:
        changed = True

    side = base.side
    if re.search(r"\b(sell(?:ing)?|short(?:ing)?)\b", lower):
        side = OrderSide.SELL
        changed = True
    elif re.search(r"\b(buy(?:ing)?|long(?:ing)?)\b", lower):
        side = OrderSide.BUY
        changed = True

    size = base.size
    size_match = re.search(r"\b(\d{1,6})\s*(?:contracts?|cts|lot|lots)\b", lower) or re.search(
        r"\b(?:size|qty|quantity|buy(?:ing)?|sell(?:ing)?|long(?:ing)?|short(?:ing)?)[\s:=]+(\d{1,6})\b", lower
    )
    if size_match:
        size = max(1, int(size_match.group(1)))
        changed = True

    leverage = base.leverage
    lev_match = re.search(r"\b(\d{1,3}(?:\.\d+)?)\s*x\b", lower) or re.search(
        r"\bleverage[\s:=]+(\d{1,3}(?:\.\d+)?)\b", lower
    )
    if lev_match:
        leverage = max(1.0, min(200.0, float(lev_match.group(1))))
        changed = True

    order_type = base.order_type
    if re.search(r"\b(limit|post[- ]?only|maker)\b", lower):
        order_type = OrderType.LIMIT
        changed = True
    elif re.search(r"\b(market|ioc|taker)\b", lower):
        order_type = OrderType.MARKET
        changed = True

    equity = base.account_equity_usd
    eq_match = re.search(r"\b(?:equity|balance|account)[\s:=]*\$?\s*(\d{2,9}(?:\.\d+)?)\b", lower)
    if eq_match:
        equity = max(50.0, float(eq_match.group(1)))
        changed = True

    max_slip = base.max_slippage_bps
    slip_match = re.search(r"\b(\d{1,3}(?:\.\d+)?)\s*bps\b", lower)
    if slip_match:
        max_slip = max(0.5, min(500.0, float(slip_match.group(1))))
        changed = True

    vol_shock = 0.0
    liq_haircut = 0.0
    price_shock = 0.0
    funding_override: Optional[float] = None

    vol_match = re.search(r"\bvol(?:atility)?\s*(?:shock|spike|up|by)?\s*\+?(\d{1,3})\s*%", lower)
    if vol_match:
        vol_shock = min(500.0, float(vol_match.group(1)))
        changed = True
    liq_match = re.search(
        r"\b(?:thin|haircut|liq(?:uidity)?|depth)\s*(?:book|drop|cut|haircut|by)?\s*(?:by\s+)?(\d{1,2})\s*%",
        lower,
    )
    if liq_match:
        liq_haircut = min(95.0, float(liq_match.group(1)))
        changed = True
    px_match = re.search(r"\b(?:price|mark)\s*(drop|crash|down|fall|dump|up|pump|spike)\s*(\d{1,2})\s*%", lower)
    if px_match:
        sign = -1.0 if px_match.group(1) in ("drop", "crash", "down", "fall", "dump") else 1.0
        price_shock = sign * min(50.0, float(px_match.group(2)))
        changed = True
    if "funding spike" in lower:
        funding_override = 0.09
        changed = True

    scenario = MarketScenarioOverride(
        volatility_shock_pct=vol_shock,
        liquidity_haircut_pct=liq_haircut,
        funding_rate_override_pct=funding_override,
        mark_price_shock_pct=price_shock,
    )
    active_scenario = scenario if scenario.is_active else base.scenario_override

    trade = EvaluateRequest(
        symbol=symbol,
        side=side,
        size=size,
        leverage=leverage,
        order_type=order_type,
        account_equity_usd=equity,
        max_risk_pct=base.max_risk_pct,
        max_slippage_bps=max_slip,
        dry_run=True,
        scenario_override=active_scenario,
    )
    return trade, changed


async def _run_local_copilot(
    request: CopilotChatRequest,
    settings: Settings,
    delta_client: DeltaExchangeClient,
    monitor: BackgroundDeltaHandler,
    note: Optional[str] = None,
) -> CopilotChatResponse:
    """Deterministic tool-grounded copilot used when LLM_API_KEY is unset or unavailable."""
    ctx = _ToolContext()
    msg = request.message.strip()
    lower = msg.lower()
    base_trade = request.current_trade or EvaluateRequest()
    symbol = _extract_symbol(msg, base_trade.symbol)

    # Intent 1: Monitor management (explicit start/stop/watch/unwatch commands)
    if any(k in lower for k in ("stop monitor", "pause monitor", "disable monitor")):
        data = await _execute_tool("manage_monitor", {"action": "stop"}, settings, delta_client, monitor, base_trade, ctx)
        reply = (
            f"Background Delta handler **stopped** (watchlist preserved: `{', '.join(data['watched_symbols'])}`). "
            "You can still poll on demand or restart it anytime."
        )
        return CopilotChatResponse(
            reply=reply,
            provider="local_copilot",
            model="deterministic-quant-v1",
            tool_traces=ctx.traces,
            alerts=ctx.alerts,
            note=note,
        )

    is_status_query = any(k in lower for k in ("position", "alert", "watchdog", "health", "clock skew", "status"))
    is_watch_cmd = (
        "start monitor" in lower
        or re.search(r"\b(?:unwatch|watch|track)\s+", lower) is not None
    )
    if is_watch_cmd and not is_status_query:
        if "start monitor" in lower:
            await _execute_tool("manage_monitor", {"action": "start"}, settings, delta_client, monitor, base_trade, ctx)
            status = await _execute_tool("get_monitor_and_positions", {"poll_now": True}, settings, delta_client, monitor, base_trade, ctx)
        elif re.search(r"\bunwatch\s+", lower):
            await _execute_tool("manage_monitor", {"action": "remove", "symbol": symbol}, settings, delta_client, monitor, base_trade, ctx)
            status = await _execute_tool("get_monitor_and_positions", {"poll_now": False}, settings, delta_client, monitor, base_trade, ctx)
        else:
            await _execute_tool("manage_monitor", {"action": "add", "symbol": symbol}, settings, delta_client, monitor, base_trade, ctx)
            status = await _execute_tool("get_monitor_and_positions", {"poll_now": False}, settings, delta_client, monitor, base_trade, ctx)
        alert_line = (
            f"Latest alert: **{status['alerts'][0]['kind']}** on `{status['alerts'][0]['symbol']}` — {status['alerts'][0]['message']}"
            if status["alerts"]
            else "No anomaly alerts triggered on this poll."
        )
        reply = (
            f"Background Delta handler is now watching **`{', '.join(status['watched_symbols'])}`** "
            f"(running: `{status['running']}`, polls: `{status['poll_count']}`). {alert_line}"
        )
        return CopilotChatResponse(
            reply=reply,
            provider="local_copilot",
            model="deterministic-quant-v1",
            tool_traces=ctx.traces,
            alerts=ctx.alerts,
            note=note,
        )

    # Intent 2: Positions / alerts / watchdog check
    if is_status_query:
        status = await _execute_tool(
            "get_monitor_and_positions",
            {"poll_now": ("poll" in lower or "refresh" in lower or monitor.poll_count == 0)},
            settings,
            delta_client,
            monitor,
            base_trade,
            ctx,
        )
        pos_text = (
            f"`{len(status['positions'])}` open margined position(s)"
            if status["credentials_active"]
            else "API credentials not configured (public market mode)"
        )
        alert_text = (
            "\n".join(f"- [{a['severity'].upper()}] `{a['symbol']}` ({a['kind']}): {a['message']}" for a in status["alerts"][:4])
            if status["alerts"]
            else "- No active anomaly alerts."
        )
        reply = (
            f"**Monitor Status:** running=`{status['running']}`, watching `{', '.join(status['watched_symbols'])}`, "
            f"polls=`{status['poll_count']}`, positions={pos_text}.\n{alert_text}"
        )
        return CopilotChatResponse(
            reply=reply,
            provider="local_copilot",
            model="deterministic-quant-v1",
            tool_traces=ctx.traces,
            alerts=ctx.alerts,
            note=note,
        )

    # Intent 3: List top perps or options
    if any(k in lower for k in ("top ", "list ", "best option", "active option", "active perp", "what options")):
        ctype = "call_options,put_options" if "option" in lower else "perpetual_futures"
        data = await _execute_tool(
            "list_top_products",
            {"contract_types": ctype, "limit": 6},
            settings,
            delta_client,
            monitor,
            base_trade,
            ctx,
        )
        lines = [
            f"- `{p['symbol']}` — mark ${p['mark_price']:,.2f}, 24h turnover ${p['turnover_usd']:,.0f}"
            + (f", IV {p['mark_iv'] * 100:.1f}%" if p.get("mark_iv") else "")
            for p in data["products"]
        ]
        reply = f"Top live Delta **{ctype}** contracts by 24h turnover:\n" + "\n".join(lines)
        return CopilotChatResponse(
            reply=reply,
            provider="local_copilot",
            model="deterministic-quant-v1",
            tool_traces=ctx.traces,
            note=note,
        )

    # Intent 4: Pure market snapshot query
    market_only = any(k in lower for k in ("price", "spread", "funding", "basis", "imbalance", "orderbook", "book", "iv", "greek")) and not any(
        k in lower for k in ("size", "slice", "twap", "iceberg", "optimize", "slippage", "risk", "risky", "evaluate", "buy", "sell", "long", "short", "stress", "shock", "thin", "hedge")
    )
    if market_only:
        data = await _execute_tool("get_live_market", {"symbol": symbol}, settings, delta_client, monitor, base_trade, ctx)
        iv_part = f" | Mark IV: `{data['mark_iv'] * 100:.1f}%`" if data.get("mark_iv") else ""
        reply = (
            f"**{data['symbol']}** live snapshot: Mark `${data['mark_price']:,.2f}` | Spot `${data['spot_price']:,.2f}` "
            f"| Basis `{data['basis_divergence_bps']:+.1f} bps` | Spread `{data['spread_bps']:.2f} bps` | "
            f"L2 Imbalance `{data['orderbook_imbalance']:+.2f}` | 8h Funding `{data['funding_rate_8h_pct']:+.4f}%` "
            f"(`{data['annualized_funding_pct']:+.1f}%` ann.){iv_part}."
        )
        return CopilotChatResponse(
            reply=reply,
            provider="local_copilot",
            model="deterministic-quant-v1",
            tool_traces=ctx.traces,
            note=note,
        )

    # Intent 5 (Default): Evaluate risk + build smart slippage-minimizing execution plan
    parsed_trade, _ = _parse_trade_overrides(msg, base_trade)
    args: dict[str, Any] = {
        "symbol": parsed_trade.symbol,
        "side": parsed_trade.side.value,
        "size": parsed_trade.size,
        "leverage": parsed_trade.leverage,
        "order_type": parsed_trade.order_type.value,
        "account_equity_usd": parsed_trade.account_equity_usd,
        "max_risk_pct": parsed_trade.max_risk_pct,
        "max_slippage_bps": parsed_trade.max_slippage_bps,
    }
    if parsed_trade.scenario_override and parsed_trade.scenario_override.is_active:
        sc = parsed_trade.scenario_override
        args["volatility_shock_pct"] = sc.volatility_shock_pct
        args["liquidity_haircut_pct"] = sc.liquidity_haircut_pct
        args["mark_price_shock_pct"] = sc.mark_price_shock_pct
        if sc.funding_rate_override_pct is not None:
            args["funding_rate_override_pct"] = sc.funding_rate_override_pct

    res = await _execute_tool(
        "evaluate_and_optimize_trade",
        args,
        settings,
        delta_client,
        monitor,
        base_trade,
        ctx,
    )
    extra_alerts = f"\nMicrostructure notes: {res['alerts'][0]}" if res["alerts"] else ""
    reply = (
        f"**{res['decision']}** (risk `{res['risk_score']}/100`, regime `{res['regime']}`) on "
        f"`{parsed_trade.symbol}` {parsed_trade.side.value.upper()} `{parsed_trade.size}` cts @ `{parsed_trade.leverage:g}x`.\n"
        f"**Execution Strategy:** `{res['strategy']}` — {res['slice_count']} dry-run slice(s), planned size `{res['planned_size']}` cts. "
        f"Slippage moves `{res['single_shot_slippage_bps']:.2f} → {res['planned_slippage_bps']:.2f} bps`, "
        f"est. net savings **`${res['net_execution_savings_usd']:,.2f}`** (fees + impact).\n"
        f"{res['rationale']}{extra_alerts}"
    )
    return CopilotChatResponse(
        reply=reply,
        provider="local_copilot",
        model="deterministic-quant-v1",
        suggested_trade=ctx.suggested_trade,
        evaluation=ctx.evaluation,
        execution_plan=ctx.execution_plan,
        tool_traces=ctx.traces,
        alerts=ctx.alerts,
        note=note,
    )


async def chat_with_copilot(
    request: CopilotChatRequest,
    settings: Settings,
    delta_client: DeltaExchangeClient,
    monitor: BackgroundDeltaHandler,
    transport: Optional[httpx.AsyncBaseTransport] = None,
    ai_router: Optional[AIRouter] = None,
) -> CopilotChatResponse:
    """Handle a chat request via fast multi-provider AI auto-routing, falling back to local copilot."""
    if not settings.has_llm_credentials and not (ai_router and ai_router.has_routes):
        return await _run_local_copilot(
            request=request,
            settings=settings,
            delta_client=delta_client,
            monitor=monitor,
            note="Running local tool-grounded copilot (set SARVAM_API_KEY / GROQ_API_KEY / GEMINI_API_KEY / LLM_API_KEY in .env).",
        )

    owns_router = ai_router is None
    router = ai_router or AIRouter(settings=settings, transport=transport)
    ctx = _ToolContext()
    tier = classify_routing_tier(request.message)
    messages: list[dict[str, Any]] = [{"role": "system", "content": SYSTEM_PROMPT}]
    if request.current_trade is not None:
        messages.append(
            {
                "role": "system",
                "content": f"Active dashboard order parameters: {request.current_trade.model_dump_json()}",
            }
        )
    for item in request.history[-10:]:
        messages.append({"role": item.role, "content": item.content})
    messages.append({"role": "user", "content": request.message})

    total_latency_ms = 0.0
    failover_used = False
    all_attempted: list[str] = []

    try:
        for round_idx in range(4):
            # Stay on fast non-thinking routes first; adaptive EWMA handles speed
            step_tier = tier if round_idx <= 1 else "reasoning"
            result = await router.complete(
                messages=messages,
                tier=step_tier,
                tools=COPILOT_TOOLS,
                tool_choice="auto",
                temperature=0.2,
                max_total_seconds=settings.ai_max_total_timeout_seconds,
            )
            total_latency_ms = round(total_latency_ms + result.latency_ms, 1)
            failover_used = failover_used or result.failover_used
            for rid in result.attempted_routes:
                if rid not in all_attempted:
                    all_attempted.append(rid)

            if not result.tool_calls:
                reply = result.content.strip()
                if not reply:
                    raise ValueError("AI router returned empty assistant content")
                return CopilotChatResponse(
                    reply=reply,
                    provider=result.provider,
                    model=result.model,
                    routing_tier=tier,
                    latency_ms=total_latency_ms,
                    failover_used=failover_used,
                    attempted_routes=all_attempted,
                    suggested_trade=ctx.suggested_trade,
                    evaluation=ctx.evaluation,
                    execution_plan=ctx.execution_plan,
                    tool_traces=ctx.traces,
                    alerts=ctx.alerts,
                )

            messages.append(result.raw_message)
            for call in result.tool_calls:
                fn = call.get("function") or {}
                fn_name = str(fn.get("name") or "")
                raw_args = fn.get("arguments") or "{}"
                try:
                    parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
                except ValueError:
                    parsed_args = {}
                try:
                    tool_result = await _execute_tool(
                        name=fn_name,
                        args=parsed_args,
                        settings=settings,
                        delta_client=delta_client,
                        monitor=monitor,
                        current_trade=request.current_trade,
                        ctx=ctx,
                    )
                except Exception as exc:
                    tool_result = {"error": str(exc)}
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.get("id", fn_name),
                        "content": json.dumps(tool_result),
                    }
                )

        raise RuntimeError("AI tool-calling loop reached max iterations without final reply.")
    except Exception as exc:
        logger.warning("AI router copilot failed (%s); falling back to local tool-grounded copilot.", exc)
        return await _run_local_copilot(
            request=request,
            settings=settings,
            delta_client=delta_client,
            monitor=monitor,
            note=f"AI routes unavailable ({type(exc).__name__}); answered via local tool-grounded copilot.",
        )
    finally:
        if owns_router:
            await router.close()
