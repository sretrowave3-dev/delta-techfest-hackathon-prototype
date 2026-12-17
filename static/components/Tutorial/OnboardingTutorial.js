/**
 * OnboardingTutorial — 5-step auto-playing beginner tour with spotlight cutout,
 * animated cursor, per-step motion graphics, keyboard shortcuts, and state isolation.
 */
const STORAGE_DONE = "stryke_tutorial_completed";
const STORAGE_LEVEL = "stryke_experience_level";
const STEP_DURATION_MS = 7000;

const STEPS = [
  {
    id: "market",
    targetSelector: "#tour-market-anchor",
    cursorOffset: { x: 0.25, y: 0.45 },
    title: "1. Pick your market",
    body: "Select a Delta contract like BTCUSD, ETHUSD, SOLUSD, or XRPUSD and inspect the live mark price and spread.",
    graphicHtml: `
      <div class="tg-chips">
        <span class="tg-chip">BTCUSD</span>
        <span class="tg-chip">ETHUSD</span>
        <span class="tg-chip">SOLUSD</span>
        <span class="tg-chip">XRPUSD</span>
      </div>`,
    onEnter: (hooks) => hooks.applyDemoPreview({ symbol: "BTCUSD", side: "buy", size: 25, leverage: 5 }),
  },
  {
    id: "order",
    targetSelector: "#tour-order-anchor",
    cursorOffset: { x: 0.7, y: 0.55 },
    title: "2. Set your order",
    body: "Choose Buy/Long or Sell/Short, set contract size, and tune leverage with your VaR and slippage caps.",
    graphicHtml: `
      <div class="tg-slider-box">
        <div class="tg-slider-row"><span>BUY / LONG</span><span>LEVERAGE 15x</span></div>
        <div class="tg-track"><div class="tg-fill"></div></div>
      </div>`,
    onEnter: (hooks) => hooks.applyDemoPreview({ symbol: "BTCUSD", side: "buy", size: 120, leverage: 15 }),
  },
  {
    id: "risk",
    targetSelector: "#record",
    cursorOffset: { x: 0.22, y: 0.52 },
    title: "3. Read the Risk Score",
    body: "See your 0–100 Risk Score gauge alongside live Margin / Liq Buffer and Funding Pressure attribution.",
    graphicHtml: `
      <svg class="tg-needle-svg" viewBox="0 0 120 60">
        <path d="M 15 52 A 45 45 0 0 1 105 52" fill="none" stroke="rgba(255,255,255,0.14)" stroke-width="7" stroke-linecap="round"/>
        <path d="M 15 52 A 45 45 0 0 1 78 11" fill="none" stroke="#F5C46B" stroke-width="7" stroke-linecap="round"/>
        <line class="tg-needle" x1="60" y1="52" x2="60" y2="16" stroke="#F5F5F7" stroke-width="2.5" stroke-linecap="round"/>
        <circle cx="60" cy="52" r="4" fill="#F5C46B"/>
      </svg>`,
    onEnter: (hooks) => hooks.applyDemoPreview({ symbol: "BTCUSD", side: "buy", size: 220, leverage: 18 }),
  },
  {
    id: "impact",
    targetSelector: "#telemetry",
    cursorOffset: { x: 0.35, y: 0.55 },
    title: "4. Quantified Impact",
    body: "Review exactly how much liquidation exposure, 1-day VaR, and L2 slippage Risk Guard saved before execution.",
    graphicHtml: `
      <div class="tg-bars">
        <div class="tg-bar"></div>
        <div class="tg-bar"></div>
        <div class="tg-bar"></div>
        <div class="tg-bar"></div>
      </div>`,
    onEnter: (hooks) => hooks.applyDemoPreview({ symbol: "BTCUSD", side: "buy", size: 350, leverage: 20 }),
  },
  {
    id: "verdict",
    targetSelector: "#tour-reasoning-anchor",
    cursorOffset: { x: 0.5, y: 0.45 },
    title: "5. Plain-language reasoning & Place order",
    body: "Get an APPROVED, REDUCED, or BLOCKED verdict with a signed dry-run /v2/orders payload—never risking unguarded funds.",
    graphicHtml: `
      <div class="tg-verdicts">
        <span class="tg-v ok">APPROVED</span>
        <span class="tg-v warn">REDUCED</span>
        <span class="tg-v blk">BLOCKED</span>
      </div>`,
    onEnter: (hooks) => hooks.applyDemoPreview({ symbol: "BTCUSD", side: "buy", size: 25, leverage: 5 }),
  },
];

