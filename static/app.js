import { initParallaxBackground } from "/static/components/Background/ParallaxBackground.js";
import { initOnboardingTutorial } from "/static/components/Tutorial/OnboardingTutorial.js";

const state = {
  side: "buy",
  lastPayloadJson: "{}",
  lastPlanJson: "{}",
  lastEvaluationData: null,
  liveSeries: [],
  lastSnapshot: null,
  isTourActive: false,
  chatHistory: [],
  suggestedTrade: null,
  monitorRunning: false,
  aiEnabled: false,
  evalAbort: null,
  explainAbort: null,
  evalSeq: 0,
  lastProductsSig: "",
  lastMonitorSig: "",
};

const PREFS_STORAGE_KEY = "stryke_risk_prefs";

const els = {
  envBadge: document.getElementById("env-badge"),
  envText: document.getElementById("env-text"),
  liveTickPill: document.getElementById("live-tick-pill"),
  copilotBadge: document.getElementById("copilot-badge"),
  monitorBadge: document.getElementById("monitor-badge"),
  dryrunBadge: document.getElementById("dryrun-badge"),
  aiRouteSummary: document.getElementById("ai-route-summary"),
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
  copilotForm: document.getElementById("copilot-form"),
  copilotInput: document.getElementById("copilot-input"),
  copilotSendBtn: document.getElementById("copilot-send-btn"),
  chatMessages: document.getElementById("chat-messages"),
  loadSuggestedBtn: document.getElementById("load-suggested-btn"),
  monitorPollBtn: document.getElementById("monitor-poll-btn"),
  monitorToggleBtn: document.getElementById("monitor-toggle-btn"),
  watchForm: document.getElementById("watch-form"),
  watchSymbolInput: document.getElementById("watch-symbol-input"),
  openSignupBtn: document.getElementById("open-signup-btn"),
  closeSignupBtn: document.getElementById("close-signup-btn"),
  signupBackdrop: document.getElementById("signup-backdrop"),
  signupDrawer: document.getElementById("signup-drawer"),
  drawerLinkStatus: document.getElementById("drawer-link-status"),
  prefsForm: document.getElementById("prefs-form"),
  signupExperience: document.getElementById("signup-experience"),
  signupRisk: document.getElementById("signup-risk"),
  signupMarket: document.getElementById("signup-market"),
  prefsSavedNote: document.getElementById("prefs-saved-note"),
  sendTgVerdictBtn: document.getElementById("send-tg-verdict-btn"),
  tgStatusPill: document.getElementById("tg-status-pill"),
  tgConfigForm: document.getElementById("tg-config-form"),
  tgChatIdInput: document.getElementById("tg-chat-id-input"),
  tgSeveritySelect: document.getElementById("tg-severity-select"),
  tgTestBtn: document.getElementById("tg-test-btn"),
  tgFeedback: document.getElementById("tg-feedback"),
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

const fmtCompact = (n) => {
  if (typeof n !== "number" || !Number.isFinite(n)) return "—";
  if (n >= 1e9) return `$${(n / 1e9).toFixed(2)}B`;
  if (n >= 1e6) return `$${(n / 1e6).toFixed(2)}M`;
  if (n >= 1e3) return `$${(n / 1e3).toFixed(1)}K`;
  return fmtUsd(n);
};

function mapVerdictLabel(decision) {
  if (decision === "PLACE") return "APPROVED (PLACE)";
  if (decision === "RESIZE") return "REDUCED (RESIZE)";
  if (decision === "HEDGE") return "HEDGED (HEDGE)";
  if (decision === "BLOCK") return "BLOCKED (BLOCK)";
  return decision;
}

function pulseLiveDots() {
  document.querySelectorAll(".live-pulse-dot").forEach((dot) => {
    dot.classList.add("is-tick");
    setTimeout(() => dot.classList.remove("is-tick"), 360);
  });
}

function animateNumber(el, target, formatter, duration = 340) {
  if (!el || !Number.isFinite(target)) return;
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
    el.textContent = formatter(target);
    el.dataset.num = String(target);
    return;
  }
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

/* ==========================================================================
   Animated Glowing Wave-Ribbon + Vertical Drop-Line Chart (60fps-optimized)
   Caches gradients on resize, eliminates canvas shadowBlur, pauses offscreen
   ========================================================================== */
(function initWaveDropChart() {
  const canvas = document.getElementById("liquidity-wave-chart");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  const prefersReduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  let phase = 0;
  let lastDrawTs = 0;
  let isVisible = true;
  let chartW = 520;
  let chartH = 175;
  let cachedDropGrad = null;
  let cachedAreaGrad = null;
  let cachedRibbonGold = null;
  let cachedRibbonWhite = null;

  function buildGradients(w, h) {
    const baseLineY = h - 22;
    cachedDropGrad = ctx.createLinearGradient(0, 26, 0, baseLineY);
    cachedDropGrad.addColorStop(0, "rgba(245, 196, 107, 0.65)");
    cachedDropGrad.addColorStop(0.6, "rgba(212, 162, 76, 0.20)");
    cachedDropGrad.addColorStop(1, "rgba(255, 255, 255, 0.02)");

    cachedAreaGrad = ctx.createLinearGradient(0, 20, 0, baseLineY);
    cachedAreaGrad.addColorStop(0, "rgba(245, 196, 107, 0.22)");
    cachedAreaGrad.addColorStop(1, "rgba(245, 196, 107, 0)");

    cachedRibbonGold = ctx.createLinearGradient(0, 0, w, h);
    cachedRibbonGold.addColorStop(0, "rgba(245, 196, 107, 0.07)");
    cachedRibbonGold.addColorStop(1, "rgba(0, 0, 0, 0)");

    cachedRibbonWhite = ctx.createLinearGradient(0, 0, w, h);
    cachedRibbonWhite.addColorStop(0, "rgba(255, 255, 255, 0.035)");
    cachedRibbonWhite.addColorStop(1, "rgba(0, 0, 0, 0)");
  }

  function resize() {
    const rect = canvas.parentElement.getBoundingClientRect();
    const dpr = Math.min(window.devicePixelRatio || 1, 1.5);
    chartW = rect.width || 520;
    chartH = rect.height || 175;
    canvas.width = Math.max(300, Math.floor(chartW * dpr));
    canvas.height = Math.max(150, Math.floor(chartH * dpr));
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    buildGradients(chartW, chartH);
  }
  resize();
  window.addEventListener("resize", resize, { passive: true });

  if ("IntersectionObserver" in window) {
    const io = new IntersectionObserver(
      (entries) => {
        isVisible = Boolean(entries[0]?.isIntersecting);
      },
      { threshold: 0.05 }
    );
    io.observe(canvas);
  }

  function getPoints(w, h) {
    const snap = state.lastSnapshot;
    const bids = (snap?.top_bids || []).slice(0, 10).reverse();
    const asks = (snap?.top_asks || []).slice(0, 10);
    const combined = [
      ...bids.map((b) => ({ price: b.price, vol: b.cumulative_size, side: "bid" })),
      ...asks.map((a) => ({ price: a.price, vol: a.cumulative_size, side: "ask" })),
    ];

    if (combined.length < 6) {
      return Array.from({ length: 24 }, (_, i) => ({
        x: 24 + (i / 23) * (w - 56),
        y: h - 26 - (i / 23) * (h - 68) - Math.sin(i * 0.6) * 8,
        label: null,
      }));
    }

    const maxVol = Math.max(1, ...combined.map((c) => c.vol));
    const sorted = [...combined].sort((a, b) => a.price - b.price);
    const padL = 22;
    const padR = 34;
    const padT = 30;
    const padB = 26;
    const usableW = w - padL - padR;
    const usableH = h - padT - padB;

    const cols = 30;
    const pts = [];
    for (let i = 0; i < cols; i++) {
      const t = i / (cols - 1);
      const srcIdx = Math.min(sorted.length - 1, Math.floor(t * (sorted.length - 1)));
      const item = sorted[srcIdx];
      const depthNorm = item.vol / maxVol;
      const baseCurve = Math.pow(t, 0.85) * 0.68 + depthNorm * 0.32;
      const breathe = prefersReduced ? 0 : Math.sin(phase * 1.6 + i * 0.32) * 3.0;
      pts.push({
        x: padL + t * usableW,
        y: h - padB - Math.min(1, Math.max(0.06, baseCurve)) * usableH + breathe,
        price: item.price,
        vol: item.vol,
      });
    }
    return pts;
  }

  function drawFrame(now) {
    if (!document.hidden && isVisible && now - lastDrawTs >= 33) {
      lastDrawTs = now;
      const w = chartW;
      const h = chartH;
      ctx.clearRect(0, 0, w, h);

      for (let r = 0; r < 2; r++) {
        ctx.beginPath();
        for (let x = 0; x <= w; x += 22) {
          const y =
            h * (0.48 + r * 0.1) -
            (x / Math.max(1, w)) * h * 0.25 +
            Math.sin(x * 0.012 + phase * (0.9 + r * 0.25) + r * 1.3) * (15 + r * 6);
          if (x === 0) ctx.moveTo(x, y);
          else ctx.lineTo(x, y);
        }
        ctx.lineTo(w, h);
        ctx.lineTo(0, h);
        ctx.closePath();
        ctx.fillStyle = r === 0 ? cachedRibbonGold : cachedRibbonWhite;
        ctx.fill();
      }

      const pts = getPoints(w, h);
      const baseLineY = h - 22;

      // Single batched path + cached gradient for all vertical drop-lines
      ctx.beginPath();
      for (let i = 0; i < pts.length; i++) {
        const p = pts[i];
        ctx.moveTo(p.x, p.y);
        ctx.lineTo(p.x, baseLineY);
      }
      ctx.strokeStyle = cachedDropGrad;
      ctx.lineWidth = 1.2;
      ctx.stroke();

      ctx.beginPath();
      ctx.moveTo(pts[0].x, baseLineY);
      pts.forEach((p) => ctx.lineTo(p.x, p.y));
      ctx.lineTo(pts[pts.length - 1].x, baseLineY);
      ctx.closePath();
      ctx.fillStyle = cachedAreaGrad;
      ctx.fill();

      // Build spline once and stroke twice (soft outer glow + crisp core; zero shadowBlur)
      ctx.beginPath();
      ctx.moveTo(pts[0].x, pts[0].y);
      for (let i = 1; i < pts.length - 1; i++) {
        const xc = (pts[i].x + pts[i + 1].x) / 2;
        const yc = (pts[i].y + pts[i + 1].y) / 2;
        ctx.quadraticCurveTo(pts[i].x, pts[i].y, xc, yc);
      }
      const last = pts[pts.length - 1];
      ctx.lineTo(last.x, last.y);

      ctx.strokeStyle = "rgba(245, 196, 107, 0.25)";
      ctx.lineWidth = 7.0;
      ctx.stroke();

      ctx.strokeStyle = "#F5C46B";
      ctx.lineWidth = 2.4;
      ctx.stroke();

      if (!prefersReduced) {
        const prog = (phase * 0.28) % 1;
        const idxFloat = prog * (pts.length - 1);
        const idx = Math.min(pts.length - 2, Math.floor(idxFloat));
        const frac = idxFloat - idx;
        const tx = pts[idx].x + (pts[idx + 1].x - pts[idx].x) * frac;
        const ty = pts[idx].y + (pts[idx + 1].y - pts[idx].y) * frac;
        ctx.beginPath();
        ctx.arc(tx, ty, 6.5, 0, Math.PI * 2);
        ctx.fillStyle = "rgba(245, 196, 107, 0.28)";
        ctx.fill();
        ctx.beginPath();
        ctx.arc(tx, ty, 3.2, 0, Math.PI * 2);
        ctx.fillStyle = "#FFFFFF";
        ctx.fill();
      }

      ctx.beginPath();
      ctx.arc(last.x, last.y, 4.2, 0, Math.PI * 2);
      ctx.fillStyle = "#FFFFFF";
      ctx.fill();
      ctx.beginPath();
      ctx.arc(last.x, last.y, 9 + Math.sin(phase * 3) * 2.2, 0, Math.PI * 2);
      ctx.strokeStyle = "rgba(245, 196, 107, 0.6)";
      ctx.lineWidth = 1.4;
      ctx.stroke();

      ctx.font = '600 10px "JetBrains Mono", monospace';
      ctx.textAlign = "center";
      const markers = [Math.floor(pts.length * 0.28), Math.floor(pts.length * 0.62), pts.length - 1];
      markers.forEach((mIdx, k) => {
        const mp = pts[mIdx];
        if (!mp || !mp.price) return;
        const text = k === 2 ? `LIVE ${fmtPrice(state.lastSnapshot?.mark_price || mp.price)}` : fmtPrice(mp.price);
        ctx.fillStyle = k === 2 ? "#F5C46B" : "rgba(245, 245, 247, 0.85)";
        const lx = k === 2 ? Math.min(w - 58, mp.x - 10) : mp.x;
        const ly = Math.max(15, mp.y - 11);
        ctx.fillText(text, lx, ly);
      });

      if (!prefersReduced) phase += 0.045;
    }
    requestAnimationFrame(drawFrame);
  }
  requestAnimationFrame(drawFrame);
})();

function mapStrategyLabel(strategy) {
  const labels = {
    SINGLE_TAKER: "Single Market",
    POST_ONLY_MAKER: "Post-Only Maker",
    TWAP_SLICE: "TWAP Sliced",
    ICEBERG_MAKER: "Iceberg Maker",
    BLOCKED: "Blocked",
  };
  return labels[strategy] || strategy || "—";
}

function mapToolLabel(name) {
  const labels = {
    get_live_market: "Market Check",
    list_top_products: "Top Markets",
    evaluate_and_optimize_trade: "Risk & Execution Plan",
    get_monitor_and_positions: "Watchdog Check",
    manage_monitor: "Watchlist Update",
  };
  return labels[name] || "Live Check";
}

function mapExecutionStatusLabel(status) {
  const labels = {
    DRY_RUN_SIGNED_READY: "Ready (Paper)",
    DRY_RUN_PAYLOAD_READY: "Ready (Paper)",
    BLOCKED_BY_RISK_GUARD: "Blocked",
    SUBMITTED_TO_DELTA: "Order Sent",
    TOUR_DEMO_PREVIEW: "Guide Preview",
  };
  return labels[status] || "Ready";
}

function mapOrderTypeLabel(orderType, tif) {
  const base = orderType === "limit_order" ? "Limit" : "Market";
  return tif ? `${base} (${tif.toUpperCase()})` : base;
}

async function loadHealth() {
  try {
    const res = await fetch("/health");
    const data = await res.json();
    els.envText.textContent = "DELTA LIVE";
    els.dryrunBadge.textContent = data.dry_run ? "PAPER MODE" : "LIVE TRADING";
    els.dryrunBadge.className = data.dry_run ? "status-pill status-pill-gold" : "status-pill status-pill-danger";

    const hasAi = Array.isArray(data.ai_providers) && data.ai_providers.length > 0;
    state.aiEnabled = hasAi;
    if (els.copilotBadge) {
      els.copilotBadge.textContent = hasAi ? "AI ONLINE" : "AI READY";
      els.copilotBadge.className = hasAi ? "status-pill status-pill-live" : "status-pill status-pill-muted";
    }
    if (els.aiRouteSummary) {
      els.aiRouteSummary.textContent = hasAi ? "AI ASSISTANT ONLINE" : "ASSISTANT READY";
    }

    document.getElementById("flow-hmac-mini").textContent = data.delta_credentials_configured
      ? "Account Connected"
      : "Safe Preview";
    if (els.drawerLinkStatus) {
      els.drawerLinkStatus.textContent = data.delta_credentials_configured
        ? "Delta API Linked"
        : "Public Market Mode";
      els.drawerLinkStatus.className = data.delta_credentials_configured
        ? "status-pill status-pill-live"
        : "status-pill status-pill-muted";
    }
  } catch (err) {
    els.envText.textContent = "OFFLINE";
    els.envBadge.className = "status-pill status-pill-danger";
  }
}

async function loadProducts() {
  try {
    const res = await fetch("/api/products?contract_types=perpetual_futures&limit=40");
    if (!res.ok) return;
    const products = await res.json();
    els.symbolDatalist.innerHTML = products
      .map((p) => `<option value="${escapeHtml(p.symbol)}">${escapeHtml(p.description)} ($${escapeHtml(p.mark_price)})</option>`)
      .join("");
    renderBottomMarkets(products);
  } catch (_) {}
}

function renderBottomMarkets(products) {
  const cardsEl = document.getElementById("live-coin-cards");
  const tbodyEl = document.getElementById("market-overview-tbody");
  const syncEl = document.getElementById("market-last-sync");
  if (!cardsEl || !tbodyEl || !Array.isArray(products)) return;

  if (syncEl) {
    syncEl.textContent = `SYNCED • ${new Date().toLocaleTimeString()}`;
  }

  const sig = JSON.stringify(
    products.slice(0, 8).map((p) => [p.symbol, p.mark_price, p.funding_rate_8h_pct])
  );
  if (sig === state.lastProductsSig) return;
  state.lastProductsSig = sig;

  const top4 = products.slice(0, 4);
  cardsEl.innerHTML = top4
    .map((p) => {
      const code = escapeHtml(p.symbol.replace(/USD.*$/, "").slice(0, 4));
      const pos = p.funding_rate_8h_pct >= 0;
      return `
        <article class="glass-card coin-update-card" data-load-symbol="${escapeHtml(p.symbol)}">
          <div class="coin-card-top">
            <div class="coin-id">
              <div class="coin-badge">${code}</div>
              <div>
                <strong>${escapeHtml(p.symbol)}</strong>
                <span>${escapeHtml(p.description)}</span>
              </div>
            </div>
            <span class="funding-pill ${pos ? "funding-pos" : "funding-neg"}">
              ${pos ? "+" : ""}${p.funding_rate_8h_pct.toFixed(4)}%
            </span>
          </div>
          <div class="coin-price-big">${fmtPrice(p.mark_price)}</div>
          <div class="coin-card-foot">
            <span>Spot ${fmtPrice(p.spot_price)}</span>
            <span>Vol ${fmtCompact(p.turnover_usd)}</span>
          </div>
        </article>`;
    })
    .join("");

  tbodyEl.innerHTML = products
    .slice(0, 8)
    .map((p, idx) => {
      const pos = p.funding_rate_8h_pct >= 0;
      return `
        <tr data-load-symbol="${escapeHtml(p.symbol)}">
          <td>#${idx + 1}</td>
          <td><strong>${escapeHtml(p.symbol)}</strong> <span style="color:var(--text-muted)">${escapeHtml(p.description)}</span></td>
          <td>${fmtPrice(p.mark_price)}</td>
          <td>${fmtPrice(p.spot_price)}</td>
          <td><span class="funding-pill ${pos ? "funding-pos" : "funding-neg"}">${pos ? "+" : ""}${p.funding_rate_8h_pct.toFixed(4)}%</span></td>
          <td>${fmtCompact(p.turnover_usd)}</td>
          <td><button type="button" class="btn-glass btn-xs">Analyze</button></td>
        </tr>`;
    })
    .join("");

  document.querySelectorAll("[data-load-symbol]").forEach((el) => {
    el.addEventListener("click", async () => {
      const sym = el.dataset.loadSymbol;
      if (!sym) return;
      els.symbolInput.value = sym;
      document.querySelectorAll(".sym-chip").forEach((b) => {
        b.classList.toggle("active", b.dataset.symbol === sym);
      });
      document.getElementById("workbench")?.scrollIntoView({ behavior: "smooth", block: "start" });
      await runEvaluation();
    });
  });
}

function renderSnapshot(snap) {
  state.lastSnapshot = snap;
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
      bar.style.backgroundColor = pct >= 75 ? "var(--danger)" : pct >= 45 ? "var(--caution)" : "var(--safe)";
    }
    if (val) val.textContent = label;
  };

  setBar("fac-slip-bar", "fac-slip-val", slipPct, `${sig.orderbook_slippage_bps.toFixed(2)} bps`);
  setBar("fac-var-bar", "fac-var-val", varPct, `${sig.var_to_equity_pct.toFixed(1)}% eq`);
  setBar("fac-liq-bar", "fac-liq-val", liqPct, `${sig.liquidation_distance_pct.toFixed(2)}% buf`);
  setBar("fac-fund-bar", "fac-fund-val", fundPct, `${snap.annualized_funding_pct.toFixed(1)}% ann`);
}

