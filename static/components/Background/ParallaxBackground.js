/**
 * ParallaxBackground — Layered Baroque Creation-of-Adam x Bitcoin backdrop.
 * Combines smooth mouse parallax + continuous scroll-driven multi-depth motion
 * (without moving any foreground text or data), plus gold dust particles.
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

  let targetX = 0;
  let targetY = 0;
  let curX = 0;
  let curY = 0;
  let curScroll = window.scrollY;

  if (!prefersReduced) {
    if (!isMobile) {
      window.addEventListener(
        "mousemove",
        (e) => {
          targetX = (e.clientX / Math.max(1, window.innerWidth) - 0.5) * 2;
          targetY = (e.clientY / Math.max(1, window.innerHeight) - 0.5) * 2;
        },
        { passive: true }
      );
    }

    const tickParallax = () => {
      if (!isPaused) {
        curX += (targetX - curX) * 0.06;
        curY += (targetY - curY) * 0.06;
        curScroll += (window.scrollY - curScroll) * 0.09;

        const maxScroll = Math.max(1, document.documentElement.scrollHeight - window.innerHeight);
        const scrollRatio = Math.min(1, Math.max(0, curScroll / maxScroll));

        // Multi-depth scroll drift + mouse parallax (GPU-only CSS vars)
        const syBg = -scrollRatio * 75;
        const syHandR = scrollRatio * 55;
        const syHandL = -scrollRatio * 65;
        const syCoin = -scrollRatio * 115;

        artFrame.style.setProperty("--px-bg", `${(curX * -10).toFixed(2)}px`);
        artFrame.style.setProperty("--py-bg", `${(curY * -7).toFixed(2)}px`);
        artFrame.style.setProperty("--sy-bg", `${syBg.toFixed(2)}px`);

        artFrame.style.setProperty("--px-hand", `${(curX * -20).toFixed(2)}px`);
        artFrame.style.setProperty("--py-hand", `${(curY * -14).toFixed(2)}px`);
        artFrame.style.setProperty("--sy-hand-r", `${syHandR.toFixed(2)}px`);
        artFrame.style.setProperty("--sy-hand-l", `${syHandL.toFixed(2)}px`);

        artFrame.style.setProperty("--px-coin", `${(curX * 30).toFixed(2)}px`);
        artFrame.style.setProperty("--py-coin", `${(curY * 22).toFixed(2)}px`);
        artFrame.style.setProperty("--sy-coin", `${syCoin.toFixed(2)}px`);
      }
      rafId = requestAnimationFrame(tickParallax);
    };
    rafId = requestAnimationFrame(tickParallax);
  }

  // Rising gold dust motes
  if (canvas && !prefersReduced) {
    const ctx = canvas.getContext("2d");
    const count = isMobile ? 18 : 48;
    let w = 0;
    let h = 0;

    const resize = () => {
      w = canvas.width = window.innerWidth;
      h = canvas.height = window.innerHeight;
    };
    resize();
    window.addEventListener("resize", resize, { passive: true });

    const motes = Array.from({ length: count }, (_, i) => ({
      x: (i * 0.6180339) % 1,
      y: (i * 0.381966) % 1,
      r: 0.9 + (i % 3) * 0.8,
      vy: 0.0005 + (i % 5) * 0.0002,
      vx: ((i % 7) - 3) * 0.00006,
      alpha: 0.22 + (i % 4) * 0.14,
      phase: i * 0.8,
    }));

    const drawDust = (now) => {
      if (!isPaused) {
        ctx.clearRect(0, 0, w, h);
        const t = now * 0.001;
        for (const m of motes) {
          m.y -= m.vy;
          m.x += m.vx + Math.sin(t + m.phase) * 0.00009;
          if (m.y < -0.02) {
            m.y = 1.02;
            m.x = Math.random();
          }
          if (m.x < 0) m.x += 1;
          if (m.x > 1) m.x -= 1;

          const px = m.x * w;
          const py = m.y * h;
          const twinkle = 0.65 + 0.35 * Math.sin(t * 1.9 + m.phase);
          ctx.beginPath();
          ctx.arc(px, py, m.r, 0, Math.PI * 2);
          ctx.fillStyle = `rgba(245, 196, 107, ${(m.alpha * twinkle).toFixed(3)})`;
          ctx.fill();
        }
      }
      dustRaf = requestAnimationFrame(drawDust);
    };
    dustRaf = requestAnimationFrame(drawDust);
  }

  const updateScrollMode = () => {
    const threshold = Math.min(440, window.innerHeight * 0.58);
    stage.classList.toggle("is-dashboard", window.scrollY > threshold);
  };
  window.addEventListener("scroll", updateScrollMode, { passive: true });
  updateScrollMode();

  document.addEventListener("visibilitychange", () => {
    isPaused = document.hidden;
    stage.classList.toggle("is-paused", isPaused);
  });

  return () => {
    if (rafId) cancelAnimationFrame(rafId);
    if (dustRaf) cancelAnimationFrame(dustRaf);
  };
}
