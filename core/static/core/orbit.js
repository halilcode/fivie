// Dönen afiş halkası (partials/poster_orbit.html). Afişler bir silindirin çevresine dizilir:
// kendi kendine yavaşça döner, sürükleyince çevrilir, bırakınca süzülüp en yakın afişte durur.
(() => {
  const REDUCED = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const AUTO_SPEED = 7;      // derece/saniye
  const IDLE_RESUME = 2500;  // elle çevirdikten sonra kendi dönmesine dönmeden önce bekleme (ms)
  const DRAG_THRESHOLD = 6;  // bu kadar pikselden az kayma tıklama sayılır

  function wrap(deg) {  // -180..180
    deg = ((deg + 180) % 360 + 360) % 360 - 180;
    return deg;
  }

  function setup(root) {
    const stage = root.querySelector(".orbit-stage");
    const items = [...root.querySelectorAll(".orbit-item")];
    const nameEl = root.querySelector("[data-orbit-name]");
    const yearEl = root.querySelector("[data-orbit-year]");
    const n = items.length;
    if (n < 3) return;
    const step = 360 / n;

    let angle = 0;           // önde duran noktanın açısı
    let target = null;       // bir afişe gidiliyorsa varış açısı
    let velocity = 0;        // bırakınca süzülme (derece/saniye)
    let radius = 300;
    let front = -1;
    let lastInput = -Infinity;
    let running = false;
    let last = 0;
    let visible = true;

    function measure() {
      const w = items[0].offsetWidth || 160;
      radius = (w * 1.02) / (2 * Math.tan(Math.PI / n));
    }

    function render() {
      let best = 0, bestAbs = 999;
      for (let i = 0; i < n; i++) {
        const rel = wrap(i * step - angle);
        const rad = rel * Math.PI / 180;
        const c = Math.cos(rad);
        const x = Math.sin(rad) * radius;
        const z = (c - 1) * radius;
        const el = items[i];
        el.style.transform = `translate3d(${x.toFixed(1)}px,0,${z.toFixed(1)}px) rotateY(${rel.toFixed(2)}deg)`;
        const lit = Math.max(0, c);
        el.style.opacity = c < -0.15 ? 0 : (0.25 + 0.75 * lit ** 1.6).toFixed(3);
        el.style.filter = `brightness(${(0.45 + 0.55 * lit ** 2).toFixed(3)}) saturate(${(0.7 + 0.3 * lit).toFixed(3)})`;
        el.style.zIndex = String(Math.round(100 + c * 100));
        el.style.pointerEvents = c < 0.2 ? "none" : "";
        if (Math.abs(rel) < bestAbs) { bestAbs = Math.abs(rel); best = i; }
      }
      if (best !== front) {
        if (front >= 0) { items[front].classList.remove("is-front"); items[front].tabIndex = -1; }
        front = best;
        items[front].classList.add("is-front");
        items[front].tabIndex = 0;
        nameEl.textContent = items[front].dataset.name;
        yearEl.textContent = items[front].dataset.year;
      }
    }

    const nearest = () => ((Math.round(angle / step) % n) + n) % n;

    function goTo(index) {
      // en kısa yoldan o afişi öne getir
      target = angle + wrap(index * step - angle);
      velocity = 0;
      lastInput = performance.now();
      start();
    }

    function tick(now) {
      const dt = Math.min(0.05, (now - last) / 1000);
      last = now;
      if (!dragging) {
        if (target !== null) {
          angle += (target - angle) * Math.min(1, dt * (REDUCED ? 30 : 7));
          if (Math.abs(target - angle) < 0.05) { angle = target; target = null; }
        } else if (Math.abs(velocity) > 4) {
          angle += velocity * dt;
          velocity *= Math.pow(0.012, dt);  // sürtünme
          if (Math.abs(velocity) <= 4) goTo(nearest());
        } else if (!REDUCED && now - lastInput > IDLE_RESUME) {
          angle += AUTO_SPEED * dt;
        }
      }
      render();
      if (running) requestAnimationFrame(tick);
    }

    function start() {
      if (running || !visible || document.hidden) return;
      running = true;
      last = performance.now();
      requestAnimationFrame(tick);
    }
    function stop() { running = false; }

    // ---- sürükleme
    let dragging = false, pointerId = null, startX = 0, lastX = 0, lastT = 0, moved = 0;
    const degPerPx = () => step / (items[0].offsetWidth * 1.1);

    stage.addEventListener("pointerdown", e => {
      if (e.button !== 0) return;
      pointerId = e.pointerId;
      startX = lastX = e.clientX;
      lastT = performance.now();
      moved = 0;
      velocity = 0;
      target = null;
      lastInput = lastT;
    });
    stage.addEventListener("pointermove", e => {
      if (e.pointerId !== pointerId) return;
      const dx = e.clientX - lastX;
      moved = Math.max(moved, Math.abs(e.clientX - startX));
      if (!dragging && moved > DRAG_THRESHOLD) {
        dragging = true;
        stage.classList.add("is-dragging");
        stage.setPointerCapture(pointerId);  // tıklamayı bozmasın diye yalnız sürükleme başlayınca
      }
      if (dragging) {
        const now = performance.now();
        const d = -dx * degPerPx();
        angle += d;
        velocity = d / Math.max(0.008, (now - lastT) / 1000);
        lastT = now;
        lastInput = now;
        start();
      }
      lastX = e.clientX;
    });
    const release = e => {
      if (e.pointerId !== pointerId) return;
      pointerId = null;
      if (dragging) {
        dragging = false;
        stage.classList.remove("is-dragging");
        if (performance.now() - lastT > 80) velocity = 0;  // durup bıraktıysa süzülmesin
        velocity = Math.max(-300, Math.min(300, velocity));  // sert savurmada bile birkaç afiş ilerlesin
        if (Math.abs(velocity) <= 4) goTo(nearest());
        lastInput = performance.now();
      }
    };
    stage.addEventListener("pointerup", release);
    stage.addEventListener("pointercancel", release);

    // ---- tıklama: öndeki afiş yapım sayfasını açar, yandaki öne gelir
    items.forEach((el, i) => {
      el.addEventListener("click", e => {
        if (moved > DRAG_THRESHOLD) { e.preventDefault(); moved = 0; return; }
        if (i !== front) { e.preventDefault(); goTo(i); }
      });
    });

    // ---- düğmeler ve klavye
    root.querySelector("[data-orbit-prev]").addEventListener("click", () => goTo((front - 1 + n) % n));
    root.querySelector("[data-orbit-next]").addEventListener("click", () => goTo((front + 1) % n));
    root.addEventListener("keydown", e => {
      if (e.key === "ArrowLeft") { e.preventDefault(); goTo((front - 1 + n) % n); }
      if (e.key === "ArrowRight") { e.preventDefault(); goTo((front + 1) % n); }
    });
    root.addEventListener("focusin", () => { lastInput = Infinity; });   // klavyeyle gezilirken kendi dönmesin
    root.addEventListener("focusout", () => { lastInput = performance.now(); });
    root.addEventListener("mouseenter", () => { lastInput = Infinity; }); // üstüne gelince dursun
    root.addEventListener("mouseleave", () => { if (!dragging) lastInput = performance.now(); });

    // ---- görünmüyorsa çalışmasın
    new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting;
      visible ? start() : stop();
    }).observe(root);
    document.addEventListener("visibilitychange", () => (document.hidden ? stop() : start()));
    addEventListener("resize", () => { measure(); render(); });

    items.forEach(el => { el.tabIndex = -1; });
    measure();
    render();
    root.classList.add("is-ready");
    start();
  }

  const init = () => document.querySelectorAll("[data-orbit]:not(.is-ready)").forEach(setup);
  document.readyState === "loading" ? document.addEventListener("DOMContentLoaded", init) : init();
})();