function renderEvaluation(data, isDemo = false) {
  if (!isDemo) {
    state.lastEvaluationData = data;
  }
  renderSnapshot(data.market_snapshot);

  const badge = document.getElementById("decision-badge");
  badge.textContent = data.decision;
  badge.className = `decision-badge badge-${data.decision}`;

  const banner = document.getElementById("status-banner-pill");
  if (banner) {
    banner.textContent = mapVerdictLabel(data.decision);
    banner.className = `status-banner status-banner-${data.decision} is-flash`;
    setTimeout(() => banner.classList.remove("is-flash"), 280);
  }

  const sig = data.detected_signal;
  document.getElementById("regime-tag").textContent = sig.regime;
  animateNumber(document.getElementById("risk-score"), sig.risk_score, (v) => v.toFixed(1));

  const arc = document.getElementById("risk-ring-arc");
  const needle = document.getElementById("risk-needle");
  const clamped = Math.max(0, Math.min(100, sig.risk_score));
  const strokeColor = clamped >= 75 ? "var(--danger)" : clamped >= 45 ? "var(--caution)" : "var(--safe)";
  if (arc) {
    arc.style.strokeDashoffset = String(157.08 * (1 - clamped / 100));
    arc.style.stroke = strokeColor;
  }
  if (needle) {
    const deg = -90 + (clamped / 100) * 180;
    needle.style.transform = `rotate(${deg.toFixed(1)}deg)`;
  }

  const bar = document.getElementById("risk-bar-fill");
  bar.style.width = `${clamped}%`;
  bar.style.backgroundColor = strokeColor;

  document.getElementById("flow-var").textContent = `VaR ${fmtUsd(sig.parametric_var_95_usd)}`;
  document.getElementById("flow-slip").textContent = `Slip ${sig.orderbook_slippage_bps.toFixed(2)} bps`;
  document.getElementById("flow-verdict").textContent = data.decision;
  document.getElementById("flow-regime").textContent = sig.regime;
  document.getElementById("flow-exec").textContent = mapExecutionStatusLabel(data.delta_order_payload.execution_status);

  updateRiskBreakdown(
    parseFloat(els.maxslipInput.value) || 12,
    parseFloat(els.maxriskInput.value) || 5,
    data.market_snapshot,
    sig
  );

  document.getElementById("explanation-text").textContent = data.explanation;
  document.getElementById("triggers-list").innerHTML = sig.primary_triggers
    .map((t) => `<li>${escapeHtml(t)}</li>`)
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
  const primary = op.primary_order;
  const hedge = op.hedge_order;
  const friendlyStatus = mapExecutionStatusLabel(op.execution_status);

  document.getElementById("exec-status-pill").textContent = friendlyStatus;
  document.getElementById("ticket-symbol").textContent = data.market_snapshot.symbol;
  document.getElementById("ticket-side-size").textContent = primary
    ? `${primary.side.toUpperCase()} • ${primary.size} cts`
    : "Blocked (0 cts)";
  document.getElementById("ticket-type").textContent = primary
    ? mapOrderTypeLabel(primary.order_type, primary.time_in_force)
    : "—";
  document.getElementById("ticket-price").textContent = primary
    ? (primary.limit_price ? `$${primary.limit_price}` : fmtPrice(sig.estimated_fill_price))
    : "—";
  document.getElementById("ticket-hedge").textContent = hedge
    ? `${hedge.side.toUpperCase()} ${hedge.size} cts`
    : "None";
  document.getElementById("ticket-mode").textContent = op.dry_run
    ? "Paper Mode (Safe)"
    : "Live Trading";
  document.getElementById("ticket-note").textContent =
    data.decision === "BLOCK"
      ? "Order was paused to protect your account from excessive risk or thin liquidity."
      : op.dry_run
        ? "Prepared safely in Paper Mode—no real funds were committed."
        : "Order submitted to Delta Exchange.";
}

