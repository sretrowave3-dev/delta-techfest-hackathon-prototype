"""Smart order slicing, post-only maker pricing, and L2 microstructure optimizer."""

from __future__ import annotations

import math
import time
from datetime import datetime, timezone
from typing import Optional

from config import Settings
from delta_client import DeltaExchangeClient
from model_engine import (
    _format_limit_price,
    _notional_per_contract,
    _round_to_tick,
    walk_orderbook,
)
from schemas import (
    DecisionType,
    DeltaOrderSpec,
    EvaluateRequest,
    EvaluationResponse,
    ExecutionPlan,
    ExecutionSlice,
    ExecutionStrategy,
    MarketSnapshot,
    OrderbookLevelSummary,
    OrderSide,
    OrderType,
    SignedHeadersPreview,
)


def compute_orderbook_imbalance(snapshot: MarketSnapshot, depth_levels: int = 8) -> float:
    """Return L2 bid-vs-ask size imbalance in [-1, +1] (+1 = bid heavy, -1 = ask heavy)."""
    bid_sum = sum(lvl.size for lvl in snapshot.top_bids[:depth_levels])
    ask_sum = sum(lvl.size for lvl in snapshot.top_asks[:depth_levels])
    total = bid_sum + ask_sum
    if total <= 0:
        return 0.0
    return round((bid_sum - ask_sum) / total, 4)


def compute_liquidity_cliff_bps(
    levels: list[OrderbookLevelSummary],
    mid_price: float,
    side: OrderSide,
    min_gap_bps: float = 8.0,
) -> Optional[float]:
    """Detect distance in bps to the first thin-pocket price gap inside visible L2 levels."""
    if len(levels) < 2 or mid_price <= 0:
        return None
    for prev_lvl, next_lvl in zip(levels, levels[1:]):
        gap_bps = abs(next_lvl.price - prev_lvl.price) / mid_price * 10_000.0
        if gap_bps >= min_gap_bps:
            dist_bps = abs(prev_lvl.price - mid_price) / mid_price * 10_000.0
            return round(dist_bps, 2)
    return None


def compute_basis_divergence_bps(snapshot: MarketSnapshot) -> float:
    """Compute mark-vs-spot basis in basis points (positive = perp trading rich to spot)."""
    if snapshot.spot_price <= 0:
        return 0.0
    return round(((snapshot.mark_price - snapshot.spot_price) / snapshot.spot_price) * 10_000.0, 2)


def _safe_post_only_price(snapshot: MarketSnapshot, side: OrderSide) -> str:
    """Compute a tick-rounded limit price guaranteed not to cross the opposite quote.

    Delta Exchange rejects post-only orders that would immediately match with
    `immediate_execution_post_only`. Stepping one tick inside wide spreads improves
    fill odds while strictly clamping away from the opposite top-of-book quote.
    """
    tick = snapshot.tick_size if snapshot.tick_size > 0 else 0.5
    best_bid = snapshot.best_bid
    best_ask = snapshot.best_ask

    if best_bid <= 0 or best_ask <= 0 or best_ask <= best_bid:
        anchor = snapshot.mark_price - tick if side == OrderSide.BUY else snapshot.mark_price + tick
        return _format_limit_price(max(tick, anchor), tick)

    spread = best_ask - best_bid
    if side == OrderSide.BUY:
        candidate = best_bid + tick if spread >= 2.0 * tick else best_bid
        safe_price = min(candidate, best_ask - tick)
        safe_price = max(tick, _round_to_tick(safe_price, tick))
        if safe_price >= best_ask:
            safe_price = max(tick, best_bid)
        return _format_limit_price(safe_price, tick)

    candidate = best_ask - tick if spread >= 2.0 * tick else best_ask
    safe_price = max(candidate, best_bid + tick)
    safe_price = max(tick, _round_to_tick(safe_price, tick))
    if safe_price <= best_bid:
        safe_price = best_ask
    return _format_limit_price(safe_price, tick)


def _split_contracts(total_size: int, num_slices: int) -> list[int]:
    """Split an integer contract count into `num_slices` positive slices summing exactly to `total_size`."""
    count = max(1, min(num_slices, total_size))
    base, remainder = divmod(total_size, count)
    return [base + (1 if idx < remainder else 0) for idx in range(count)]


