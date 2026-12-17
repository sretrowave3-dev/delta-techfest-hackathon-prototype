const state = {
  side: "buy",
  lastPayloadJson: "{}",
};

const els = {
  envBadge: document.getElementById("env-badge"),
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
};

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
  };
  state.lastPayloadJson = JSON.stringify(displayObj, null, 2);
  document.getElementById("order-json-pre").textContent = state.lastPayloadJson;
  document.getElementById("exec-status-pill").textContent = op.execution_status;
  document.getElementById("sig-preview-note").textContent =
    op.signed_headers_preview?.note || "Order blocked before signing or submission.";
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
  els.evaluateBtn.textContent = "Evaluating Live Delta Market...";
  try {
    const fundingRaw = els.fundingOverrideInput.value.trim();
    const limitRaw = els.limitPriceInput.value.trim();
    const body = {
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

    const res = await fetch("/api/evaluate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.error || data.detail || "Evaluation failed");
    }
    renderEvaluation(data);
  } catch (err) {
    document.getElementById("explanation-text").textContent = `Error: ${err.message}`;
  } finally {
    els.evaluateBtn.disabled = false;
    els.evaluateBtn.textContent = "Evaluate Pre-Trade Risk on Live Delta Book";
  }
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

(async () => {
  await loadHealth();
  await loadProducts();
  await runEvaluation();
})();