function renderExecutionPlan(plan) {
  if (!plan) return;
  const badge = document.getElementById("exec-strategy-badge");
  if (badge) {
    badge.textContent = mapStrategyLabel(plan.strategy);
    badge.className = `strategy-badge strategy-${plan.strategy}`;
  }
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
    tbody.innerHTML = `<tr><td colspan="7" class="muted-small">Order paused — no slices scheduled.</td></tr>`;
  } else {
    tbody.innerHTML = plan.slices
      .map(
        (s) =>
          `<tr><td>#${s.slice_index}</td><td>${s.size}</td><td>${escapeHtml(mapOrderTypeLabel(s.order_type, s.time_in_force))}</td><td>${s.post_only ? "Yes" : "No"}</td><td>${s.target_price ? "$" + escapeHtml(s.target_price) : "Market"}</td><td>+${s.delay_seconds}s</td><td>${s.est_slippage_bps.toFixed(2)} bps</td></tr>`
      )
      .join("");
  }
}

function buildTradePayloadFromForm() {
  const fundingRaw = els.fundingOverrideInput.value.trim();
  const limitRaw = els.limitPriceInput.value.trim();
  return {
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
}

function applyTradeToForm(trade) {
  if (!trade) return;
  const sym = (trade.symbol || "BTCUSD").toUpperCase();
  els.symbolInput.value = sym;
  document.querySelectorAll(".sym-chip").forEach((b) => {
    b.classList.toggle("active", b.dataset.symbol === sym);
  });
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
  pulseLiveDots();
  renderSnapshot(data.market_snapshot);
}

async function enhanceExplanationWithAI(trade, evaluation, seq) {
  if (!state.aiEnabled || state.isTourActive) return;
  if (state.explainAbort) state.explainAbort.abort();
  const controller = new AbortController();
  state.explainAbort = controller;
  try {
    const snap = evaluation.market_snapshot;
    const sig = evaluation.detected_signal;
    const res = await fetch("/api/ai/explain", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      signal: controller.signal,
      body: JSON.stringify({
        decision: evaluation.decision,
        symbol: snap.symbol,
        side: trade.side,
        size: trade.size,
        leverage: trade.leverage,
        mark_price: snap.mark_price,
        estimated_daily_vol_pct: snap.estimated_daily_vol_pct,
        funding_rate_8h_pct: snap.funding_rate_8h_pct,
        annualized_funding_pct: snap.annualized_funding_pct,
        notional_usd: sig.notional_usd,
        parametric_var_95_usd: sig.parametric_var_95_usd,
        var_to_equity_pct: sig.var_to_equity_pct,
        orderbook_slippage_bps: sig.orderbook_slippage_bps,
        max_slippage_bps: trade.max_slippage_bps,
        liquidation_distance_pct: sig.liquidation_distance_pct,
        recommended_size_contracts: sig.recommended_size_contracts,
        hedge_ratio_suggestion: sig.hedge_ratio_suggestion,
        primary_triggers: sig.primary_triggers,
        fallback_explanation: evaluation.explanation,
      }),
    });
    if (!res.ok || seq !== state.evalSeq || state.isTourActive) return;
    const data = await res.json();
    if (seq === state.evalSeq && data.explanation) {
      document.getElementById("explanation-text").textContent = data.explanation;
    }
  } catch (err) {
    if (err?.name !== "AbortError") {
      // Keep instant deterministic explanation cleanly
    }
  }
}

