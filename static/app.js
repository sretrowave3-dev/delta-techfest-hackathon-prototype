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
};

const els = {
  envBadge: document.getElementById("env-badge"),
  envText: document.getElementById("env-text"),
  liveTickPill: document.getElementById("live-tick-pill"),
  copilotBadge: document.getElementById("copilot-badge"),
  monitorBadge: document.getElementById("monitor-badge"),
  dryrunBadge: document.getElementById("dryrun-badge"),
  authBadge: document.getElementById("auth-badge"),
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
   Animated Glowing Wave-Ribbon + Vertical Drop-Line Chart (from strykeViv)
   ========================================================================== */
(function initWaveDropChart() {
  const canvas = document.getElementById("liquidity-wave-chart");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  const prefersReduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  let phase = 0;

  function resize() {
    const rect = canvas.parentElement.getBoundingClientRect();
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.max(300, Math.floor(rect.width * dpr));
    canvas.height = Math.max(150, Math.floor(rect.height * dpr));
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }
  resize();
  window.addEventListener("resize", resize, { passive: true });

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

    const cols = 34;
    const pts = [];
    for (let i = 0; i < cols; i++) {
      const t = i / (cols - 1);
      const srcIdx = Math.min(sorted.length - 1, Math.floor(t * (sorted.length - 1)));
      const item = sorted[srcIdx];
      const depthNorm = item.vol / maxVol;
      const baseCurve = Math.pow(t, 0.85) * 0.68 + depthNorm * 0.32;
      const breathe = prefersReduced ? 0 : Math.sin(phase * 1.6 + i * 0.32) * 3.2;
      pts.push({
        x: padL + t * usableW,
        y: h - padB - Math.min(1, Math.max(0.06, baseCurve)) * usableH + breathe,
        price: item.price,
        vol: item.vol,
      });
    }
    return pts;
  }

  function drawFrame() {
    if (!document.hidden) {
      const rect = canvas.parentElement.getBoundingClientRect();
      const w = rect.width || 520;
      const h = rect.height || 175;
      ctx.clearRect(0, 0, w, h);

      for (let r = 0; r < 3; r++) {
        ctx.beginPath();
        for (let x = 0; x <= w; x += 14) {
          const y =
            h * (0.48 + r * 0.08) -
            (x / Math.max(1, w)) * h * 0.25 +
            Math.sin(x * 0.012 + phase * (0.9 + r * 0.25) + r * 1.3) * (16 + r * 6);
          if (x === 0) ctx.moveTo(x, y);
          else ctx.lineTo(x, y);
        }
        ctx.lineTo(w, h);
        ctx.lineTo(0, h);
        ctx.closePath();
        const rGrad = ctx.createLinearGradient(0, 0, w, h);
        rGrad.addColorStop(0, r === 0 ? "rgba(245, 196, 107, 0.07)" : "rgba(255, 255, 255, 0.035)");
        rGrad.addColorStop(1, "rgba(0, 0, 0, 0)");
        ctx.fillStyle = rGrad;
        ctx.fill();
      }

      const pts = getPoints(w, h);
      const baseLineY = h - 22;

      for (let i = 0; i < pts.length; i++) {
        const p = pts[i];
        const lGrad = ctx.createLinearGradient(p.x, p.y, p.x, baseLineY);
        lGrad.addColorStop(0, "rgba(245, 196, 107, 0.72)");
        lGrad.addColorStop(0.6, "rgba(212, 162, 76, 0.22)");
        lGrad.addColorStop(1, "rgba(255, 255, 255, 0.02)");
        ctx.beginPath();
        ctx.moveTo(p.x, p.y);
        ctx.lineTo(p.x, baseLineY);
        ctx.strokeStyle = lGrad;
        ctx.lineWidth = 1.3;
        ctx.stroke();
      }

      ctx.beginPath();
      ctx.moveTo(pts[0].x, baseLineY);
      pts.forEach((p) => ctx.lineTo(p.x, p.y));
      ctx.lineTo(pts[pts.length - 1].x, baseLineY);
      ctx.closePath();
      const areaGrad = ctx.createLinearGradient(0, 20, 0, baseLineY);
      areaGrad.addColorStop(0, "rgba(245, 196, 107, 0.24)");
      areaGrad.addColorStop(1, "rgba(245, 196, 107, 0)");
      ctx.fillStyle = areaGrad;
      ctx.fill();

      ctx.save();
      ctx.beginPath();
      ctx.moveTo(pts[0].x, pts[0].y);
      for (let i = 1; i < pts.length - 1; i++) {
        const xc = (pts[i].x + pts[i + 1].x) / 2;
        const yc = (pts[i].y + pts[i + 1].y) / 2;
        ctx.quadraticCurveTo(pts[i].x, pts[i].y, xc, yc);
      }
      const last = pts[pts.length - 1];
      ctx.lineTo(last.x, last.y);
      ctx.strokeStyle = "#F5C46B";
      ctx.lineWidth = 2.6;
      ctx.shadowColor = "rgba(245, 196, 107, 0.9)";
      ctx.shadowBlur = 14;
      ctx.stroke();
      ctx.restore();

      if (!prefersReduced) {
        const prog = (phase * 0.28) % 1;
        const idxFloat = prog * (pts.length - 1);
        const idx = Math.min(pts.length - 2, Math.floor(idxFloat));
        const frac = idxFloat - idx;
        const tx = pts[idx].x + (pts[idx + 1].x - pts[idx].x) * frac;
        const ty = pts[idx].y + (pts[idx + 1].y - pts[idx].y) * frac;
        ctx.beginPath();
        ctx.arc(tx, ty, 3.6, 0, Math.PI * 2);
        ctx.fillStyle = "#FFFFFF";
        ctx.shadowColor = "#F5C46B";
        ctx.shadowBlur = 14;
        ctx.fill();
        ctx.shadowBlur = 0;
      }

      ctx.beginPath();
      ctx.arc(last.x, last.y, 4.5, 0, Math.PI * 2);
      ctx.fillStyle = "#FFFFFF";
      ctx.fill();
      ctx.beginPath();
      ctx.arc(last.x, last.y, 9 + Math.sin(phase * 3) * 2.5, 0, Math.PI * 2);
      ctx.strokeStyle = "rgba(245, 196, 107, 0.65)";
      ctx.lineWidth = 1.5;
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

      if (!prefersReduced) phase += 0.025;
    }
    requestAnimationFrame(drawFrame);
  }
  requestAnimationFrame(drawFrame);
})();

