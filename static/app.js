const state = {
  side: "buy",
  lastPayloadJson: "{}",
  lastPlanJson: "{}",
  chatHistory: [],
  suggestedTrade: null,
  monitorRunning: false,
  monitorTimer: null,
};

const els = {
  envBadge: document.getElementById("env-badge"),
  copilotBadge: document.getElementById("copilot-badge"),
  monitorBadge: document.getElementById("monitor-badge"),
  dryrunBadge: document.getElementById("dryrun-badge"),
  symbolInput: document.getElementById("symbol-input"),
  symbolDatalist: document.getElementById("symbol-datalist"),
  sizeInput: document.getElementById("size-input"),
  leverageInput: document.getElementById("leverage-input"),
  leverageVal: document.getElementById("leverage-val"),
  ordertypeInput: document.getElementById("ordertype-input"),
  limitPriceWrap: document.getElementById("limit-price-wrap"),
  limitPriceInput: document.getElementById("limit-price-input"),
  equityInput: document.getElementById("equity-input"),
  maxriskInput: document.getElementById("maxrisk-input"),
  maxslipInput: document.getElementById("maxslip-input"),
  volShockInput: document.getElementById("vol-shock-input"),
  liqHaircutInput: document.getElementById("liq-haircut-input"),
  fundingOverrideInput: document.getElementById("funding-override-input"),
  priceShockInput: document.getElementById("price-shock-input"),
  evaluateForm: document.getElementById("evaluate-form"),
  evaluateBtn: document.getElementById("evaluate-btn"),
  refreshMarketBtn: document.getElementById("refresh-market-btn"),
  resetScenarioBtn: document.getElementById("reset-scenario-btn"),
  copyJsonBtn: document.getElementById("copy-json-btn"),
  copyPlanBtn: document.getElementById("copy-plan-btn"),
  copilotForm: document.getElementById("copilot-form"),
  copilotInput: document.getElementById("copilot-input"),
  copilotSendBtn: document.getElementById("copilot-send-btn"),
  chatMessages: document.getElementById("chat-messages"),
  loadSuggestedBtn: document.getElementById("load-suggested-btn"),
  monitorPollBtn: document.getElementById("monitor-poll-btn"),
  monitorToggleBtn: document.getElementById("monitor-toggle-btn"),
  watchForm: document.getElementById("watch-form"),
  watchSymbolInput: document.getElementById("watch-symbol-input"),
};

const escapeHtml = (value) =>
  String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");

const fmtUsd = (n) =>
  typeof n === "number" && Number.isFinite(n)
    ? "$" + n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })
    : "—";

const fmtPrice = (n) =>
  typeof n === "number" && Number.isFinite(n)
    ? "$" + n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 4 })
    : "—";

async function loadHealth() {
  try {
    const res = await fetch("/health");
    const data = await res.json();
    const host = new URL(data.delta_base_url).host;
    els.envBadge.textContent = `LIVE: ${host}`;
    const providers = Array.isArray(data.ai_providers) && data.ai_providers.length
      ? data.ai_providers.join("+")
      : "";
    if (providers) {
      els.copilotBadge.textContent = `AI: ${providers}${data.auto_routing ? " (auto)" : ""}`;
      els.copilotBadge.className = "pill pill-live";
    } else {
      els.copilotBadge.textContent = "AI: Local Quant Copilot";
      els.copilotBadge.className = "pill pill-muted";
    }
    els.dryrunBadge.textContent = data.dry_run ? "DRY_RUN: true (Safe)" : "DRY_RUN: false (LIVE ORDERS)";
    els.dryrunBadge.className = data.dry_run ? "pill pill-safe" : "pill pill-danger";
  } catch (err) {
    els.envBadge.textContent = "Backend Offline";
    els.envBadge.className = "pill pill-danger";
  }
}

async function loadProducts() {
  try {
    const res = await fetch("/api/products?contract_types=perpetual_futures&limit=40");
    if (!res.ok) return;
    const products = await res.json();
    els.symbolDatalist.innerHTML = products
      .map((p) => `<option value="${p.symbol}">${p.description} ($${p.mark_price})</option>`)
      .join("");
  } catch (_) {}
}