async function runEvaluation() {
  const seq = ++state.evalSeq;
  if (state.evalAbort) state.evalAbort.abort();
  if (state.explainAbort) state.explainAbort.abort();
  const controller = new AbortController();
  state.evalAbort = controller;

  els.evaluateBtn.disabled = true;
  els.evaluateBtn.textContent = "Evaluating Live Delta Book...";
  try {
    const trade = buildTradePayloadFromForm();
    const res = await fetch("/api/execution-plan", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      signal: controller.signal,
      body: JSON.stringify({ trade, max_slices: 6, prefer_maker: true }),
    });
    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.error || data.detail || "Evaluation failed");
    }
    if (seq !== state.evalSeq) return;
    pulseLiveDots();
    renderEvaluation(data.evaluation);
    renderExecutionPlan(data.execution_plan);
    // Fire non-blocking fast AI brief upgrade after UI is already rendered
    void enhanceExplanationWithAI(trade, data.evaluation, seq);
  } catch (err) {
    if (err?.name !== "AbortError" && seq === state.evalSeq) {
      document.getElementById("explanation-text").textContent = `Error: ${err.message}`;
    }
  } finally {
    if (seq === state.evalSeq) {
      els.evaluateBtn.disabled = false;
      els.evaluateBtn.textContent = "Evaluate Pre-Trade Risk & Optimize Slices";
    }
  }
}