def _estimate_replenished_slippage(
    levels: list[OrderbookLevelSummary],
    slice_sizes: list[int],
    mid_price: float,
    side: OrderSide,
    order_type: OrderType,
    limit_price: Optional[float],
    replenishment_ratio: float = 0.60,
) -> tuple[float, list[float]]:
    """Simulate sequential slice impact assuming partial L2 book replenishment between intervals."""
    if not slice_sizes or mid_price <= 0:
        return 0.0, []
    total_qty = sum(slice_sizes)
    if total_qty <= 0:
        return 0.0, [0.0 for _ in slice_sizes]

    # Maintain mutable remaining sizes per visible level
    working_sizes = [lvl.size for lvl in levels]
    initial_sizes = [lvl.size for lvl in levels]
    slice_slips: list[float] = []
    weighted_slip = 0.0

    for idx, qty in enumerate(slice_sizes):
        if idx > 0:
            for i in range(len(working_sizes)):
                consumed = initial_sizes[i] - working_sizes[i]
                working_sizes[i] = min(initial_sizes[i], working_sizes[i] + consumed * replenishment_ratio)

        temp_levels = [
            OrderbookLevelSummary(
                price=lvl.price,
                size=round(max(0.0, working_sizes[i]), 6),
                cumulative_size=lvl.cumulative_size,
                notional_usd=lvl.notional_usd,
            )
            for i, lvl in enumerate(levels)
            if working_sizes[i] > 1e-6
        ]
        _, slip_bps, _, _ = walk_orderbook(
            levels=temp_levels,
            size=qty,
            mid_price=mid_price,
            side=side,
            order_type=order_type,
            limit_price=limit_price,
        )
        slice_slips.append(slip_bps)
        weighted_slip += slip_bps * qty

        # Consume liquidity taken by this slice (aggressive taker orders deplete visible book)
        if order_type == OrderType.MARKET:
            rem = float(qty)
            for i in range(len(working_sizes)):
                if rem <= 1e-9:
                    break
                take = min(rem, working_sizes[i])
                working_sizes[i] -= take
                rem -= take

    return round(weighted_slip / total_qty, 2), slice_slips