function renderSnapshot(snap) {
  document.getElementById("snap-symbol").textContent = `${snap.symbol} (#${snap.product_id})`;
  document.getElementById("snap-mark").textContent = fmtPrice(snap.mark_price);
  document.getElementById("snap-spot").textContent = fmtPrice(snap.spot_price);
  document.getElementById("snap-spread").textContent = `${snap.spread_bps.toFixed(2)} bps`;
  document.getElementById("snap-vol").textContent = `${snap.estimated_daily_vol_pct.toFixed(2)}%`;
  document.getElementById("snap-funding").textContent = `${snap.funding_rate_8h_pct >= 0 ? "+" : ""}${snap.funding_rate_8h_pct.toFixed(4)}% (${snap.annualized_funding_pct.toFixed(1)}%)`;
  document.getElementById("snap-depth").textContent = `${fmtUsd(snap.bid_depth_1pct_usd)} / ${fmtUsd(snap.ask_depth_1pct_usd)}`;
  renderOrderbook(snap);
}

function renderOrderbook(snap) {
  const bidsEl = document.getElementById("ob-bids");
  const asksEl = document.getElementById("ob-asks");
  const bids = snap.top_bids || [];
  const asks = snap.top_asks || [];
  const maxCum = Math.max(
    1,
    ...bids.map((b) => b.cumulative_size),
    ...asks.map((a) => a.cumulative_size)
  );

  bidsEl.innerHTML = bids
    .slice(0, 8)
    .map((b) => {
      const w = Math.min(100, (b.cumulative_size / maxCum) * 100);
      return `<div class="ob-row bid"><div class="bar" style="width:${w}%"></div><span>${b.size.toLocaleString()}</span><span>${b.price.toLocaleString()}</span></div>`;
    })
    .join("");

  asksEl.innerHTML = asks
    .slice(0, 8)
    .map((a) => {
      const w = Math.min(100, (a.cumulative_size / maxCum) * 100);
      return `<div class="ob-row ask"><div class="bar" style="width:${w}%"></div><span>${a.price.toLocaleString()}</span><span>${a.size.toLocaleString()}</span></div>`;
    })
    .join("");

  document.getElementById("ob-updated").textContent =
    (snap.scenario_applied ? "Scenario Applied • " : "Live • ") +
    new Date(snap.fetched_at).toLocaleTimeString();
}

function renderEvaluation(data) {
  renderSnapshot(data.market_snapshot);

  const badge = document.getElementById("decision-badge");
  badge.textContent = data.decision;
  badge.className = `decision-badge badge-${data.decision}`;

  const sig = data.detected_signal;
  document.getElementById("regime-tag").textContent = sig.regime;
  document.getElementById("risk-score").textContent = sig.risk_score.toFixed(1);

  const bar = document.getElementById("risk-bar-fill");
  bar.style.width = `${Math.min(100, sig.risk_score)}%`;
  bar.style.backgroundColor =
    sig.risk_score >= 75 ? "var(--block)" : sig.risk_score >= 45 ? "var(--resize)" : "var(--place)";

  document.getElementById("explanation-text").textContent = data.explanation;
  document.getElementById("triggers-list").innerHTML = sig.primary_triggers
    .map((t) => `<li>${t}</li>`)
    .join("");

  document.getElementById("sig-notional").textContent = fmtUsd(sig.notional_usd);
  document.getElementById("sig-margin").textContent = `${fmtUsd(sig.required_margin_usd)} (${sig.equity_utilization_pct.toFixed(1)}%)`;
  document.getElementById("sig-slippage").textContent = `${fmtPrice(sig.estimated_fill_price)} (${sig.orderbook_slippage_bps.toFixed(2)} bps)`;
  document.getElementById("sig-var").textContent = `${fmtUsd(sig.parametric_var_95_usd)} (${sig.var_to_equity_pct.toFixed(1)}%)`;
  document.getElementById("sig-liq").textContent = `${fmtPrice(sig.liquidation_price)} (${sig.liquidation_distance_pct.toFixed(2)}%)`;
  document.getElementById("sig-funding").textContent = fmtUsd(sig.funding_cost_24h_usd);

  const val = data.delta_value_metrics;
  document.getElementById("val-volume").textContent = `${val.safer_order_volume_contracts} cts (${val.retained_volume_pct.toFixed(1)}%)`;
  document.getElementById("val-notional").textContent = fmtUsd(val.safer_order_notional_usd);
  document.getElementById("val-prevented").textContent = fmtUsd(val.prevented_liquidation_risk_usd);
  document.getElementById("val-slip").textContent = fmtUsd(val.slippage_saved_usd);
  document.getElementById("val-var").textContent = fmtUsd(val.var_reduction_usd);
  document.getElementById("val-buffer").textContent = `+${val.liquidation_buffer_gain_pct.toFixed(2)}%`;

  const op = data.delta_order_payload;
  const displayObj = {
    decision: data.decision,
    dry_run: op.dry_run,
    executed: op.executed,
    execution_status: op.execution_status,
    v2_orders_payload: op.raw_v2_orders_json,
    hedge_order_payload: op.hedge_order,
    signed_headers_preview: op.signed_headers_preview,
    hedge_signed_headers_preview: op.hedge_signed_headers_preview,
  };
  state.lastPayloadJson = JSON.stringify(displayObj, null, 2);
  document.getElementById("order-json-pre").textContent = state.lastPayloadJson;
  document.getElementById("exec-status-pill").textContent = op.execution_status;
  document.getElementById("sig-preview-note").textContent =
    op.signed_headers_preview?.note || "Order blocked before signing or submission.";
}