/* AI Copilot Chat (parivx integration) */
function appendChatMessage(role, text, meta, traces = []) {
  const div = document.createElement("div");
  div.className = `chat-msg ${role}`;
  const traceHtml =
    traces && traces.length
      ? `<div class="trace-list">${traces
          .map((t) => `<div class="trace-pill">${escapeHtml(mapToolLabel(t.tool_name))}</div>`)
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
    const res = await fetch("/api/copilot/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        message: text,
        history: state.chatHistory.slice(-8),
        current_trade: buildTradePayloadFromForm(),
      }),
    });
    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.error || data.detail || "Copilot request failed");
    }
    state.chatHistory.push({ role: "user", content: text });
    state.chatHistory.push({ role: "assistant", content: data.reply });

    const latTag =
      typeof data.latency_ms === "number" ? ` • ${(data.latency_ms / 1000).toFixed(1)}s` : "";
    const meta = `Stryke AI${latTag}`;

    appendChatMessage("assistant", data.reply, meta, data.tool_traces || []);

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

/* Background Delta Handler (parivx integration) */
function renderMonitorStatus(status) {
  state.monitorRunning = Boolean(status.running);
  if (els.monitorBadge) {
    els.monitorBadge.textContent = status.running
      ? "WATCHDOG LIVE"
      : "WATCHDOG";
    els.monitorBadge.className = status.running ? "status-pill status-pill-live" : "status-pill status-pill-muted";
  }
  els.monitorToggleBtn.textContent = status.running ? "Stop Monitor" : "Start Monitor";
  document.getElementById("monitor-meta").textContent =
    `${status.running ? "Active" : "Paused"} • ${status.poll_count} checks`;

  const monSig = JSON.stringify({
    r: status.running,
    p: status.poll_count,
    w: status.watched_symbols,
    s: (status.market_states || []).map((m) => [m.symbol, m.mark_price, m.spread_bps, m.health_status]),
    a: (status.active_alerts || []).slice(0, 8).map((a) => a.id),
  });
  if (monSig === state.lastMonitorSig) return;
  state.lastMonitorSig = monSig;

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

/* Continuous Live Market Feed Polling (throttled for smooth low-overhead rendering) */
function startLiveStreamLoop() {
  setInterval(async () => {
    if (document.hidden || state.isTourActive) return;
    const hasScenario =
      (parseFloat(els.volShockInput.value) || 0) !== 0 ||
      (parseFloat(els.liqHaircutInput.value) || 0) !== 0 ||
      els.fundingOverrideInput.value.trim() !== "" ||
      (parseFloat(els.priceShockInput.value) || 0) !== 0;
    if (hasScenario) return;
    try {
      await fetchLiveMarketOnly();
      if (els.liveTickPill) {
        els.liveTickPill.textContent = `LIVE • ${new Date().toLocaleTimeString()}`;
      }
    } catch (_) {}
  }, 5000);

  setInterval(async () => {
    if (document.hidden || state.isTourActive) return;
    await loadProducts();
  }, 20000);

  setInterval(async () => {
    if (document.hidden || state.isTourActive) return;
    await loadMonitorStatus();
  }, 15000);
}

/* Isolated demo hooks for 5-step Onboarding Tutorial (never executes live orders) */
const tutorialHooks = {
  captureUserState: () => {
    state.isTourActive = true;
    return {
      symbol: els.symbolInput.value,
      side: state.side,
      size: els.sizeInput.value,
      leverage: els.leverageInput.value,
      equity: els.equityInput.value,
      evaluation: state.lastEvaluationData,
    };
  },
  applyDemoPreview: ({ symbol, side, size, leverage }) => {
    els.symbolInput.value = symbol;
    els.sizeInput.value = size;
    els.leverageInput.value = leverage;
    els.leverageVal.textContent = String(leverage);
    state.side = side;
    document.querySelectorAll(".sym-chip").forEach((b) => {
      b.classList.toggle("active", b.dataset.symbol === symbol);
    });
    document.querySelectorAll("#side-toggle .seg-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.side === side);
    });

    if (!state.lastEvaluationData) return;
    const base = structuredClone(state.lastEvaluationData);
    const ratio = Math.min(4.5, (size / 25) * (leverage / 5));
    const score = Math.min(92, Math.round(12 + ratio * 16));
    base.detected_signal.risk_score = score;
    base.detected_signal.parametric_var_95_usd = Math.round(72 * ratio);
    base.detected_signal.liquidation_distance_pct = Number(Math.max(2.4, 20 / Math.max(1, leverage / 4)).toFixed(2));
    base.decision = score >= 75 ? "BLOCK" : score >= 45 ? "RESIZE" : "PLACE";
    base.detected_signal.regime = score >= 75 ? "CRITICAL_STRESS" : score >= 45 ? "ELEVATED_IMPACT" : "NORMAL_LIQUID";
    base.delta_value_metrics.prevented_liquidation_risk_usd = score >= 45 ? Math.round(size * 38.5) : 0;
    base.delta_value_metrics.var_reduction_usd = score >= 45 ? Math.round(base.detected_signal.parametric_var_95_usd * 0.72) : 0;
    base.delta_order_payload.execution_status = "TOUR_DEMO_PREVIEW";
    renderEvaluation(base, true);
  },
  restoreUserState: (snap) => {
    state.isTourActive = false;
    els.symbolInput.value = snap.symbol;
    els.sizeInput.value = snap.size;
    els.leverageInput.value = snap.leverage;
    els.leverageVal.textContent = String(snap.leverage);
    els.equityInput.value = snap.equity;
    state.side = snap.side;
    document.querySelectorAll(".sym-chip").forEach((b) => {
      b.classList.toggle("active", b.dataset.symbol === snap.symbol);
    });
    document.querySelectorAll("#side-toggle .seg-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.side === snap.side);
    });
    if (snap.evaluation) {
      renderEvaluation(snap.evaluation, true);
    }
  },
};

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
    document.getElementById("workbench")?.scrollIntoView({ behavior: "smooth", block: "start" });
  }
});

els.monitorPollBtn.addEventListener("click", pollMonitorNow);
els.monitorToggleBtn.addEventListener("click", toggleMonitor);
els.watchForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  await updateWatchlist(els.watchSymbolInput.value, "add");
  els.watchSymbolInput.value = "";
});

/* Right-Side Delta Exchange India Account Drawer & Local Risk Preferences (zero credentials stored) */
function loadSavedPrefs() {
  try {
    const raw = localStorage.getItem(PREFS_STORAGE_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch (_) {
    return null;
  }
}

function openSignupDrawer() {
  els.signupDrawer.classList.add("is-open");
  els.signupBackdrop.classList.add("is-open");
  els.signupDrawer.setAttribute("aria-hidden", "false");
  els.signupBackdrop.setAttribute("aria-hidden", "false");
}

function closeSignupDrawer() {
  els.signupDrawer.classList.remove("is-open");
  els.signupBackdrop.classList.remove("is-open");
  els.signupDrawer.setAttribute("aria-hidden", "true");
  els.signupBackdrop.setAttribute("aria-hidden", "true");
}

function applyPrefsToConsole(prefs) {
  if (!prefs) return;
  if (prefs.experience) els.signupExperience.value = prefs.experience;
  if (prefs.maxRiskPct) {
    els.signupRisk.value = prefs.maxRiskPct;
    els.maxriskInput.value = prefs.maxRiskPct;
  }
  if (prefs.preferredMarket) {
    els.signupMarket.value = prefs.preferredMarket;
    els.symbolInput.value = prefs.preferredMarket;
    document.querySelectorAll(".sym-chip").forEach((b) => {
      b.classList.toggle("active", b.dataset.symbol === prefs.preferredMarket);
    });
  }
}

els.openSignupBtn.addEventListener("click", openSignupDrawer);
els.closeSignupBtn.addEventListener("click", closeSignupDrawer);
els.signupBackdrop.addEventListener("click", closeSignupDrawer);
window.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && els.signupDrawer.classList.contains("is-open")) {
    closeSignupDrawer();
  }
});

els.prefsForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const prefs = {
    experience: els.signupExperience.value,
    maxRiskPct: parseFloat(els.signupRisk.value) || 5.0,
    preferredMarket: els.signupMarket.value,
  };
  try {
    localStorage.setItem(PREFS_STORAGE_KEY, JSON.stringify(prefs));
  } catch (_) {}
  applyPrefsToConsole(prefs);
  els.prefsSavedNote.textContent = "Preferences saved & applied to console.";
  setTimeout(() => {
    els.prefsSavedNote.textContent = "Saved locally in this browser — no email or password collected.";
  }, 2400);
  await runEvaluation();
});

/* Telegram Bot Notifications */
function setTgFeedback(text, kind = "") {
  if (!els.tgFeedback) return;
  els.tgFeedback.textContent = text;
  els.tgFeedback.className = kind ? `muted-small tg-feedback is-${kind}` : "muted-small tg-feedback";
}

function renderTelegramStatus(st) {
  if (!st || !els.tgStatusPill) return;
  if (st.configured && st.enabled) {
    els.tgStatusPill.textContent = `CONNECTED (${st.sent_count} SENT)`;
    els.tgStatusPill.className = "status-pill status-pill-live";
  } else if (st.token_configured) {
    els.tgStatusPill.textContent = "ADD CHAT ID";
    els.tgStatusPill.className = "status-pill status-pill-gold";
  } else {
    els.tgStatusPill.textContent = "SETUP NEEDED";
    els.tgStatusPill.className = "status-pill status-pill-muted";
  }
  if (els.tgSeveritySelect && st.min_severity) {
    els.tgSeveritySelect.value = st.min_severity;
  }
  if (els.tgChatIdInput && !els.tgChatIdInput.value && st.chat_id_configured) {
    els.tgChatIdInput.placeholder = `Saved (${st.chat_id_masked})`;
  }
}

async function loadTelegramStatus() {
  try {
    const res = await fetch("/api/telegram/status");
    if (!res.ok) return;
    renderTelegramStatus(await res.json());
  } catch (_) {}
}

els.tgConfigForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const payload = { min_severity: els.tgSeveritySelect.value, enabled: true };
  const typedChat = els.tgChatIdInput.value.trim();
  if (typedChat) payload.chat_id = typedChat;
  try {
    const res = await fetch("/api/telegram/config", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw new Error("Failed to save Telegram settings");
    renderTelegramStatus(await res.json());
    setTgFeedback("Telegram alert preferences saved.", "ok");
  } catch (err) {
    setTgFeedback(err.message, "err");
  }
});

els.tgTestBtn.addEventListener("click", async () => {
  els.tgTestBtn.disabled = true;
  try {
    const typedChat = els.tgChatIdInput.value.trim();
    const res = await fetch("/api/telegram/test", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ chat_id: typedChat || null }),
    });
    const data = await res.json();
    if (data.status) renderTelegramStatus(data.status);
    setTgFeedback(data.reason, data.sent ? "ok" : "err");
  } catch (err) {
    setTgFeedback(`Unable to send test: ${err.message}`, "err");
  } finally {
    els.tgTestBtn.disabled = false;
  }
});

els.sendTgVerdictBtn.addEventListener("click", async () => {
  const ev = state.lastEvaluationData;
  if (!ev) return;
  els.sendTgVerdictBtn.disabled = true;
  try {
    const typedChat = els.tgChatIdInput.value.trim();
    const res = await fetch("/api/telegram/send-alert", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        symbol: ev.market_snapshot.symbol,
        decision: ev.decision,
        risk_score: ev.detected_signal.risk_score,
        summary: ev.explanation,
        chat_id: typedChat || null,
      }),
    });
    const data = await res.json();
    if (data.status) renderTelegramStatus(data.status);
    setTgFeedback(data.reason, data.sent ? "ok" : "err");
    els.sendTgVerdictBtn.textContent = data.sent ? "Sent!" : "Setup Needed";
    setTimeout(() => {
      els.sendTgVerdictBtn.textContent = "Notify Telegram";
    }, 2000);
  } catch (err) {
    setTgFeedback(`Telegram error: ${err.message}`, "err");
  } finally {
    els.sendTgVerdictBtn.disabled = false;
  }
});

(async () => {
  const savedPrefs = loadSavedPrefs();
  if (savedPrefs) applyPrefsToConsole(savedPrefs);
  initParallaxBackground();
  initOnboardingTutorial(tutorialHooks);
  await Promise.allSettled([
    loadHealth(),
    loadProducts(),
    runEvaluation(),
    loadMonitorStatus(),
    loadTelegramStatus(),
  ]);
  startLiveStreamLoop();
})();