export function initOnboardingTutorial(hooks) {
  let active = false;
  let paused = false;
  let stepIndex = 0;
  let stepStartTime = 0;
  let elapsedBeforePause = 0;
  let rafProgress = null;
  let savedSnapshot = null;

  // Build DOM once
  const root = document.createElement("div");
  root.id = "stryke-tutorial-root";
  root.innerHTML = `
    <div class="tour-modal-backdrop" id="tour-welcome-modal" role="dialog" aria-modal="true" aria-labelledby="tour-welcome-title">
      <div class="tour-modal">
        <span class="tour-kicker">FIRST-TIME SETUP &bull; 60s INTERACTIVE GUIDE</span>
        <h2 id="tour-welcome-title">How familiar are you with trading?</h2>
        <p>Take an auto-playing 5-step tour using safe demo numbers, or jump straight into the live Delta Exchange Pre-Trade Risk Console.</p>
        <div class="tour-modal-actions">
          <button type="button" class="tour-btn tour-btn-gold" id="tour-btn-beginner">I'm new, guide me</button>
          <button type="button" class="tour-btn" id="tour-btn-experienced">I'm experienced, skip</button>
        </div>
      </div>
    </div>

    <div class="tour-overlay" id="tour-overlay" aria-hidden="true">
      <div class="tour-spotlight" id="tour-spotlight"></div>
      <div class="tour-cursor" id="tour-cursor">
        <div class="tour-cursor-ring"></div>
        <svg width="24" height="24" viewBox="0 0 24 24" fill="none">
          <path d="M5 3L19 11L12 13L9 20L5 3Z" fill="#F5C46B" stroke="#050505" stroke-width="1.4" stroke-linejoin="round"/>
        </svg>
      </div>
      <div class="tour-tooltip" id="tour-tooltip" role="dialog" aria-live="polite" aria-label="Onboarding step">
        <div class="tour-tooltip-head">
          <span class="tour-step-badge" id="tour-step-badge">STEP 1 / 5</span>
        </div>
        <h3 id="tour-step-title"></h3>
        <p id="tour-step-body"></p>
        <div class="tour-graphic-stage" id="tour-graphic-stage"></div>
      </div>

      <div class="tour-dock" role="toolbar" aria-label="Tutorial controls">
        <div class="tour-dots" id="tour-dots"></div>
        <div class="tour-progress-wrap" aria-label="Step progress"><div class="tour-progress-bar" id="tour-progress-bar"></div></div>
        <div class="tour-dock-buttons">
          <button type="button" class="tour-btn" id="tour-prev" aria-label="Previous step">Back</button>
          <button type="button" class="tour-btn" id="tour-pause" aria-label="Pause or play tutorial">Pause</button>
          <button type="button" class="tour-btn tour-btn-gold" id="tour-next" aria-label="Next step">Next</button>
          <button type="button" class="tour-btn tour-btn-ghost" id="tour-skip-step" aria-label="Skip this step">Skip this step</button>
          <button type="button" class="tour-btn tour-btn-ghost" id="tour-skip-all" aria-label="Skip all tutorial">Skip all tutorial</button>
        </div>
      </div>
    </div>

    <canvas id="tour-confetti-canvas" aria-hidden="true"></canvas>
    <div class="tour-ready-card" id="tour-ready-card" role="dialog" aria-modal="true" aria-label="Tutorial complete">
      <span class="tour-kicker">TOUR COMPLETE</span>
      <h3>You're ready</h3>
      <p>Your Pre-Trade Risk Console is restored to live Delta Exchange data with <strong>DRY_RUN=true</strong> safety active.</p>
      <button type="button" class="tour-btn tour-btn-gold" id="tour-ready-close">Start Evaluating</button>
    </div>
  `;
  document.body.appendChild(root);

  const modal = document.getElementById("tour-welcome-modal");
  const overlay = document.getElementById("tour-overlay");
  const spotlight = document.getElementById("tour-spotlight");
  const cursor = document.getElementById("tour-cursor");
  const tooltip = document.getElementById("tour-tooltip");
  const dotsWrap = document.getElementById("tour-dots");
  const progressBar = document.getElementById("tour-progress-bar");
  const pauseBtn = document.getElementById("tour-pause");
  const readyCard = document.getElementById("tour-ready-card");

  function renderDots() {
    dotsWrap.innerHTML = STEPS.map((_, idx) => {
      const cls = idx === stepIndex ? "is-current" : idx < stepIndex ? "is-done" : "";
      return `<button type="button" class="tour-dot ${cls}" data-step="${idx}" aria-label="Go to step ${idx + 1}">${idx + 1}</button>`;
    }).join("");
    dotsWrap.querySelectorAll(".tour-dot").forEach((b) => {
      b.addEventListener("click", () => goToStep(parseInt(b.dataset.step, 10)));
    });
  }

  function positionSpotlightAndTooltip() {
    if (!active) return;
    const step = STEPS[stepIndex];
    const target = document.querySelector(step.targetSelector);
    if (!target) return;

    const r = target.getBoundingClientRect();
    const pad = 8;
    const top = Math.max(12, r.top - pad);
    const left = Math.max(12, r.left - pad);
    const width = Math.min(window.innerWidth - left - 12, r.width + pad * 2);
    const height = Math.min(window.innerHeight - 100, r.height + pad * 2);

    spotlight.style.top = `${top}px`;
    spotlight.style.left = `${left}px`;
    spotlight.style.width = `${width}px`;
    spotlight.style.height = `${height}px`;

    // Cursor targets focal point inside highlighted box
    cursor.style.top = `${top + height * step.cursorOffset.y}px`;
    cursor.style.left = `${left + width * step.cursorOffset.x}px`;

    // Position tooltip cleanly without colliding with bottom dock or viewport edges
    const ttW = Math.min(370, window.innerWidth - 32);
    let ttLeft = left + width + 18;
    if (ttLeft + ttW > window.innerWidth - 16) {
      ttLeft = Math.max(16, left - ttW - 18);
    }
    if (ttLeft < 16 || ttLeft + ttW > window.innerWidth - 16) {
      ttLeft = Math.max(16, Math.min(window.innerWidth - ttW - 16, left));
    }
    let ttTop = Math.max(18, Math.min(window.innerHeight - 310, top));
    if (ttLeft >= left && ttLeft <= left + width && ttTop < top + height && ttTop + 210 > top) {
      ttTop = Math.max(18, top - 230);
    }
    tooltip.style.top = `${ttTop}px`;
    tooltip.style.left = `${ttLeft}px`;
  }

  function goToStep(idx) {
    if (idx < 0) idx = 0;
    if (idx >= STEPS.length) {
      finishTour(true);
      return;
    }
    stepIndex = idx;
    elapsedBeforePause = 0;
    stepStartTime = performance.now();
    renderDots();

    const step = STEPS[stepIndex];
    document.getElementById("tour-step-badge").textContent = `STEP ${stepIndex + 1} / ${STEPS.length}`;
    document.getElementById("tour-step-title").textContent = step.title;
    document.getElementById("tour-step-body").textContent = step.body;
    document.getElementById("tour-graphic-stage").innerHTML = step.graphicHtml;
    document.getElementById("tour-prev").disabled = stepIndex === 0;
    document.getElementById("tour-next").textContent = stepIndex === STEPS.length - 1 ? "Finish" : "Next";

    if (typeof step.onEnter === "function") {
      step.onEnter(hooks);
    }

    const target = document.querySelector(step.targetSelector);
    if (target) {
      target.scrollIntoView({ behavior: "smooth", block: "center" });
      setTimeout(positionSpotlightAndTooltip, 320);
      setTimeout(positionSpotlightAndTooltip, 600);
    }
  }

  function tickAutoPlay(now) {
    if (!active) return;
    if (!paused) {
      const elapsed = elapsedBeforePause + (now - stepStartTime);
      const pct = Math.min(100, (elapsed / STEP_DURATION_MS) * 100);
      progressBar.style.width = `${pct}%`;
      if (elapsed >= STEP_DURATION_MS) {
        goToStep(stepIndex + 1);
      }
    }
    rafProgress = requestAnimationFrame(tickAutoPlay);
  }

  function fireGoldConfetti() {
    const c = document.getElementById("tour-confetti-canvas");
    if (!c || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const ctx = c.getContext("2d");
    c.width = window.innerWidth;
    c.height = window.innerHeight;
    const pieces = Array.from({ length: 72 }, () => ({
      x: c.width / 2,
      y: c.height / 2,
      vx: (Math.random() - 0.5) * 14,
      vy: (Math.random() - 0.75) * 14,
      size: 4 + Math.random() * 5,
      color: Math.random() > 0.3 ? "#F5C46B" : "#D4A24C",
      alpha: 1,
    }));
    function draw() {
      ctx.clearRect(0, 0, c.width, c.height);
      let alive = false;
      for (const p of pieces) {
        p.x += p.vx;
        p.y += p.vy;
        p.vy += 0.34;
        p.alpha -= 0.016;
        if (p.alpha > 0) {
          alive = true;
          ctx.globalAlpha = Math.max(0, p.alpha);
          ctx.fillStyle = p.color;
          ctx.fillRect(p.x, p.y, p.size, p.size * 0.65);
        }
      }
      ctx.globalAlpha = 1;
      if (alive) requestAnimationFrame(draw);
      else ctx.clearRect(0, 0, c.width, c.height);
    }
    requestAnimationFrame(draw);
  }

  function startTour() {
    savedSnapshot = hooks.captureUserState();
    active = true;
    paused = false;
    pauseBtn.textContent = "Pause";
    modal.classList.remove("is-open");
    overlay.classList.add("is-active");
    overlay.setAttribute("aria-hidden", "false");
    goToStep(0);
    if (rafProgress) cancelAnimationFrame(rafProgress);
    rafProgress = requestAnimationFrame(tickAutoPlay);
  }

  function finishTour(withCelebration) {
    active = false;
    if (rafProgress) cancelAnimationFrame(rafProgress);
    overlay.classList.remove("is-active");
    overlay.setAttribute("aria-hidden", "true");
    localStorage.setItem(STORAGE_DONE, "true");
    if (savedSnapshot) {
      hooks.restoreUserState(savedSnapshot);
      savedSnapshot = null;
    }
    if (withCelebration) {
      fireGoldConfetti();
      readyCard.classList.add("is-open");
    }
  }

  function togglePause() {
    if (!active) return;
    if (!paused) {
      elapsedBeforePause += performance.now() - stepStartTime;
      paused = true;
      pauseBtn.textContent = "Play";
    } else {
      stepStartTime = performance.now();
      paused = false;
      pauseBtn.textContent = "Pause";
    }
  }

  // Event bindings
  document.getElementById("tour-btn-beginner").addEventListener("click", () => {
    localStorage.setItem(STORAGE_LEVEL, "beginner");
    startTour();
  });

  document.getElementById("tour-btn-experienced").addEventListener("click", () => {
    localStorage.setItem(STORAGE_LEVEL, "experienced");
    localStorage.setItem(STORAGE_DONE, "true");
    modal.classList.remove("is-open");
  });

  document.getElementById("tour-prev").addEventListener("click", () => goToStep(stepIndex - 1));
  document.getElementById("tour-next").addEventListener("click", () => goToStep(stepIndex + 1));
  document.getElementById("tour-skip-step").addEventListener("click", () => goToStep(stepIndex + 1));
  document.getElementById("tour-skip-all").addEventListener("click", () => finishTour(false));
  pauseBtn.addEventListener("click", togglePause);
  document.getElementById("tour-ready-close").addEventListener("click", () => {
    readyCard.classList.remove("is-open");
  });

  window.addEventListener("resize", positionSpotlightAndTooltip, { passive: true });
  window.addEventListener("scroll", positionSpotlightAndTooltip, { passive: true });

  // Keyboard shortcuts
  window.addEventListener("keydown", (e) => {
    if (!active) {
      if (e.key === "Escape" && modal.classList.contains("is-open")) {
        localStorage.setItem(STORAGE_DONE, "true");
        modal.classList.remove("is-open");
      }
      return;
    }
    if (e.key === "ArrowRight") { e.preventDefault(); goToStep(stepIndex + 1); }
    else if (e.key === "ArrowLeft") { e.preventDefault(); goToStep(stepIndex - 1); }
    else if (e.key === " ") { e.preventDefault(); togglePause(); }
    else if (e.key === "Escape") { e.preventDefault(); finishTour(false); }
  });

  // Expose public replay/test API
  const api = {
    openModal: () => modal.classList.add("is-open"),
    startTour,
    resetAndOpen: () => {
      localStorage.removeItem(STORAGE_DONE);
      localStorage.removeItem(STORAGE_LEVEL);
      modal.classList.add("is-open");
    },
  };
  window.strykeTutorial = api;

  const replayBtn = document.getElementById("replay-tutorial-btn");
  if (replayBtn) {
    replayBtn.addEventListener("click", () => api.openModal());
  }

  // Trigger on first visit or ?tour=1
  const forceTour = new URLSearchParams(window.location.search).get("tour") === "1";
  if (forceTour || !localStorage.getItem(STORAGE_DONE)) {
    setTimeout(() => modal.classList.add("is-open"), 550);
  }

  return api;
}
