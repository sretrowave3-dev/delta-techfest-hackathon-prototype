const state = {
  side: "buy",
  lastPayloadJson: "{}",
  mouseX: 0.5,
  mouseY: 0.25,
  smoothX: 0.5,
  smoothY: 0.25,
  surgeEnergy: 0.0,
};

/* --- Dynamic 60fps Aurora Lightwave + Luminous Particle Canvas --- */
(function initAuroraCanvas() {
  const canvas = document.getElementById("aurora-canvas");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  let width = 0;
  let height = 0;
  let t = 0;

  const resize = () => {
    width = canvas.width = window.innerWidth;
    height = canvas.height = window.innerHeight;
  };
  resize();
  window.addEventListener("resize", resize);
  window.addEventListener("mousemove", (e) => {
    state.mouseX = e.clientX / Math.max(1, window.innerWidth);
    state.mouseY = e.clientY / Math.max(1, window.innerHeight);
  });

  const strands = Array.from({ length: 14 }, (_, i) => ({
    offset: i * 0.42,
    amp: 48 + i * 12,
    speed: 0.012 + i * 0.0018,
    alpha: 0.065 + (1 - i / 15) * 0.14,
    width: 1.4 + (i % 4) * 0.9,
    hue: i % 3 === 0 ? "56, 189, 248" : "216, 255, 46",
  }));

  const particles = Array.from({ length: 65 }, (_, i) => ({
    x: (i * 0.6180339) % 1,
    y: (i * 0.381966) % 1,
    vx: 0.00025 + (i % 5) * 0.00011,
    vy: -0.00012 + ((i % 7) - 3) * 0.00005,
    r: 1.1 + (i % 3) * 0.9,
    alpha: 0.25 + (i % 4) * 0.16,
  }));

  function draw() {
    ctx.clearRect(0, 0, width, height);

    state.smoothX += (state.mouseX - state.smoothX) * 0.06;
    state.smoothY += (state.mouseY - state.smoothY) * 0.06;
    state.surgeEnergy *= 0.96;

    // Volumetric dual-aurora glow blobs
    ctx.globalCompositeOperation = "lighter";
    const gx1 = width * (0.74 + (state.smoothX - 0.5) * 0.14);
    const gy1 = height * (0.24 + (state.smoothY - 0.5) * 0.12) + Math.sin(t * 0.7) * 28;
    const g1 = ctx.createRadialGradient(gx1, gy1, 20, gx1, gy1, width * 0.58);
    g1.addColorStop(0, `rgba(216, 255, 46, ${0.24 + state.surgeEnergy * 0.18})`);
    g1.addColorStop(0.45, "rgba(132, 204, 22, 0.09)");
    g1.addColorStop(1, "rgba(0, 0, 0, 0)");
    ctx.fillStyle = g1;
    ctx.fillRect(0, 0, width, height);

    const gx2 = width * (0.22 + Math.cos(t * 0.45) * 0.08);
    const gy2 = height * (0.68 + Math.sin(t * 0.5) * 0.08);
    const g2 = ctx.createRadialGradient(gx2, gy2, 10, gx2, gy2, width * 0.44);
    g2.addColorStop(0, "rgba(34, 197, 94, 0.12)");
    g2.addColorStop(0.5, "rgba(56, 189, 248, 0.05)");
    g2.addColorStop(1, "rgba(0, 0, 0, 0)");
    ctx.fillStyle = g2;
    ctx.fillRect(0, 0, width, height);

    // Sweeping luminous ribbon waves
    const speedBoost = 1 + state.surgeEnergy * 2.2;
    strands.forEach((s, idx) => {
      ctx.beginPath();
      const baseY = height * (0.1 + idx * 0.052);
      for (let x = 0; x <= width; x += 24) {
        const wave =
          Math.sin(x * 0.0034 + t * (1.2 + s.speed * 45) + s.offset) * s.amp +
          Math.cos(x * 0.0019 - t * 0.85 + idx) * 28;
        const tilt = (x / Math.max(1, width)) * height * 0.22;
        const y = baseY + wave - tilt * 0.36 + (state.smoothY - 0.5) * 32;
        if (x === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      }
      ctx.strokeStyle = `rgba(${s.hue}, ${Math.min(0.45, s.alpha + state.surgeEnergy * 0.12)})`;
      ctx.lineWidth = s.width;
      ctx.stroke();
    });

    // Flowing luminous particle stream
    particles.forEach((p) => {
      p.x = (p.x + p.vx * speedBoost) % 1;
      p.y = (p.y + p.vy * speedBoost + 1) % 1;
      const px = p.x * width;
      const py = p.y * height;
      ctx.beginPath();
      ctx.arc(px, py, p.r, 0, Math.PI * 2);
      ctx.fillStyle = `rgba(216, 255, 46, ${p.alpha})`;
      ctx.fill();
    });

    ctx.globalCompositeOperation = "source-over";
    t += 0.018 * speedBoost;
    requestAnimationFrame(draw);
  }
  requestAnimationFrame(draw);
})();

/* --- Interactive Cursor Spotlight + Subtle Tilt on Display Cards --- */
(function initCardEffects() {
  document.querySelectorAll(".glass-card").forEach((card) => {
    const isInteractiveForm = card.classList.contains("control-panel");
    card.addEventListener("mousemove", (e) => {
      const rect = card.getBoundingClientRect();
      const x = e.clientX - rect.left;
      const y = e.clientY - rect.top;
      card.style.setProperty("--mx", `${x}px`);
      card.style.setProperty("--my", `${y}px`);
      if (!isInteractiveForm) {
        const rx = ((y / rect.height) - 0.5) * -3.2;
        const ry = ((x / rect.width) - 0.5) * 3.2;
        card.style.transform = `perspective(900px) rotateX(${rx}deg) rotateY(${ry}deg) translateY(-2px)`;
      }
    });
    card.addEventListener("mouseleave", () => {
      if (!isInteractiveForm) card.style.transform = "";
    });
  });
})();

/* --- Scroll Reveal Observer --- */
(function initReveal() {
  const elsReveal = document.querySelectorAll(".reveal");
  if (!("IntersectionObserver" in window)) {
    elsReveal.forEach((el) => el.classList.add("visible"));
    return;
  }
  const io = new IntersectionObserver(
    (entries) => {
      entries.forEach((entry) => {
        if (entry.isIntersecting) entry.target.classList.add("visible");
      });
    },
    { threshold: 0.08 }
  );
  elsReveal.forEach((el) => io.observe(el));
})();

const els = {
  envBadge: document.getElementById("env-badge"),
  envText: document.getElementById("env-text"),
  dryrunBadge: document.getElementById("dryrun-badge"),
  authBadge: document.getElementById("auth-badge"),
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

function triggerSignalSurge() {
  state.surgeEnergy = 1.0;
  const card = document.querySelector(".pipeline-card");
  if (card) {
    card.classList.add("surge");
    setTimeout(() => card.classList.remove("surge"), 700);
  }
}

function animateNumber(el, target, formatter, duration = 520) {
  if (!el || !Number.isFinite(target)) return;
  const start = parseFloat(el.dataset.num || "0") || 0;
  el.dataset.num = String(target);
  const startTime = performance.now();
  function tick(now) {
    const p = Math.min(1, (now - startTime) / duration);
    const eased = 1 - Math.pow(1 - p, 3);
    const val = start + (target - start) * eased;
    el.textContent = formatter(val);
    if (p < 1) requestAnimationFrame(tick);
  }
  requestAnimationFrame(tick);
}

async function loadHealth() {
  try {
    const res = await fetch("/health");
    const data = await res.json();
    const host = new URL(data.delta_base_url).host;
    els.envText.textContent = `LIVE: ${host}`;
    els.dryrunBadge.textContent = data.dry_run ? "DRY_RUN: TRUE" : "DRY_RUN: FALSE (LIVE)";
    els.dryrunBadge.className = data.dry_run ? "status-pill status-pill-lime" : "status-pill status-pill-danger";
    els.authBadge.textContent = data.delta_credentials_configured ? "HMAC: SIGNED" : "HMAC: PUBLIC MODE";
    els.authBadge.className = data.delta_credentials_configured
      ? "status-pill status-pill-lime"
      : "status-pill status-pill-muted";
    document.getElementById("flow-hmac-mini").textContent = data.delta_credentials_configured
      ? "HMAC-SHA256 Ready"
      : "Public Preview";
  } catch (err) {
    els.envText.textContent = "BACKEND OFFLINE";
    els.envBadge.className = "status-pill status-pill-danger";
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
  document.getElementById("pipeline-symbol-tag").textContent = `${snap.symbol} • #${snap.product_id}`;
  document.getElementById("snap-mark").textContent = `Mark ${fmtPrice(snap.mark_price)}`;
  document.getElementById("snap-spot").textContent = fmtPrice(snap.spot_price);
  document.getElementById("snap-spread").textContent = `${snap.spread_bps.toFixed(2)} bps`;
  document.getElementById("snap-vol").textContent = `${snap.estimated_daily_vol_pct.toFixed(2)}%`;
  document.getElementById("snap-funding").textContent = `${snap.funding_rate_8h_pct >= 0 ? "+" : ""}${snap.funding_rate_8h_pct.toFixed(4)}% (${snap.annualized_funding_pct.toFixed(1)}%)`;
  document.getElementById("snap-depth").textContent = `1% Depth: ${fmtUsd(snap.bid_depth_1pct_usd)} / ${fmtUsd(snap.ask_depth_1pct_usd)}`;
  document.getElementById("snap-oi").textContent = fmtUsd(snap.open_interest_usd);
  document.getElementById("snap-turnover").textContent = fmtUsd(snap.turnover_24h_usd);
  document.getElementById("snap-maxlev").textContent = `${snap.max_leverage.toFixed(0)}x`;

  document.getElementById("flow-mark").textContent = fmtPrice(snap.mark_price);
  document.getElementById("flow-spot-mini").textContent = `Spot ${fmtPrice(snap.spot_price)}`;
  document.getElementById("flow-depth").textContent = `Ask 1%: ${fmtUsd(snap.ask_depth_1pct_usd)}`;

  const mqBtcText = `${snap.symbol} MARK ${fmtPrice(snap.mark_price)} • SPREAD ${snap.spread_bps.toFixed(2)} bps • 1D VOL ${snap.estimated_daily_vol_pct.toFixed(2)}% • FUNDING ${snap.funding_rate_8h_pct >= 0 ? "+" : ""}${snap.funding_rate_8h_pct.toFixed(4)}%`;
  const mq1 = document.getElementById("mq-btc");
  const mq2 = document.getElementById("mq-btc-2");
  if (mq1) mq1.textContent = mqBtcText;
  if (mq2) mq2.textContent = mqBtcText;

  renderOrderbook(snap);
  renderPillars(snap);
}

function renderPillars(snap) {
  const stage = document.getElementById("pillars-stage");
  if (!stage) return;
  const bids = (snap.top_bids || []).slice(0, 5).reverse();
  const asks = (snap.top_asks || []).slice(0, 5);
  const all = [
    ...bids.map((b) => ({ side: "bid", size: b.size, price: b.price })),
    ...asks.map((a) => ({ side: "ask", size: a.size, price: a.price })),
  ];
  const maxS = Math.max(1, ...all.map((x) => x.size));
  stage.innerHTML = all
    .map((lvl) => {
      const pct = Math.max(14, Math.round((lvl.size / maxS) * 92));
      return `<div class="pillar-col" title="${lvl.side.toUpperCase()} ${lvl.size.toLocaleString()} @ ${lvl.price}">
        <div class="pillar-bar ${lvl.side}" style="height:${pct}%"></div>
        <span class="pillar-lbl">${lvl.side === "bid" ? "B" : "A"}</span>
      </div>`;
    })
    .join("");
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
    (snap.scenario_applied ? "SCENARIO • " : "LIVE • ") +
    new Date(snap.fetched_at).toLocaleTimeString();
}

function updateRiskBreakdown(reqSlipCap, reqVarCap, snap, sig) {
  const slipPct = Math.min(100, Math.round((sig.orderbook_slippage_bps / Math.max(1, reqSlipCap)) * 45 + (sig.l2_depth_exhausted ? 55 : 0)));
  const varPct = Math.min(100, Math.round((sig.var_to_equity_pct / Math.max(1, reqVarCap)) * 35));
  const liqPct = Math.min(100, Math.round(Math.max(5, 100 - sig.liquidation_distance_pct * 4.5)));
  const fundPct = Math.min(100, Math.round(Math.abs(snap.annualized_funding_pct) * 1.4));

  const setBar = (barId, valId, pct, label) => {
    const bar = document.getElementById(barId);
    const val = document.getElementById(valId);
    if (bar) {
      bar.style.width = `${Math.max(6, pct)}%`;
      bar.style.backgroundColor = pct >= 75 ? "var(--block)" : pct >= 45 ? "var(--resize)" : "var(--lime)";
    }
    if (val) val.textContent = label;
  };

  setBar("fac-slip-bar", "fac-slip-val", slipPct, `${sig.orderbook_slippage_bps.toFixed(2)} bps`);
  setBar("fac-var-bar", "fac-var-val", varPct, `${sig.var_to_equity_pct.toFixed(1)}% eq`);
  setBar("fac-liq-bar", "fac-liq-val", liqPct, `${sig.liquidation_distance_pct.toFixed(2)}% buf`);
  setBar("fac-fund-bar", "fac-fund-val", fundPct, `${snap.annualized_funding_pct.toFixed(1)}% ann`);
}

function renderEvaluation(data) {
  triggerSignalSurge();
  renderSnapshot(data.market_snapshot);

  const badge = document.getElementById("decision-badge");
  badge.textContent = data.decision;
  badge.className = `decision-badge badge-${data.decision}`;

  const sig = data.detected_signal;
  document.getElementById("regime-tag").textContent = sig.regime;
  animateNumber(document.getElementById("risk-score"), sig.risk_score, (v) => v.toFixed(1));

  const mqRiskText = `VERDICT: ${data.decision} • RISK SCORE ${sig.risk_score.toFixed(1)}/100 • 1D VAR ${fmtUsd(sig.parametric_var_95_usd)} • LIQ BUFFER ${sig.liquidation_distance_pct.toFixed(2)}%`;
  const mr1 = document.getElementById("mq-risk");
  const mr2 = document.getElementById("mq-risk-2");
  if (mr1) mr1.textContent = mqRiskText;
  if (mr2) mr2.textContent = mqRiskText;

  const arc = document.getElementById("risk-ring-arc");
  if (arc) {
    const offset = 314.16 * (1 - Math.min(100, sig.risk_score) / 100);
    arc.style.strokeDashoffset = String(offset);
    arc.style.stroke =
      sig.risk_score >= 75 ? "var(--block)" : sig.risk_score >= 45 ? "var(--resize)" : "var(--lime)";
  }

  const bar = document.getElementById("risk-bar-fill");
  bar.style.width = `${Math.min(100, sig.risk_score)}%`;
  bar.style.backgroundColor =
    sig.risk_score >= 75 ? "var(--block)" : sig.risk_score >= 45 ? "var(--resize)" : "var(--lime)";

  document.getElementById("flow-var").textContent = `VaR ${fmtUsd(sig.parametric_var_95_usd)}`;
  document.getElementById("flow-slip").textContent = `Slip ${sig.orderbook_slippage_bps.toFixed(2)} bps`;
  document.getElementById("flow-verdict").textContent = data.decision;
  document.getElementById("flow-regime").textContent = sig.regime;
  document.getElementById("flow-exec").textContent = data.delta_order_payload.execution_status;

  updateRiskBreakdown(
    parseFloat(els.maxslipInput.value) || 12,
    parseFloat(els.maxriskInput.value) || 5,
    data.market_snapshot,
    sig
  );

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
  document.getElementById("sig-exhausted").textContent = sig.l2_depth_exhausted ? "YES (THIN)" : "NO";
  document.getElementById("sig-hedge").textContent =
    sig.hedge_ratio_suggestion > 0 ? `${Math.round(sig.hedge_ratio_suggestion * 100)}% offset` : "0%";

  const val = data.delta_value_metrics;
  animateNumber(document.getElementById("val-prevented"), val.prevented_liquidation_risk_usd, fmtUsd);
  animateNumber(document.getElementById("val-var"), val.var_reduction_usd, fmtUsd);
  document.getElementById("val-volume").textContent = `${val.safer_order_volume_contracts} cts (${val.retained_volume_pct.toFixed(1)}%)`;
  document.getElementById("val-notional").textContent = fmtUsd(val.safer_order_notional_usd);
  document.getElementById("val-slip").textContent = fmtUsd(val.slippage_saved_usd);
  document.getElementById("val-slip-foot").textContent = fmtUsd(val.slippage_saved_usd);
  document.getElementById("val-buffer").textContent = `+${val.liquidation_buffer_gain_pct.toFixed(2)}%`;
  document.getElementById("val-buffer-big").textContent = `+${val.liquidation_buffer_gain_pct.toFixed(2)}%`;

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
  triggerSignalSurge();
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
      leverage: parseFloat(els.leverageInput.value) || 5,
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
