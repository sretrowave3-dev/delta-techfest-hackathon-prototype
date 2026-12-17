"""Async background Delta Exchange monitor, anomaly watchdog, and guarded executor."""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections import deque
from datetime import datetime, timezone
from typing import Any, Optional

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
    BackgroundMonitorStatus,
    ExecutePlanRequest,
    ExecutePlanResponse,
    MarketHealthState,
    MonitorAlert,
    OrderSide,
)

logger = logging.getLogger(__name__)


class BackgroundDeltaHandler:
    """Monitors live Delta L2 liquidity, basis, funding, and open positions in the background.

    Strictly plan-only / dry-run by default. Never submits live orders automatically.
    """

    def __init__(
        self,
        settings: Settings,
        delta_client: DeltaExchangeClient,
        telegram_notifier: Optional[Any] = None,
    ) -> None:
        self.settings = settings
        self.delta_client = delta_client
        self.telegram_notifier = telegram_notifier
        self._notify_tasks: set[asyncio.Task[Any]] = set()
        self.interval_seconds: float = float(settings.monitor_interval_seconds)
        self.watched_symbols: list[str] = self._parse_default_symbols(settings.monitor_default_symbols)

        self._task: Optional[asyncio.Task[None]] = None
        self._stop_event = asyncio.Event()
        self._poll_lock = asyncio.Lock()

        self.poll_count: int = 0
        self.last_poll_at: Optional[datetime] = None
        self.last_error: Optional[str] = None
        self.positions_count: int = 0

        self._market_states: dict[str, MarketHealthState] = {}
        self._spread_history: dict[str, deque[float]] = {}
        self._depth_history: dict[str, deque[float]] = {}
        self._alerts: deque[MonitorAlert] = deque(maxlen=50)
        self._last_alert_ts: dict[str, float] = {}

    @staticmethod
    def _parse_default_symbols(raw: str) -> list[str]:
        symbols: list[str] = []
        for token in raw.split(","):
            sym = token.strip().upper()
            if sym and sym not in symbols:
                symbols.append(sym)
        return symbols or ["BTCUSD"]

    @property
    def is_running(self) -> bool:
        return self._task is not None and not self._task.done()

    def start(
        self,
        symbols: Optional[list[str]] = None,
        interval_seconds: Optional[float] = None,
    ) -> BackgroundMonitorStatus:
        """Start the background polling loop if not already running."""
        if symbols:
            cleaned: list[str] = []
            for sym in symbols:
                s = sym.strip().upper()
                if s and s not in cleaned:
                    cleaned.append(s)
            if cleaned:
                self.watched_symbols = cleaned[:10]
        if interval_seconds is not None:
            self.interval_seconds = max(3.0, min(300.0, float(interval_seconds)))

        if not self.is_running:
            self._stop_event = asyncio.Event()
            self._task = asyncio.create_task(self._loop(), name="delta-background-handler")
        return self.get_status()

    async def stop(self) -> BackgroundMonitorStatus:
        """Stop the background polling loop cleanly."""
        self._stop_event.set()
        task = self._task
        self._task = None
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        return self.get_status()

    def update_watchlist(self, symbol: str, action: str = "add") -> list[str]:
        """Add or remove a symbol from the background monitor watchlist."""
        sym = symbol.strip().upper()
        if action == "add":
            if sym and sym not in self.watched_symbols and len(self.watched_symbols) < 10:
                self.watched_symbols.append(sym)
        elif action == "remove":
            if sym in self.watched_symbols:
                self.watched_symbols.remove(sym)
                self._market_states.pop(sym, None)
        return list(self.watched_symbols)

    async def _loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                await self.poll_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.last_error = str(exc)
                logger.warning("Background Delta poll cycle error: %s", exc)
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=self.interval_seconds)
            except asyncio.TimeoutError:
                continue

    def _emit_alert(
        self,
        severity: str,
        kind: str,
        symbol: str,
        message: str,
        recommended_action: str,
        metric_value: Optional[float] = None,
        threshold: Optional[float] = None,
        cooldown_sec: float = 90.0,
    ) -> None:
        dedupe_key = f"{kind}:{symbol}"
        now_mono = asyncio.get_running_loop().time()
        last_ts = self._last_alert_ts.get(dedupe_key)
        if last_ts is not None and (now_mono - last_ts) < cooldown_sec:
            return
        self._last_alert_ts[dedupe_key] = now_mono
        alert = MonitorAlert(
            id=uuid.uuid4().hex[:10],
            severity=severity,
            kind=kind,
            symbol=symbol,
            message=message,
            metric_value=metric_value,
            threshold=threshold,
            recommended_action=recommended_action,
            created_at=datetime.now(timezone.utc),
        )
        self._alerts.appendleft(alert)
        if self.telegram_notifier is not None and getattr(self.telegram_notifier, "is_configured", False):
            task = asyncio.create_task(self.telegram_notifier.send_alert(alert))
            self._notify_tasks.add(task)
            task.add_done_callback(self._notify_tasks.discard)

    async def _poll_symbol(self, symbol: str) -> None:
        try:
            ticker, product, orderbook = await asyncio.gather(
                self.delta_client.get_ticker(symbol),
                self.delta_client.get_product(symbol),
                self.delta_client.get_l2_orderbook(symbol),
            )
            snapshot = build_market_snapshot(ticker=ticker, product=product, orderbook=orderbook)
        except Exception as exc:
            now = datetime.now(timezone.utc)
            prev = self._market_states.get(symbol)
            if prev is not None:
                self._market_states[symbol] = prev.model_copy(
                    update={"health_status": "degraded", "last_error": str(exc), "updated_at": now}
                )
            else:
                self._market_states[symbol] = MarketHealthState(
                    symbol=symbol,
                    mark_price=0.0,
                    spot_price=0.0,
                    spread_bps=0.0,
                    basis_divergence_bps=0.0,
                    orderbook_imbalance=0.0,
                    bid_depth_1pct_usd=0.0,
                    ask_depth_1pct_usd=0.0,
                    funding_rate_8h_pct=0.0,
                    annualized_funding_pct=0.0,
                    estimated_daily_vol_pct=0.0,
                    health_status="error",
                    updated_at=now,
                    last_error=str(exc),
                )
            self._emit_alert(
                severity="warn",
                kind="feed_error",
                symbol=symbol,
                message=f"Failed to poll live Delta feed for {symbol}: {exc}",
                recommended_action="Verify contract symbol and Delta API availability before executing.",
            )
            return

        imbalance = compute_orderbook_imbalance(snapshot)
        basis_bps = compute_basis_divergence_bps(snapshot)
        mid_price = (
            (snapshot.best_bid + snapshot.best_ask) / 2.0
            if (snapshot.best_bid > 0 and snapshot.best_ask > 0)
            else snapshot.mark_price
        )
        cliff_bps = compute_liquidity_cliff_bps(snapshot.top_asks, mid_price, OrderSide.BUY)
        total_depth_1pct = snapshot.bid_depth_1pct_usd + snapshot.ask_depth_1pct_usd

        # Compare against rolling baseline for spike/vacuum detection
        spread_hist = self._spread_history.setdefault(symbol, deque(maxlen=20))
        depth_hist = self._depth_history.setdefault(symbol, deque(maxlen=20))
        avg_spread = (sum(spread_hist) / len(spread_hist)) if len(spread_hist) >= 3 else None
        avg_depth = (sum(depth_hist) / len(depth_hist)) if len(depth_hist) >= 3 else None

        health_status = "healthy"
        is_option = "option" in snapshot.contract_type.lower()

        if avg_spread is not None and snapshot.spread_bps > max(avg_spread * 2.2, 5.0 if not is_option else 150.0):
            health_status = "alert"
            self._emit_alert(
                severity="warn",
                kind="spread_spike",
                symbol=symbol,
                message=f"Spread spiked to {snapshot.spread_bps:.2f} bps (avg {avg_spread:.2f} bps).",
                metric_value=snapshot.spread_bps,
                threshold=round(avg_spread * 2.2, 2),
                recommended_action="Switch from market_order to post_only limit_order until spread normalizes.",
            )
        elif not is_option and snapshot.spread_bps >= 15.0:
            health_status = "alert"
            self._emit_alert(
                severity="warn",
                kind="wide_spread",
                symbol=symbol,
                message=f"Elevated perp spread at {snapshot.spread_bps:.2f} bps.",
                metric_value=snapshot.spread_bps,
                threshold=15.0,
                recommended_action="Prefer post_only maker execution to avoid crossing a wide spread.",
            )

        if avg_depth is not None and avg_depth > 0 and total_depth_1pct < avg_depth * 0.55:
            health_status = "alert"
            self._emit_alert(
                severity="critical",
                kind="liquidity_vacuum",
                symbol=symbol,
                message=f"1% L2 depth dropped to ${total_depth_1pct:,.0f} (avg ${avg_depth:,.0f}).",
                metric_value=round(total_depth_1pct, 2),
                threshold=round(avg_depth * 0.55, 2),
                recommended_action="Slice orders via TWAP/iceberg or pause aggressive market entries.",
            )

        if abs(imbalance) >= 0.55:
            health_status = "alert" if health_status == "healthy" else health_status
            side_hint = "bid-heavy" if imbalance > 0 else "ask-heavy"
            self._emit_alert(
                severity="info",
                kind="orderbook_imbalance",
                symbol=symbol,
                message=f"Orderbook skew is {imbalance:+.2f} ({side_hint}).",
                metric_value=imbalance,
                threshold=0.55,
                recommended_action="Watch for short-term momentum slippage when crossing the crowded side.",
            )

        if abs(basis_bps) >= 25.0:
            health_status = "alert" if health_status == "healthy" else health_status
            self._emit_alert(
                severity="warn",
                kind="basis_divergence",
                symbol=symbol,
                message=f"Mark-vs-spot basis diverged to {basis_bps:+.1f} bps.",
                metric_value=basis_bps,
                threshold=25.0,
                recommended_action="Verify index dislocation before placing leveraged breakout entries.",
            )

        if abs(snapshot.annualized_funding_pct) >= 35.0:
            health_status = "alert" if health_status == "healthy" else health_status
            self._emit_alert(
                severity="warn",
                kind="funding_pressure",
                symbol=symbol,
                message=f"Annualized funding pressure at {snapshot.annualized_funding_pct:+.1f}% ({snapshot.funding_rate_8h_pct:+.4f}%/8h).",
                metric_value=snapshot.annualized_funding_pct,
                threshold=35.0,
                recommended_action="Factor 24h funding bleed into hold duration or offset with a hedge leg.",
            )

        if snapshot.estimated_daily_vol_pct >= 6.0:
            health_status = "alert" if health_status == "healthy" else health_status
            self._emit_alert(
                severity="warn",
                kind="volatility_spike",
                symbol=symbol,
                message=f"Estimated daily volatility reached {snapshot.estimated_daily_vol_pct:.2f}%.",
                metric_value=snapshot.estimated_daily_vol_pct,
                threshold=6.0,
                recommended_action="Lower leverage or attach a protective hedge leg.",
            )

        spread_hist.append(snapshot.spread_bps)
        depth_hist.append(total_depth_1pct)

        self._market_states[symbol] = MarketHealthState(
            symbol=symbol,
            mark_price=snapshot.mark_price,
            spot_price=snapshot.spot_price,
            spread_bps=snapshot.spread_bps,
            basis_divergence_bps=basis_bps,
            orderbook_imbalance=imbalance,
            bid_depth_1pct_usd=snapshot.bid_depth_1pct_usd,
            ask_depth_1pct_usd=snapshot.ask_depth_1pct_usd,
            funding_rate_8h_pct=snapshot.funding_rate_8h_pct,
            annualized_funding_pct=snapshot.annualized_funding_pct,
            estimated_daily_vol_pct=snapshot.estimated_daily_vol_pct,
            liquidity_cliff_bps=cliff_bps,
            health_status=health_status,
            updated_at=datetime.now(timezone.utc),
            last_error=None,
        )

    async def _poll_positions(self) -> None:
        if not self.settings.has_delta_credentials:
            self.positions_count = 0
            return
        try:
            positions = await self.delta_client.get_margined_positions()
            self.positions_count = len(positions)
            for pos in positions:
                size = _to_float(pos.get("size"), 0.0)
                if abs(size) <= 0:
                    continue
                symbol = str(pos.get("product_symbol") or pos.get("symbol") or "UNKNOWN").upper()
                liq_price = _to_float(pos.get("liquidation_price"), 0.0)
                entry_price = _to_float(pos.get("entry_price"), 0.0)
                state = self._market_states.get(symbol)
                ref_price = state.mark_price if (state and state.mark_price > 0) else entry_price
                if liq_price > 0 and ref_price > 0:
                    dist_pct = abs(ref_price - liq_price) / ref_price * 100.0
                    if dist_pct < 5.0:
                        self._emit_alert(
                            severity="critical",
                            kind="liquidation_proximity",
                            symbol=symbol,
                            message=(
                                f"Open position ({size:g} cts) is only {dist_pct:.2f}% from liquidation "
                                f"(liq=${liq_price:,.2f}, ref=${ref_price:,.2f})."
                            ),
                            metric_value=round(dist_pct, 2),
                            threshold=5.0,
                            recommended_action="Add margin, reduce size with reduce_only order, or hedge immediately.",
                            cooldown_sec=45.0,
                        )
        except Exception as exc:
            self._emit_alert(
                severity="warn",
                kind="position_poll_error",
                symbol="ACCOUNT",
                message=f"Unable to poll authenticated Delta positions: {exc}",
                recommended_action="Check DELTA_API_KEY permissions, IP whitelist, and system clock skew.",
                cooldown_sec=120.0,
            )

    async def poll_once(self) -> BackgroundMonitorStatus:
        """Run one isolated polling cycle across all watched symbols and account positions."""
        async with self._poll_lock:
            self.last_error = None
            symbols = list(self.watched_symbols)
            if symbols:
                await asyncio.gather(*(self._poll_symbol(sym) for sym in symbols))
            await self._poll_positions()

            skew = self.delta_client.last_clock_skew_seconds
            if skew is not None and abs(skew) >= 15.0:
                self._emit_alert(
                    severity="warn",
                    kind="clock_skew",
                    symbol="SYSTEM",
                    message=f"Local clock differs from Delta API Date header by {skew:+.1f}s.",
                    metric_value=skew,
                    threshold=15.0,
                    recommended_action="Sync system clock via NTP to avoid HMAC timestamp signature rejections.",
                    cooldown_sec=300.0,
                )

            self.poll_count += 1
            self.last_poll_at = datetime.now(timezone.utc)
        return self.get_status()

    def get_status(self) -> BackgroundMonitorStatus:
        states = [self._market_states[s] for s in self.watched_symbols if s in self._market_states]
        return BackgroundMonitorStatus(
            running=self.is_running,
            auto_enabled=self.settings.background_monitor_enabled,
            interval_seconds=self.interval_seconds,
            watched_symbols=list(self.watched_symbols),
            poll_count=self.poll_count,
            last_poll_at=self.last_poll_at,
            last_error=self.last_error,
            clock_skew_seconds=self.delta_client.last_clock_skew_seconds,
            credentials_active=self.settings.has_delta_credentials,
            positions_count=self.positions_count,
            market_states=states,
            active_alerts=list(self._alerts)[:20],
        )

    async def execute_plan_slice(self, req: ExecutePlanRequest) -> ExecutePlanResponse:
        """Guarded execution handler for a planned order slice.

        Live submission happens ONLY when all three gates are open:
        1. Server config `DRY_RUN=false`
        2. Request `dry_run=false`
        3. Request `confirmed=true`
        """
        ticker, product, orderbook = await asyncio.gather(
            self.delta_client.get_ticker(req.trade.symbol),
            self.delta_client.get_product(req.trade.symbol),
            self.delta_client.get_l2_orderbook(req.trade.symbol),
        )
        snapshot = build_market_snapshot(
            ticker=ticker,
            product=product,
            orderbook=orderbook,
            scenario=req.trade.scenario_override,
        )
        _, plan = await generate_plan_for_trade(
            request=req.trade,
            snapshot=snapshot,
            settings=self.settings,
            delta_client=self.delta_client,
            prefer_maker=req.prefer_maker,
        )
        if not plan.slices:
            return ExecutePlanResponse(
                executed=False,
                dry_run=True,
                execution_status="BLOCKED_BY_RISK_GUARD",
                reason="Risk guard blocked this trade; no executable slice was produced.",
                slice=None,
                exchange_response=None,
            )

        idx = max(0, min(req.slice_index - 1, len(plan.slices) - 1))
        chosen = plan.slices[idx]
        effective_dry_run = self.settings.dry_run or req.dry_run or (not req.confirmed)

        if effective_dry_run:
            if self.settings.dry_run:
                reason = "Server DRY_RUN=true is enforced; slice payload verified and signed in dry-run mode."
            elif not req.confirmed:
                reason = "Explicit confirmed=true flag is required before submitting a live Delta order."
            else:
                reason = "Request dry_run=true kept execution in safe preview mode."
            return ExecutePlanResponse(
                executed=False,
                dry_run=True,
                execution_status="DRY_RUN_SLICE_READY",
                reason=reason,
                slice=chosen,
                exchange_response=None,
            )

        response = await self.delta_client.place_order(chosen.delta_order)
        return ExecutePlanResponse(
            executed=True,
            dry_run=False,
            execution_status="SLICE_SUBMITTED_TO_DELTA",
            reason=f"Submitted slice {chosen.slice_index}/{len(plan.slices)} ({chosen.size} contracts) to Delta Exchange.",
            slice=chosen,
            exchange_response=response,
        )