function renderExecutionPlan(plan) {
  if (!plan) return;
  const badge = document.getElementById("exec-strategy-badge");
  badge.textContent = plan.strategy;
  badge.className = `strategy-badge strategy-${plan.strategy}`;
  document.getElementById("exec-rationale").textContent = plan.rationale;
  document.getElementById("exec-single-slip").textContent = `${plan.single_shot_slippage_bps.toFixed(2)} bps`;
  document.getElementById("exec-planned-slip").textContent = `${plan.planned_slippage_bps.toFixed(2)} bps`;
  document.getElementById("exec-net-savings").textContent = fmtUsd(plan.net_execution_savings_usd);
  document.getElementById("exec-imbalance").textContent = `${plan.orderbook_imbalance >= 0 ? "+" : ""}${plan.orderbook_imbalance.toFixed(2)}`;
  document.getElementById("exec-basis").textContent = `${plan.basis_divergence_bps >= 0 ? "+" : ""}${plan.basis_divergence_bps.toFixed(1)} bps`;
  document.getElementById("exec-cliff").textContent =
    plan.liquidity_cliff_bps === null || plan.liquidity_cliff_bps === undefined
      ? "None"
      : `${plan.liquidity_cliff_bps.toFixed(1)} bps`;

  const alertsEl = document.getElementById("exec-alerts");
  alertsEl.innerHTML = (plan.alerts || [])
    .map((a) => `<div class="exec-alert-item">${escapeHtml(a)}</div>`)
    .join("");

  const tbody = document.getElementById("exec-slices-body");
  if (!plan.slices || plan.slices.length === 0) {
    tbody.innerHTML = `<tr><td colspan="7" class="muted-small">Blocked — no child slices generated.</td></tr>`;
  } else {
    tbody.innerHTML = plan.slices
      .map(
        (s) =>
          `<tr><td>#${s.slice_index}</td><td>${s.size}</td><td>${escapeHtml(s.order_type)} / ${escapeHtml(s.time_in_force)}</td><td>${s.post_only ? "yes" : "no"}</td><td>${s.target_price ? "$" + escapeHtml(s.target_price) : "market"}</td><td>+${s.delay_seconds}s</td><td>${s.est_slippage_bps.toFixed(2)} bps</td></tr>`
      )
      .join("");
  }
  state.lastPlanJson = JSON.stringify(plan, null, 2);
}

function buildTradePayloadFromForm() {
  const fundingRaw = els.fundingOverrideInput.value.trim();
  const limitRaw = els.limitPriceInput.value.trim();
  return {
    symbol: els.symbolInput.value.trim().toUpperCase() || "BTCUSD",
    side: state.side,
    size: parseInt(els.sizeInput.value, 10) || 1,
    leverage: parseFloat(els.leverageInput.value) || 10,
    order_type: els.ordertypeInput.value,
    limit_price: els.ordertypeInput.value === "limit_order" && limitRaw ? parseFloat(limitRaw) : null,
    account_equity_usd: parseFloat(els.equityInput.value) || 5000,
    max_risk_pct: parseFloat(els.maxriskInput.value) || 5,
    max_slippage_bps: parseFloat(els.maxslipInput.value) || 12,
    scenario_override: {
      volatility_shock_pct: parseFloat(els.volShockInput.value) || 0,
      liquidity_haircut_pct: parseFloat(els.liqHaircutInput.value) || 0,
      funding_rate_override_pct: fundingRaw === "" ? null : parseFloat(fundingRaw),
      mark_price_shock_pct: parseFloat(els.priceShockInput.value) || 0,
    },
  };
}

