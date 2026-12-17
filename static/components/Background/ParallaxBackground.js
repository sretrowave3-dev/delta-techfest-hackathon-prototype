/**
 * ParallaxBackground — GPU-friendly layered Baroque Creation-of-Adam x Bitcoin backdrop.
 * Uses cached layout bounds, idle rAF sleep (no per-frame forced layout or style churn),
 * and capped-FPS batched gold dust particles.
 */
export function initParallaxBackground() {
  const stage = document.getElementById("bg-stage");
  const artFrame = document.getElementById("bg-art-frame");
  const canvas = document.getElementById("gold-dust-canvas");
  if (!stage || !artFrame) return;

  const prefersReduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const isMobile = window.matchMedia("(max-width: 768px)").matches;

  let rafId = null;
  let dustRaf = null;
  let isPaused = document.hidden;
  let isDashboard = false;

  let targetX = 0;
  let targetY = 0;
  let targetScroll = window.scrollY;
  let curX = 0;
  let curY = 0;
  let curScroll = window.scrollY;
  let maxScroll = Math.max(1, document.documentElement.scrollHeight - window.innerHeight);

  const updateMaxScroll = () => {
    maxScroll = Math.max(1, document.documentElement.scrollHeight - window.innerHeight);
  };

  const applyParallaxVars = () => {
    const scrollRatio = Math.min(1, Math.max(0, curScroll / maxScroll));
    artFrame.style.setProperty("--px-bg", `${(curX * -10).toFixed(2)}px`);
    artFrame.style.setProperty("--py-bg", `${(curY * -7).toFixed(2)}px`);
    artFrame.style.setProperty("--sy-bg", `${(-scrollRatio * 75).toFixed(2)}px`);

    artFrame.style.setProperty("--px-hand", `${(curX * -20).toFixed(2)}px`);
    artFrame.style.setProperty("--py-hand", `${(curY * -14).toFixed(2)}px`);
    artFrame.style.setProperty("--sy-hand-r", `${(scrollRatio * 55).toFixed(2)}px`);
    artFrame.style.setProperty("--sy-hand-l", `${(-scrollRatio * 65).toFixed(2)}px`);

    artFrame.style.setProperty("--px-coin", `${(curX * 30).toFixed(2)}px`);
    artFrame.style.setProperty("--py-coin", `${(curY * 22).toFixed(2)}px`);
    artFrame.style.setProperty("--sy-coin", `${(-scrollRatio * 115).toFixed(2)}px`);
  };

  const scheduleParallax = () => {
    if (prefersReduced || isPaused || rafId !== null) return;
    rafId = requestAnimationFrame(tickParallax);
  };

  const tickParallax = () => {
    rafId = null;
    if (isPaused) return;
    curX += (targetX - curX) * 0.09;
    curY += (targetY - curY) * 0.09;
    curScroll += (targetScroll - curScroll) * 0.14;

    applyParallaxVars();

    const dx = Math.abs(targetX - curX);
    const dy = Math.abs(targetY - curY);
    const ds = Math.abs(targetScroll - curScroll);
    if (dx > 0.002 || dy > 0.002 || ds > 0.5) {
      rafId = requestAnimationFrame(tickParallax);
    }
  };

  if (!prefersReduced) {
    applyParallaxVars();
    if (!isMobile) {
      window.addEventListener(
        "mousemove",
        (e) => {
          targetX = (e.clientX / Math.max(1, window.innerWidth) - 0.5) * 2;
          targetY = (e.clientY / Math.max(1, window.innerHeight) - 0.5) * 2;
          scheduleParallax();
        },
        { passive: true }
      );
    }
  }

  // Rising gold dust motes (capped at ~30fps, paused while scrolled into dense dashboard)
  if (canvas && !prefersReduced) {
    const ctx = canvas.getContext("2d");
    const count = isMobile ? 12 : 24;
    let w = 0;
    let h = 0;
    let lastDustTs = 0;

    const resize = () => {
      // Slightly reduced internal backing resolution avoids huge 4K canvas fills
      const scale = Math.min(1, 1280 / Math.max(1, window.innerWidth));
      w = canvas.width = Math.max(320, Math.floor(window.innerWidth * scale));
      h = canvas.height = Math.max(240, Math.floor(window.innerHeight * scale));
      updateMaxScroll();
    };
    resize();
    window.addEventListener("resize", resize, { passive: true });

    const motes = Array.from({ length: count }, (_, i) => ({
      x: (i * 0.6180339) % 1,
      y: (i * 0.381966) % 1,
      r: 0.9 + (i % 3) * 0.7,
      vy: 0.001 + (i % 5) * 0.00035,
      vx: ((i % 7) - 3) * 0.00012,
      phase: i * 0.8,
    }));

    const drawDust = (now) => {
      if (!isPaused && !isDashboard && now - lastDustTs >= 33) {
        lastDustTs = now;
        ctx.clearRect(0, 0, w, h);
        const t = now * 0.001;
        ctx.fillStyle = "rgba(245, 196, 107, 0.36)";
        ctx.beginPath();
        for (const m of motes) {
          m.y -= m.vy;
          m.x += m.vx + Math.sin(t + m.phase) * 0.00015;
          if (m.y < -0.02) {
            m.y = 1.02;
            m.x = Math.random();
          }
          if (m.x < 0) m.x += 1;
          if (m.x > 1) m.x -= 1;

          const px = m.x * w;
          const py = m.y * h;
          ctx.moveTo(px + m.r, py);
          ctx.arc(px, py, m.r, 0, Math.PI * 2);
        }
        ctx.fill();
      }
      dustRaf = requestAnimationFrame(drawDust);
    };
    dustRaf = requestAnimationFrame(drawDust);
  }

  const updateScrollMode = () => {
    targetScroll = window.scrollY;
    const threshold = Math.min(440, window.innerHeight * 0.58);
    isDashboard = window.scrollY > threshold;
    stage.classList.toggle("is-dashboard", isDashboard);
    scheduleParallax();
  };
  window.addEventListener("scroll", updateScrollMode, { passive: true });
  window.addEventListener("resize", updateMaxScroll, { passive: true });
  updateScrollMode();

  document.addEventListener("visibilitychange", () => {
    isPaused = document.hidden;
    stage.classList.toggle("is-paused", isPaused);
    if (!isPaused) scheduleParallax();
  });

  return () => {
    if (rafId) cancelAnimationFrame(rafId);
    if (dustRaf) cancelAnimationFrame(dustRaf);
  };
}