async function loadHealth() {
  try {
    const res = await fetch("/health");
    const data = await res.json();
    const host = new URL(data.delta_base_url).host;
    els.envText.textContent = `LIVE: ${host}`;
    els.dryrunBadge.textContent = data.dry_run ? "DRY_RUN: TRUE" : "DRY_RUN: FALSE (LIVE)";
    els.dryrunBadge.className = data.dry_run ? "status-pill status-pill-gold" : "status-pill status-pill-danger";
    els.authBadge.textContent = data.delta_credentials_configured ? "HMAC: SIGNED" : "HMAC: PUBLIC";
    els.authBadge.className = data.delta_credentials_configured
      ? "status-pill status-pill-gold"
      : "status-pill status-pill-muted";

    const providers = Array.isArray(data.ai_providers) && data.ai_providers.length
      ? data.ai_providers.join("+").toUpperCase()
      : "";
    if (els.copilotBadge) {
      if (providers) {
        els.copilotBadge.textContent = `AI: ${providers}${data.auto_routing ? " AUTO" : ""}`;
        els.copilotBadge.className = "status-pill status-pill-live";
      } else {
        els.copilotBadge.textContent = "AI: LOCAL QUANT";
        els.copilotBadge.className = "status-pill status-pill-muted";
      }
    }
    if (els.aiRouteSummary) {
      els.aiRouteSummary.textContent = providers
        ? `${providers} • ${data.auto_routing ? "FAST AUTO-ROUTING" : "STATIC"}`
        : "LOCAL TOOL-GROUNDED MODE";
    }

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
  document.getElementById("flow-exec").textContent = data.delta_order_payload.execution_status;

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
  if (badge) {
    badge.textContent = plan.strategy;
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
    pulseLiveDots();
    renderEvaluation(data.evaluation);
    renderExecutionPlan(data.execution_plan);
  } catch (err) {
    document.getElementById("explanation-text").textContent = `Error: ${err.message}`;
  } finally {
    els.evaluateBtn.disabled = false;
    els.evaluateBtn.textContent = "Evaluate Pre-Trade Risk & Optimize Slices";
  }
}

/* AI Copilot Chat (parivx integration) */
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

/* Background Delta Handler (parivx integration) */
function renderMonitorStatus(status) {
  state.monitorRunning = Boolean(status.running);
  if (els.monitorBadge) {
    els.monitorBadge.textContent = status.running
      ? `MON: LIVE (${status.poll_count})`
      : `MON: IDLE (${status.poll_count})`;
    els.monitorBadge.className = status.running ? "status-pill status-pill-live" : "status-pill status-pill-muted";
  }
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

/* Continuous 3s Live Market Feed Polling (zero AI tokens used on the live tick) */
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
  }, 3000);

  setInterval(async () => {
    if (document.hidden || state.isTourActive) return;
    await loadProducts();
  }, 12000);

  setInterval(async () => {
    if (document.hidden || state.isTourActive) return;
    await loadMonitorStatus();
  }, 8000);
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

(async () => {
  initParallaxBackground();
  await loadHealth();
  await loadProducts();
  await runEvaluation();
  await loadMonitorStatus();
  initOnboardingTutorial(tutorialHooks);
  startLiveStreamLoop();
})();