function applyTradeToForm(trade) {
  if (!trade) return;
  els.symbolInput.value = trade.symbol || "BTCUSD";
  state.side = trade.side || "buy";
  document.querySelectorAll("#side-toggle .seg-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.side === state.side);
  });
  els.sizeInput.value = trade.size ?? els.sizeInput.value;
  els.leverageInput.value = trade.leverage ?? els.leverageInput.value;
  els.leverageVal.textContent = String(els.leverageInput.value);
  els.ordertypeInput.value = trade.order_type || "market_order";
  els.limitPriceWrap.classList.toggle("hidden", els.ordertypeInput.value !== "limit_order");
  els.equityInput.value = trade.account_equity_usd ?? els.equityInput.value;
  els.maxriskInput.value = trade.max_risk_pct ?? els.maxriskInput.value;
  els.maxslipInput.value = trade.max_slippage_bps ?? els.maxslipInput.value;
  const sc = trade.scenario_override || {};
  els.volShockInput.value = sc.volatility_shock_pct ?? 0;
  els.liqHaircutInput.value = sc.liquidity_haircut_pct ?? 0;
  els.fundingOverrideInput.value = sc.funding_rate_override_pct ?? "";
  els.priceShockInput.value = sc.mark_price_shock_pct ?? 0;
}

async function fetchLiveMarketOnly() {
  const symbol = els.symbolInput.value.trim().toUpperCase() || "BTCUSD";
  const res = await fetch(`/api/market/${encodeURIComponent(symbol)}`);
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.error || `Failed to load ${symbol}`);
  }
  const data = await res.json();
  renderSnapshot(data.market_snapshot);
}

async function runEvaluation() {
  els.evaluateBtn.disabled = true;
  els.evaluateBtn.textContent = "Evaluating & Optimizing on Live Delta Book...";
  try {
    const trade = buildTradePayloadFromForm();
    const res = await fetch("/api/execution-plan", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ trade, max_slices: 6, prefer_maker: true }),
    });
    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.error || data.detail || "Evaluation failed");
    }
    renderEvaluation(data.evaluation);
    renderExecutionPlan(data.execution_plan);
  } catch (err) {
    document.getElementById("explanation-text").textContent = `Error: ${err.message}`;
  } finally {
    els.evaluateBtn.disabled = false;
    els.evaluateBtn.textContent = "Evaluate Pre-Trade Risk on Live Delta Book";
  }
}

function appendChatMessage(role, text, meta, traces = []) {
  const div = document.createElement("div");
  div.className = `chat-msg ${role}`;
  const traceHtml =
    traces && traces.length
      ? `<div class="trace-list">${traces
          .map((t) => `<div class="trace-pill">[${escapeHtml(t.tool_name)}] ${escapeHtml(t.summary)}</div>`)
          .join("")}</div>`
      : "";
  div.innerHTML = `<div class="chat-meta">${escapeHtml(meta)}</div><div class="chat-body">${escapeHtml(text)}</div>${traceHtml}`;
  els.chatMessages.appendChild(div);
  els.chatMessages.scrollTop = els.chatMessages.scrollHeight;
}

async function sendCopilotMessage(rawText) {
  const text = rawText.trim();
  if (!text) return;
  appendChatMessage("user", text, "You");
  els.copilotInput.value = "";
  els.copilotSendBtn.disabled = true;
  els.copilotSendBtn.textContent = "...";
  try {
    const currentTrade = buildTradePayloadFromForm();
    const res = await fetch("/api/copilot/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        message: text,
        history: state.chatHistory.slice(-8),
        current_trade: currentTrade,
      }),
    });
    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.error || data.detail || "Copilot request failed");
    }
    state.chatHistory.push({ role: "user", content: text });
    state.chatHistory.push({ role: "assistant", content: data.reply });
    const tierTag = data.routing_tier ? ` • ${data.routing_tier}` : "";
    const latTag = typeof data.latency_ms === "number" ? ` • ${Math.round(data.latency_ms)}ms` : "";
    const foTag = data.failover_used ? " • failover" : "";
    const meta =
      data.provider === "local_copilot"
        ? `Local Quant Copilot (${data.model})`
        : `${data.provider} · ${data.model}${tierTag}${latTag}${foTag}`;
    appendChatMessage("assistant", data.reply + (data.note ? `\n\n(${data.note})` : ""), meta, data.tool_traces || []);

    if (data.evaluation) renderEvaluation(data.evaluation);
    if (data.execution_plan) renderExecutionPlan(data.execution_plan);
    if (data.suggested_trade) {
      state.suggestedTrade = data.suggested_trade;
      els.loadSuggestedBtn.classList.remove("hidden");
    }
    if (data.alerts && data.alerts.length) {
      await loadMonitorStatus();
    }
  } catch (err) {
    appendChatMessage("assistant", `Error: ${err.message}`, "System");
  } finally {
    els.copilotSendBtn.disabled = false;
    els.copilotSendBtn.textContent = "Send";
  }
}