def build_execution_plan(
    request: EvaluateRequest,
    evaluation: EvaluationResponse,
    settings: Settings,
    delta_client: DeltaExchangeClient,
    max_slices: int = 6,
    slice_interval_seconds: Optional[int] = None,
    maker_fee_bps: Optional[float] = None,
    taker_fee_bps: Optional[float] = None,
    prefer_maker: bool = True,
) -> ExecutionPlan:
    """Create a slippage-minimizing execution plan grounded in live Delta L2 depth."""
    snapshot = evaluation.market_snapshot
    signal = evaluation.detected_signal
    decision = evaluation.decision

    maker_bps = settings.default_maker_fee_bps if maker_fee_bps is None else maker_fee_bps
    taker_bps = settings.default_taker_fee_bps if taker_fee_bps is None else taker_fee_bps

    levels = snapshot.top_asks if request.side == OrderSide.BUY else snapshot.top_bids
    mid_price = (
        (snapshot.best_bid + snapshot.best_ask) / 2.0
        if (snapshot.best_bid > 0 and snapshot.best_ask > 0)
        else snapshot.mark_price
    )
    notional_per_unit = _notional_per_contract(snapshot)
    planned_size = signal.recommended_size_contracts
    requested_notional = request.size * notional_per_unit
    planned_notional = planned_size * notional_per_unit

    imbalance = compute_orderbook_imbalance(snapshot)
    basis_bps = compute_basis_divergence_bps(snapshot)
    is_option = "option" in snapshot.contract_type.lower()
    cliff_threshold_bps = 100.0 if is_option else 8.0
    liquidity_cliff_bps = compute_liquidity_cliff_bps(levels, mid_price, request.side, min_gap_bps=cliff_threshold_bps)

    # Single-shot baseline slippage for the planned quantity (fair apples-to-apples comparison)
    eval_qty = planned_size if planned_size >= 1 else request.size
    eval_notional = eval_qty * notional_per_unit
    _, single_shot_slip_bps, single_exhausted, fillable_contracts = walk_orderbook(
        levels=levels,
        size=eval_qty,
        mid_price=mid_price,
        side=request.side,
        order_type=OrderType.MARKET,
        limit_price=None,
    )

    alerts: list[str] = []
    wide_spread_threshold = 150.0 if is_option else 8.0
    if snapshot.spread_bps >= wide_spread_threshold:
        alerts.append(
            f"Wide spread detected ({snapshot.spread_bps:.1f} bps); post-only maker placement avoids paying half-spread."
        )
    if liquidity_cliff_bps is not None:
        alerts.append(
            f"Thin liquidity pocket starts {liquidity_cliff_bps:.1f} bps from mid; large market sweeps risk tail slippage."
        )
    if abs(imbalance) >= 0.45:
        pressure = "ask-heavy (downside flow)" if imbalance < 0 else "bid-heavy (upside flow)"
        if (request.side == OrderSide.BUY and imbalance > 0.45) or (request.side == OrderSide.SELL and imbalance < -0.45):
            alerts.append(
                f"Orderbook imbalance {imbalance:+.2f} ({pressure}) aligns with your side — queue competition may widen fills."
            )
        else:
            alerts.append(
                f"Orderbook imbalance {imbalance:+.2f} ({pressure}) opposes your side — resting bids/asks may fill passively."
            )
    if abs(basis_bps) >= 25.0:
        side_note = "rich to spot" if basis_bps > 0 else "cheap to spot"
        alerts.append(f"Mark-vs-spot basis divergence is {basis_bps:+.1f} bps ({side_note}).")
    if signal.funding_cost_24h_usd > 0 and signal.funding_cost_24h_usd >= max(1.0, request.account_equity_usd * 0.002):
        alerts.append(
            f"Adverse 24h funding carry estimate: ${signal.funding_cost_24h_usd:,.2f} paid by {request.side.value.upper()}."
        )
    elif signal.funding_cost_24h_usd < 0:
        alerts.append(
            f"Favorable 24h funding carry estimate: ${abs(signal.funding_cost_24h_usd):,.2f} earned by {request.side.value.upper()}."
        )

    if decision == DecisionType.BLOCK or planned_size < 1:
        single_shot_fee_usd = round(requested_notional * (taker_bps / 10_000.0), 2)
        return ExecutionPlan(
            symbol=snapshot.symbol,
            strategy=ExecutionStrategy.BLOCKED,
            side=request.side,
            requested_size=request.size,
            planned_size=0,
            risk_decision=decision,
            single_shot_slippage_bps=signal.orderbook_slippage_bps,
            planned_slippage_bps=0.0,
            slippage_savings_bps=signal.orderbook_slippage_bps,
            slippage_savings_usd=round(requested_notional * (signal.orderbook_slippage_bps / 10_000.0), 2),
            maker_fee_bps=maker_bps,
            taker_fee_bps=taker_bps,
            single_shot_fee_usd=single_shot_fee_usd,
            planned_fee_usd=0.0,
            fee_delta_usd=single_shot_fee_usd,
            net_execution_savings_usd=round(
                requested_notional * (signal.orderbook_slippage_bps / 10_000.0) + single_shot_fee_usd, 2
            ),
            single_shot_all_in_bps=round(signal.orderbook_slippage_bps + taker_bps, 2),
            planned_all_in_bps=0.0,
            orderbook_imbalance=imbalance,
            liquidity_cliff_bps=liquidity_cliff_bps,
            basis_divergence_bps=basis_bps,
            funding_drag_24h_usd=signal.funding_cost_24h_usd,
            estimated_duration_seconds=0,
            rationale=(
                f"Execution blocked by pre-trade risk guard on {snapshot.symbol}. "
                "No child orders were generated; reduce leverage, size, or add margin before retrying."
            ),
            alerts=alerts,
            slices=[],
            dry_run=True,
            executed=False,
            execution_status="BLOCKED_NO_SLICES",
            generated_at=datetime.now(timezone.utc),
        )

    visible_top_depth = sum(lvl.size for lvl in levels[:5]) if levels else 0.0
    depth_share = (planned_size / max(visible_top_depth, 1.0)) if visible_top_depth > 0 else 1.0
    post_only_price_str = _safe_post_only_price(snapshot, request.side)
    post_only_price = float(post_only_price_str)

    # Calculate passive maker slippage relative to mid (can be 0.0 bps when resting inside/at bid/ask)
    if request.side == OrderSide.BUY:
        maker_slip_bps = max(0.0, round(((post_only_price - mid_price) / max(mid_price, 1e-6)) * 10_000.0, 2))
    else:
        maker_slip_bps = max(0.0, round(((mid_price - post_only_price) / max(mid_price, 1e-6)) * 10_000.0, 2))

    taker_all_in_bps = single_shot_slip_bps + taker_bps
    maker_all_in_bps = maker_slip_bps + maker_bps

    needs_slicing = (
        planned_size >= 2
        and (
            single_exhausted
            or single_shot_slip_bps > max(1.5, request.max_slippage_bps * 0.55)
            or depth_share > 0.35
            or (liquidity_cliff_bps is not None and single_shot_slip_bps >= liquidity_cliff_bps)
        )
    )

    use_maker = prefer_maker and (
        request.order_type == OrderType.LIMIT
        or snapshot.spread_bps >= wide_spread_threshold
        or taker_all_in_bps > maker_all_in_bps + 2.0
    )

    if needs_slicing and use_maker:
        strategy = ExecutionStrategy.ICEBERG_MAKER
    elif needs_slicing:
        strategy = ExecutionStrategy.TWAP_SLICE
    elif use_maker:
        strategy = ExecutionStrategy.POST_ONLY_MAKER
    else:
        strategy = ExecutionStrategy.SINGLE_TAKER

    # Determine optimal slice count & interval
    if strategy in (ExecutionStrategy.TWAP_SLICE, ExecutionStrategy.ICEBERG_MAKER):
        depth_target = max(1.0, visible_top_depth * 0.25) if visible_top_depth > 0 else float(planned_size)
        est_slices = max(2, math.ceil(planned_size / depth_target))
        if single_shot_slip_bps > request.max_slippage_bps:
            slip_slices = math.ceil(single_shot_slip_bps / max(request.max_slippage_bps * 0.5, 1.0))
            est_slices = max(est_slices, slip_slices)
        num_slices = min(max_slices, est_slices, planned_size)
        if slice_interval_seconds is not None:
            interval_sec = slice_interval_seconds
        else:
            interval_sec = 20 if snapshot.estimated_daily_vol_pct >= 5.0 else 35
    else:
        num_slices = 1
        interval_sec = 0

    slice_sizes = _split_contracts(planned_size, num_slices)
    is_maker_strategy = strategy in (ExecutionStrategy.POST_ONLY_MAKER, ExecutionStrategy.ICEBERG_MAKER)
    child_order_type = OrderType.LIMIT if is_maker_strategy else OrderType.MARKET
    child_tif = "gtc" if is_maker_strategy else "ioc"
    child_post_only = is_maker_strategy
    child_limit_price = post_only_price if is_maker_strategy else None

    if is_maker_strategy:
        planned_slip_bps = maker_slip_bps
        slice_slips = [maker_slip_bps for _ in slice_sizes]
        planned_fee_bps = maker_bps
    else:
        planned_slip_bps, slice_slips = _estimate_replenished_slippage(
            levels=levels,
            slice_sizes=slice_sizes,
            mid_price=mid_price,
            side=request.side,
            order_type=OrderType.MARKET,
            limit_price=None,
            replenishment_ratio=0.60,
        )
        planned_fee_bps = taker_bps

    ts_tag = int(time.time())
    slices: list[ExecutionSlice] = []
    for idx, qty in enumerate(slice_sizes):
        target_price_str = post_only_price_str if is_maker_strategy else None
        spec = DeltaOrderSpec(
            product_id=snapshot.product_id,
            size=qty,
            side=request.side.value,
            order_type=child_order_type.value,
            limit_price=target_price_str,
            time_in_force=child_tif,
            post_only=True if child_post_only else None,
            reduce_only=False,
            client_order_id=f"dg_{snapshot.symbol}_s{idx + 1}_{ts_tag}",
        )
        raw_json = spec.model_dump(exclude_none=True)
        preview = SignedHeadersPreview(**delta_client.preview_order_signature(raw_json))
        slices.append(
            ExecutionSlice(
                slice_index=idx + 1,
                size=qty,
                order_type=child_order_type.value,
                time_in_force=child_tif,
                post_only=child_post_only,
                target_price=target_price_str,
                delay_seconds=idx * interval_sec,
                est_slippage_bps=slice_slips[idx],
                notional_usd=round(qty * notional_per_unit, 2),
                delta_order=raw_json,
                signed_headers_preview=preview,
            )
        )

    slippage_savings_bps = round(max(0.0, single_shot_slip_bps - planned_slip_bps), 2)
    slippage_savings_usd = round(eval_notional * (slippage_savings_bps / 10_000.0), 2)
    single_shot_fee_usd = round(eval_notional * (taker_bps / 10_000.0), 2)
    planned_fee_usd = round(eval_notional * (planned_fee_bps / 10_000.0), 2)
    fee_delta_usd = round(single_shot_fee_usd - planned_fee_usd, 2)
    net_savings_usd = round(slippage_savings_usd + fee_delta_usd, 2)
    est_duration = (len(slices) - 1) * interval_sec

    if strategy == ExecutionStrategy.ICEBERG_MAKER:
        rationale = (
            f"Split {planned_size} {snapshot.symbol} contracts into {len(slices)} post-only maker slices "
            f"every {interval_sec}s pegged at {post_only_price_str} (non-crossing to avoid immediate_execution_post_only). "
            f"Estimated all-in cost drops from {taker_all_in_bps:.2f} bps to {planned_slip_bps + planned_fee_bps:.2f} bps "
            f"(~${net_savings_usd:,.2f} saved vs single taker sweep; passive queue fill uncertainty applies)."
        )
    elif strategy == ExecutionStrategy.TWAP_SLICE:
        rationale = (
            f"Split {planned_size} {snapshot.symbol} contracts into {len(slices)} IOC TWAP slices every {interval_sec}s "
            f"(60% book replenishment assumption). Cuts estimated L2 impact from {single_shot_slip_bps:.2f} bps "
            f"to {planned_slip_bps:.2f} bps (~${slippage_savings_usd:,.2f} slippage saved)."
        )
    elif strategy == ExecutionStrategy.POST_ONLY_MAKER:
        rationale = (
            f"Route {planned_size} {snapshot.symbol} contracts as a single post-only limit order at {post_only_price_str} "
            f"(tick-safe, non-crossing). Saves ~{taker_all_in_bps - (planned_slip_bps + planned_fee_bps):.2f} bps all-in "
            f"(~${net_savings_usd:,.2f}) vs crossing the spread as taker."
        )
    else:
        rationale = (
            f"Book absorbs {planned_size} {snapshot.symbol} contracts cleanly at {single_shot_slip_bps:.2f} bps slippage "
            f"({depth_share * 100:.1f}% of top-5 visible levels). Single IOC market order minimizes adverse-selection delay."
        )

    if decision == DecisionType.RESIZE:
        alerts.insert(
            0,
            f"Risk guard already resized order from {request.size} to {planned_size} contracts before execution slicing.",
        )

    return ExecutionPlan(
        symbol=snapshot.symbol,
        strategy=strategy,
        side=request.side,
        requested_size=request.size,
        planned_size=planned_size,
        risk_decision=decision,
        single_shot_slippage_bps=single_shot_slip_bps,
        planned_slippage_bps=planned_slip_bps,
        slippage_savings_bps=slippage_savings_bps,
        slippage_savings_usd=slippage_savings_usd,
        maker_fee_bps=maker_bps,
        taker_fee_bps=taker_bps,
        single_shot_fee_usd=single_shot_fee_usd,
        planned_fee_usd=planned_fee_usd,
        fee_delta_usd=fee_delta_usd,
        net_execution_savings_usd=net_savings_usd,
        single_shot_all_in_bps=round(taker_all_in_bps, 2),
        planned_all_in_bps=round(planned_slip_bps + planned_fee_bps, 2),
        orderbook_imbalance=imbalance,
        liquidity_cliff_bps=liquidity_cliff_bps,
        basis_divergence_bps=basis_bps,
        funding_drag_24h_usd=signal.funding_cost_24h_usd,
        replenishment_assumption_pct=60.0,
        estimated_duration_seconds=est_duration,
        rationale=rationale,
        alerts=alerts,
        slices=slices,
        dry_run=True,
        executed=False,
        execution_status="PLAN_READY_DRY_RUN",
        generated_at=datetime.now(timezone.utc),
    )


async def generate_plan_for_trade(
    request: EvaluateRequest,
    snapshot: MarketSnapshot,
    settings: Settings,
    delta_client: DeltaExchangeClient,
    max_slices: int = 6,
    slice_interval_seconds: Optional[int] = None,
    maker_fee_bps: Optional[float] = None,
    taker_fee_bps: Optional[float] = None,
    prefer_maker: bool = True,
    ai_router=None,
) -> tuple[EvaluationResponse, ExecutionPlan]:
    """Run risk evaluation in forced dry-run mode and construct the execution plan."""
    from model_engine import evaluate_trade

    safe_request = request.model_copy(update={"dry_run": True, "use_ai_explanation": False})
    evaluation = await evaluate_trade(
        request=safe_request,
        snapshot=snapshot,
        settings=settings,
        delta_client=delta_client,
        ai_router=ai_router,
    )
    plan = build_execution_plan(
        request=safe_request,
        evaluation=evaluation,
        settings=settings,
        delta_client=delta_client,
        max_slices=max_slices,
        slice_interval_seconds=slice_interval_seconds,
        maker_fee_bps=maker_fee_bps,
        taker_fee_bps=taker_fee_bps,
        prefer_maker=prefer_maker,
    )
    return evaluation, plan