function renderMonitorStatus(status) {
  state.monitorRunning = Boolean(status.running);
  els.monitorBadge.textContent = status.running
    ? `Monitor: Running (${status.poll_count})`
    : `Monitor: Idle (${status.poll_count})`;
  els.monitorBadge.className = status.running ? "pill pill-live" : "pill pill-muted";
  els.monitorToggleBtn.textContent = status.running ? "Stop Monitor" : "Start Monitor";
  const skewPart =
    status.clock_skew_seconds !== null && status.clock_skew_seconds !== undefined
      ? ` • skew ${status.clock_skew_seconds >= 0 ? "+" : ""}${status.clock_skew_seconds}s`
      : "";
  document.getElementById("monitor-meta").textContent =
    `${status.running ? "Active" : "Paused"} • ${status.poll_count} polls • ${status.positions_count} pos${skewPart}`;

  const chipsEl = document.getElementById("watch-chips");
  chipsEl.innerHTML = (status.watched_symbols || [])
    .map(
      (sym) =>
        `<span class="watch-chip">${escapeHtml(sym)}<button type="button" data-unwatch="${escapeHtml(sym)}" title="Remove">×</button></span>`
    )
    .join("");
  chipsEl.querySelectorAll("button[data-unwatch]").forEach((btn) => {
    btn.addEventListener("click", () => updateWatchlist(btn.dataset.unwatch, "remove"));
  });

  const tbody = document.getElementById("monitor-states-body");
  const states = status.market_states || [];
  if (!states.length) {
    tbody.innerHTML = `<tr><td colspan="6" class="muted-small">No snapshots yet. Click Poll Now or Start Monitor.</td></tr>`;
  } else {
    tbody.innerHTML = states
      .map(
        (m) =>
          `<tr><td>${escapeHtml(m.symbol)}</td><td>${fmtPrice(m.mark_price)}</td><td>${m.spread_bps.toFixed(2)} bps</td><td>${m.basis_divergence_bps >= 0 ? "+" : ""}${m.basis_divergence_bps.toFixed(1)} bps</td><td>${m.orderbook_imbalance >= 0 ? "+" : ""}${m.orderbook_imbalance.toFixed(2)}</td><td><span class="status-dot status-${escapeHtml(m.health_status)}">${escapeHtml(m.health_status)}</span></td></tr>`
      )
      .join("");
  }

  const alertsEl = document.getElementById("monitor-alerts");
  const alerts = status.active_alerts || [];
  if (!alerts.length) {
    alertsEl.innerHTML = `<div class="muted-small">No anomaly alerts triggered.</div>`;
  } else {
    alertsEl.innerHTML = alerts
      .slice(0, 8)
      .map(
        (a) =>
          `<div class="alert-card ${escapeHtml(a.severity)}"><strong>[${escapeHtml(a.severity.toUpperCase())}] ${escapeHtml(a.symbol)} · ${escapeHtml(a.kind)}</strong><div>${escapeHtml(a.message)}</div><div class="alert-action">${escapeHtml(a.recommended_action)}</div></div>`
      )
      .join("");
  }
}

async function loadMonitorStatus() {
  try {
    const res = await fetch("/api/monitor/status");
    if (!res.ok) return;
    renderMonitorStatus(await res.json());
  } catch (_) {}
}

async function pollMonitorNow() {
  els.monitorPollBtn.disabled = true;
  try {
    const res = await fetch("/api/monitor/poll", { method: "POST" });
    if (res.ok) renderMonitorStatus(await res.json());
  } finally {
    els.monitorPollBtn.disabled = false;
  }
}

async function toggleMonitor() {
  const endpoint = state.monitorRunning ? "/api/monitor/stop" : "/api/monitor/start";
  const res = await fetch(endpoint, { method: "POST" });
  if (res.ok) renderMonitorStatus(await res.json());
}

async function updateWatchlist(symbol, action) {
  const clean = (symbol || "").trim().toUpperCase();
  if (!clean) return;
  const res = await fetch("/api/monitor/watch", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ symbol: clean, action }),
  });
  if (res.ok) renderMonitorStatus(await res.json());
}

document.querySelectorAll(".sym-chip").forEach((btn) => {
  btn.addEventListener("click", async () => {
    document.querySelectorAll(".sym-chip").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    els.symbolInput.value = btn.dataset.symbol;
    await runEvaluation();
  });
});

document.querySelectorAll("#side-toggle .seg-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll("#side-toggle .seg-btn").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    state.side = btn.dataset.side;
  });
});

els.leverageInput.addEventListener("input", () => {
  els.leverageVal.textContent = els.leverageInput.value;
});

els.ordertypeInput.addEventListener("change", () => {
  const isLimit = els.ordertypeInput.value === "limit_order";
  els.limitPriceWrap.classList.toggle("hidden", !isLimit);
});

els.resetScenarioBtn.addEventListener("click", () => {
  els.volShockInput.value = 0;
  els.liqHaircutInput.value = 0;
  els.fundingOverrideInput.value = "";
  els.priceShockInput.value = 0;
  runEvaluation();
});

document.querySelectorAll(".preset-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    const p = btn.dataset.preset;
    if (p === "calm") {
      els.sizeInput.value = 25;
      els.leverageInput.value = 5;
      els.leverageVal.textContent = "5";
      els.equityInput.value = 5000;
      els.volShockInput.value = 0;
      els.liqHaircutInput.value = 0;
      els.fundingOverrideInput.value = "";
      els.priceShockInput.value = 0;
    } else if (p === "resize") {
      els.sizeInput.value = 400;
      els.leverageInput.value = 15;
      els.leverageVal.textContent = "15";
      els.equityInput.value = 3000;
      els.volShockInput.value = 20;
      els.liqHaircutInput.value = 20;
      els.fundingOverrideInput.value = "";
      els.priceShockInput.value = 0;
    } else if (p === "hedge") {
      els.sizeInput.value = 120;
      els.leverageInput.value = 8;
      els.leverageVal.textContent = "8";
      els.equityInput.value = 5000;
      els.volShockInput.value = 220;
      els.liqHaircutInput.value = 0;
      els.fundingOverrideInput.value = "0.08";
      els.priceShockInput.value = 0;
    } else if (p === "block") {
      els.sizeInput.value = 800;
      els.leverageInput.value = 50;
      els.leverageVal.textContent = "50";
      els.equityInput.value = 1000;
      els.volShockInput.value = 150;
      els.liqHaircutInput.value = 85;
      els.fundingOverrideInput.value = "";
      els.priceShockInput.value = -5;
    }
    runEvaluation();
  });
});

els.refreshMarketBtn.addEventListener("click", () => fetchLiveMarketOnly().catch(console.error));
els.evaluateForm.addEventListener("submit", (e) => {
  e.preventDefault();
  runEvaluation();
});

els.copyJsonBtn.addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(state.lastPayloadJson);
    els.copyJsonBtn.textContent = "Copied!";
    setTimeout(() => { els.copyJsonBtn.textContent = "Copy JSON"; }, 1200);
  } catch (_) {}
});

els.copyPlanBtn.addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(state.lastPlanJson);
    els.copyPlanBtn.textContent = "Copied!";
    setTimeout(() => { els.copyPlanBtn.textContent = "Copy Plan JSON"; }, 1200);
  } catch (_) {}
});

els.copilotForm.addEventListener("submit", (e) => {
  e.preventDefault();
  sendCopilotMessage(els.copilotInput.value);
});

document.querySelectorAll(".prompt-chip").forEach((btn) => {
  btn.addEventListener("click", () => sendCopilotMessage(btn.dataset.prompt));
});

els.loadSuggestedBtn.addEventListener("click", () => {
  if (state.suggestedTrade) {
    applyTradeToForm(state.suggestedTrade);
    els.loadSuggestedBtn.classList.add("hidden");
  }
});

els.monitorPollBtn.addEventListener("click", pollMonitorNow);
els.monitorToggleBtn.addEventListener("click", toggleMonitor);
els.watchForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  await updateWatchlist(els.watchSymbolInput.value, "add");
  els.watchSymbolInput.value = "";
});

(async () => {
  await loadHealth();
  await loadProducts();
  await runEvaluation();
  await loadMonitorStatus();
  state.monitorTimer = setInterval(loadMonitorStatus, 8000);
})();
