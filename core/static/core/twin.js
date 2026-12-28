/* İzleme İkizini Bul
 * Giriş → 5 yapım seçimi (arkada hızla akan afişler) → seçilenler kara deliğe çekilir → dönen dünyada
 * tarama (10 sn) → ikiz bulundu: Türkiye haritasında il/ilçe ve 3 öneri.
 * Efektler iki <canvas> (arka: yıldızlar, ikiz yıldız, kara delik, dünya; ön: kıvılcım, halka, konfeti)
 * ve birkaç DOM öğesiyle çizilir; dış kütüphane yok. Dünya verisi twin-world.js'ten gelir. */
(() => {
  'use strict';

  const root = document.querySelector('[data-twin]');
  const dataEl = document.getElementById('twin-data');
  if (!root || !dataEl) return;

  const DATA = JSON.parse(dataEl.textContent);
  const WORLD = window.TWIN_WORLD || null;
  const REDUCE = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const PICKS = DATA.picks || 5;
  const SEARCH_MS = 10000;
  const TAU = Math.PI * 2;
  const DEG = Math.PI / 180;
  const COLORS = ['#c084fc', '#f472b6', '#fb923c', '#22d3ee', '#facc15', '#ffffff', '#a855f7', '#ec4899'];

  const $ = (s, el = root) => el.querySelector(s);
  const $$ = (s, el = root) => [...el.querySelectorAll(s)];
  const rand = (a, b) => a + Math.random() * (b - a);
  const pickOne = (a) => a[(Math.random() * a.length) | 0];
  const clamp = (v, a = 0, b = 1) => (v < a ? a : v > b ? b : v);
  const lerp = (a, b, t) => a + (b - a) * t;
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const ease = {
    out3: (t) => 1 - (1 - t) ** 3,
    in3: (t) => t * t * t,
    io3: (t) => (t < 0.5 ? 4 * t * t * t : 1 - (-2 * t + 2) ** 3 / 2),
    outBack: (t) => 1 + 2.70158 * (t - 1) ** 3 + 1.70158 * (t - 1) ** 2,
  };
  const trLower = (s) => s.toLocaleLowerCase('tr');
  const liveEl = $('[data-live]');
  const say = (t) => { if (liveEl) liveEl.textContent = t; };
  const toast = (t) => window.dispatchEvent(new CustomEvent('toast', { detail: t }));

  function shuffle(a) {
    for (let i = a.length - 1; i > 0; i--) { const j = (Math.random() * (i + 1)) | 0; [a[i], a[j]] = [a[j], a[i]]; }
    return a;
  }
  function img(src, lazy = false) {
    const im = new Image();
    im.alt = ''; im.decoding = 'async';
    if (lazy) im.loading = 'lazy';
    im.src = src;
    return im;
  }
  function box(el) {
    const r = root.getBoundingClientRect(), a = el.getBoundingClientRect();
    const x = a.left - r.left, y = a.top - r.top;
    return { x, y, w: a.width, h: a.height, cx: x + a.width / 2, cy: y + a.height / 2 };
  }

  // ================================================================ çizim döngüsü
  const backCv = $('[data-fx="back"]'), frontCv = $('[data-fx="front"]');
  const bctx = backCv.getContext('2d'), fctx = frontCv.getContext('2d');
  const view = { w: 1, h: 1, fh: 1, dpr: 1 };
  const layers = [];
  let scene = 'intro', globe = null;
  const MAX_PIXELS = 2.4e6; // tuval başına; büyük ve yoğun ekranlarda çözünürlük buna göre düşer
  let quality = 1, sized = '', stale = true, frontDirty = false;

  function resize() {
    const r = root.getBoundingClientRect();
    const w = Math.max(1, Math.round(r.width)), h = Math.max(1, Math.round(r.height));
    const key = `${w}x${h}x${quality}x${window.innerHeight}`;
    const changed = key !== sized;
    if (changed) {
      sized = key;
      view.w = w; view.h = h;
      view.fh = Math.min(h, window.innerHeight); // ön tuval yalnız ekran kadar; uzun sayfada kaydırmayı izler
      view.dpr = Math.min(window.devicePixelRatio || 1, 2, Math.sqrt(MAX_PIXELS / (w * h))) * quality;
      backCv.width = Math.round(w * view.dpr); backCv.height = Math.round(h * view.dpr);
      bctx.setTransform(view.dpr, 0, 0, view.dpr, 0, 0);
      frontCv.width = Math.round(w * view.dpr); frontCv.height = Math.round(view.fh * view.dpr);
      frontCv.style.height = `${view.fh}px`;
    }
    for (const l of layers) if (l.resize && (changed || l !== Stars)) l.resize();
    stale = true;
    kick();
  }
  function add(layer, z = 0, front = false) {
    layer.z = z; layer.front = front;
    layers.push(layer); layers.sort((a, b) => a.z - b.z);
    if (layer.resize) layer.resize();
    kick();
    return layer;
  }
  function drop(layer) { const i = layers.indexOf(layer); if (i >= 0) layers.splice(i, 1); }

  let raf = 0, last = 0, clock = 0, slow = 0, sampled = 0;
  function frame(now) {
    raf = -1; // kare sürerken kick() ikinci bir döngü başlatmasın
    const gap = last ? now - last : 16;
    const dt = Math.min(0.05, gap / 1000);
    last = now; clock += dt;
    // Cihaz sürekli yavaşsa çözünürlüğü kademeli düşür. Tek tük takılmalar ve arkada kalan sekme sayılmaz
    if (gap < 200) { sampled++; if (gap > 24) slow++; }
    if (sampled >= 90) {
      if (slow > 54 && quality > 0.6) { quality *= 0.75; resize(); }
      sampled = slow = 0;
    }

    const still = scene === 'found' && !globe; // sonuç ekranında yıldızlar durur, arka tuval bir kez çizilir
    const paintBack = !still || stale;
    stale = false;
    if (paintBack) bctx.clearRect(0, 0, view.w, view.h);
    const live = Sparks.list.length + Rings.list.length + Confetti.list.length > 0;
    if (live) {
      const oy = clamp(-root.getBoundingClientRect().top, 0, view.h - view.fh), d = view.dpr;
      frontCv.style.transform = oy ? `translateY(${oy}px)` : '';
      fctx.setTransform(d, 0, 0, d, 0, -oy * d);
      fctx.clearRect(0, oy, view.w, view.fh);
    } else if (frontDirty) {
      fctx.setTransform(1, 0, 0, 1, 0, 0);
      fctx.clearRect(0, 0, frontCv.width, frontCv.height);
    }
    frontDirty = live;
    for (let i = 0; i < layers.length; i++) {
      const L = layers[i];
      if (L.front ? !live : !paintBack) continue;
      if (L.update && L.update(dt, clock) === false) { layers.splice(i--, 1); continue; }
      if (L.draw) L.draw(L.front ? fctx : bctx);
    }
    raf = 0;
    if (!document.hidden && (!still || live || stale)) raf = requestAnimationFrame(frame);
  }
  function kick() { if (!raf && !document.hidden) { last = 0; raf = requestAnimationFrame(frame); } }
  document.addEventListener('visibilitychange', kick);

  // ================================================================ yıldızlar
  const Stars = {
    list: [], speed: 1, hole: null,
    resize() {
      const n = Math.min(380, Math.round((view.w * view.h) / 4600));
      this.list = Array.from({ length: n }, () => ({
        x: Math.random() * view.w, y: Math.random() * view.h, s: Math.random() ** 3 * 1.6 + 0.5,
        p: Math.random() * TAU, f: rand(0.6, 2.2), v: rand(4, 14),
      }));
    },
    update(dt) {
      const sp = REDUCE ? 0.3 : this.speed;
      for (const s of this.list) {
        s.p += dt * s.f;
        s.y += s.v * dt * sp;
        if (s.y > view.h + 4) { s.y = -4; s.x = Math.random() * view.w; }
      }
    },
    draw(c) {
      const h = this.hole;
      const streak = this.speed > 2.4 && !REDUCE ? Math.min(30, this.speed * 3) : 0;
      c.fillStyle = '#fff';
      for (const s of this.list) {
        let x = s.x, y = s.y;
        if (h) { // kara deliğin çevresinde girdap ve çekim
          const dx = x - h.x, dy = y - h.y, d = Math.hypot(dx, dy) || 1;
          const tw = h.twist * Math.exp(-d / (h.R * 7));
          const k = 1 - h.pull * Math.exp(-d / (h.R * 10));
          const cs = Math.cos(tw), sn = Math.sin(tw);
          x = h.x + (dx * cs - dy * sn) * k;
          y = h.y + (dx * sn + dy * cs) * k;
          if (Math.hypot(x - h.x, y - h.y) < h.r * 1.05) continue;
        }
        const a = 0.18 + 0.5 * (0.5 + 0.5 * Math.sin(s.p));
        c.globalAlpha = a;
        c.fillRect(x, y, s.s, s.s);
        if (streak) { c.globalAlpha = a * 0.35; c.fillRect(x, y - streak * s.s * 0.5, s.s * 0.7, streak * s.s * 0.5); }
      }
      c.globalAlpha = 1;
    },
  };
  add(Stars, 0);

  // ================================================================ kıvılcım, halka, konfeti (ön tuval)
  const Sparks = {
    list: [],
    update(dt) {
      const L = this.list;
      for (let i = L.length - 1; i >= 0; i--) {
        const p = L[i];
        p.t += dt;
        if (p.t >= p.life) { L.splice(i, 1); continue; }
        if (p.hole) { // kara deliğe sarmal çizerek düşer
          const h = p.hole;
          let dx = p.x - h.x, dy = (p.y - h.y) / 0.62, r = Math.hypot(dx, dy), a = Math.atan2(dy, dx);
          a -= dt * (1.6 + 150 / Math.max(r, 24));
          r -= dt * (50 + 9000 / Math.max(r, 30));
          if (r < h.r * 1.02) { L.splice(i, 1); continue; }
          p.x = h.x + Math.cos(a) * r; p.y = h.y + Math.sin(a) * r * 0.62;
        } else {
          const drag = Math.pow(p.drag, dt * 60);
          p.vx *= drag; p.vy = p.vy * drag + p.g * dt;
          p.x += p.vx * dt; p.y += p.vy * dt;
        }
      }
    },
    draw(c) {
      if (!this.list.length) return;
      c.globalCompositeOperation = 'lighter';
      for (const p of this.list) {
        const k = 1 - p.t / p.life;
        c.globalAlpha = Math.min(1, k * 1.4) * p.a;
        c.fillStyle = p.color;
        c.beginPath(); c.arc(p.x, p.y, p.size * (0.35 + 0.65 * k), 0, TAU); c.fill();
      }
      c.globalAlpha = 1;
      c.globalCompositeOperation = 'source-over';
    },
  };
  add(Sparks, 10, true);

  function burst(x, y, n, o = {}) {
    kick();
    if (REDUCE) n = Math.ceil(n / 4);
    for (let i = 0; i < n; i++) {
      const a = o.angle != null ? o.angle + rand(-o.spread, o.spread) : rand(0, TAU);
      const v = rand(o.min ?? 60, o.max ?? 320);
      Sparks.list.push({
        x, y, vx: Math.cos(a) * v, vy: Math.sin(a) * v, g: o.g ?? 0, drag: o.drag ?? 0.92,
        life: rand(0.45, o.life ?? 1.1), t: 0, size: rand(1, o.size ?? 2.6), a: 1,
        color: o.colors ? o.colors[i % o.colors.length] : COLORS[i % COLORS.length],
      });
    }
  }

  const Rings = {
    list: [],
    update(dt) { this.list = this.list.filter((r) => (r.t += dt) < r.life); },
    draw(c) {
      for (const r of this.list) {
        const k = r.t / r.life;
        c.globalAlpha = (1 - k) * r.a;
        c.strokeStyle = r.color;
        c.lineWidth = Math.max(0.5, r.width * (1 - k));
        c.beginPath(); c.arc(r.x, r.y, lerp(r.r0, r.r1, ease.out3(k)), 0, TAU); c.stroke();
      }
      c.globalAlpha = 1;
    },
  };
  add(Rings, 11, true);
  function ring(x, y, r0, r1, o = {}) {
    kick();
    Rings.list.push({ x, y, r0, r1, t: 0, life: o.life ?? 0.8, width: o.width ?? 3, color: o.color ?? '#f0abfc', a: o.a ?? 0.9 });
  }

  const Confetti = {
    list: [],
    update(dt) {
      const L = this.list;
      for (let i = L.length - 1; i >= 0; i--) {
        const p = L[i];
        p.t += dt;
        if (p.t > p.life || p.y > view.h + 40) { L.splice(i, 1); continue; }
        const drag = Math.pow(0.985, dt * 60);
        p.vx = p.vx * drag + Math.sin(p.t * p.wob) * 14 * dt;
        p.vy = p.vy * drag + 520 * dt;
        p.x += p.vx * dt; p.y += p.vy * dt;
        p.rot += p.vr * dt; p.flip += p.vf * dt;
      }
    },
    draw(c) {
      for (const p of this.list) {
        c.globalAlpha = clamp((p.life - p.t) * 2);
        c.fillStyle = p.color;
        c.save();
        c.translate(p.x, p.y); c.rotate(p.rot); c.scale(1, Math.cos(p.flip));
        if (p.round) { c.beginPath(); c.arc(0, 0, p.w * 0.45, 0, TAU); c.fill(); } else c.fillRect(-p.w / 2, -p.h / 2, p.w, p.h);
        c.restore();
      }
      c.globalAlpha = 1;
    },
  };
  add(Confetti, 12, true);
  function confetti(x, y, n, o = {}) {
    kick();
    if (REDUCE) n = Math.ceil(n / 5);
    for (let i = 0; i < n; i++) {
      const a = (o.angle ?? -Math.PI / 2) + rand(-(o.spread ?? 0.9), o.spread ?? 0.9);
      const v = rand(o.min ?? 320, o.max ?? 900);
      Confetti.list.push({
        x, y, vx: Math.cos(a) * v, vy: Math.sin(a) * v, t: 0, life: rand(2.4, 3.6),
        w: rand(6, 11), h: rand(3, 6), rot: rand(0, TAU), vr: rand(-9, 9), flip: rand(0, TAU), vf: rand(4, 12),
        wob: rand(2, 5), round: Math.random() < 0.2, color: COLORS[(Math.random() * COLORS.length) | 0],
      });
    }
  }

  const flashEl = $('.twin-flash');
  function flash(peak = 1, ms = 700) {
    if (REDUCE) return;
    flashEl.animate([{ opacity: 0 }, { opacity: peak, offset: 0.15 }, { opacity: 0 }], { duration: ms, easing: 'ease-out' });
  }
  function shake(px) {
    if (REDUCE) return;
    const k = [];
    for (let i = 0; i < 6; i++) k.push({ transform: `translate(${rand(-px, px).toFixed(1)}px, ${rand(-px, px).toFixed(1)}px)` });
    k.push({ transform: 'none' });
    root.animate(k, { duration: 380, easing: 'ease-out' });
  }

  // ================================================================ sahneler
  async function swap(to, fast = false) {
    const from = $(`[data-scene="${scene}"]`), next = $(`[data-scene="${to}"]`);
    if (from && from !== next && !from.hidden) {
      if (!REDUCE) {
        await from.animate([{ opacity: 1, transform: 'none' }, { opacity: 0, transform: 'translateY(-14px) scale(.98)' }],
          { duration: fast ? 200 : 360, easing: 'cubic-bezier(.4,0,1,1)', fill: 'forwards' }).finished.catch(() => {});
      }
      from.hidden = true;
      from.getAnimations().forEach((a) => a.cancel());
    }
    scene = to;
    root.dataset.stage = to;
    next.hidden = false;
    if (!REDUCE) next.animate([{ opacity: 0, transform: 'translateY(18px) scale(.985)' }, { opacity: 1, transform: 'none' }],
      { duration: 520, easing: 'cubic-bezier(.2,.8,.2,1)' });
    resize();
  }

  // ================================================================ 1. giriş: birbirinin etrafında dönen iki yıldız
  class Binary {
    constructor(el) {
      this.el = el; this.a = 0; this.v = 1.5; this.merge = 0; this.alpha = 0; this.hot = false; this.trail = [[], []];
    }
    resize() { const b = box(this.el); this.cx = b.cx; this.cy = b.cy; this.R = Math.min(b.w * 0.3, 56); }
    start() { return new Promise((res) => { this.merging = true; this.done = res; }); }
    update(dt) {
      this.alpha = Math.min(1, this.alpha + dt * 1.2);
      const target = this.merging ? 24 : this.hot ? 4.8 : REDUCE ? 0.4 : 1.6;
      this.v = lerp(this.v, target, Math.min(1, dt * (this.merging ? 2.4 : 3)));
      this.a += this.v * dt;
      if (this.merging) this.merge = Math.min(1, this.merge + dt / 0.8);
      const R = this.R * (1 - ease.in3(this.merge));
      for (let k = 0; k < 2; k++) {
        const a = this.a + k * Math.PI;
        this.trail[k].unshift({ x: this.cx + Math.cos(a) * R, y: this.cy + Math.sin(a) * R * 0.36, z: Math.sin(a) });
        if (this.trail[k].length > 30) this.trail[k].pop();
      }
      if (this.merge >= 1) {
        burst(this.cx, this.cy, 80, { min: 140, max: 700, life: 1.3, size: 3 });
        ring(this.cx, this.cy, 6, Math.max(view.w, view.h) * 0.7, { life: 1.1, width: 7, color: '#f0abfc' });
        ring(this.cx, this.cy, 4, Math.max(view.w, view.h) * 0.4, { life: 0.8, width: 4, color: '#67e8f9' });
        flash(0.5, 600);
        if (this.done) this.done();
        return false;
      }
    }
    draw(c) {
      const cols = ['232,121,249', '34,211,238'];
      const shrink = 1 - ease.in3(this.merge);
      c.globalCompositeOperation = 'lighter';
      const g = c.createRadialGradient(this.cx, this.cy, 0, this.cx, this.cy, this.R * 2.8);
      g.addColorStop(0, `rgba(168,85,247,${0.22 * this.alpha + this.merge * 0.6})`);
      g.addColorStop(1, 'rgba(168,85,247,0)');
      c.fillStyle = g; c.beginPath(); c.arc(this.cx, this.cy, this.R * 2.8, 0, TAU); c.fill();
      c.strokeStyle = `rgba(255,255,255,${0.09 * this.alpha})`; c.lineWidth = 1;
      c.beginPath(); c.ellipse(this.cx, this.cy, this.R * shrink + 0.01, this.R * 0.36 * shrink + 0.01, 0, 0, TAU); c.stroke();
      const order = (this.trail[0][0]?.z ?? 0) < (this.trail[1][0]?.z ?? 0) ? [0, 1] : [1, 0];
      c.lineCap = 'round';
      for (const k of order) {
        const tr = this.trail[k];
        if (!tr.length) continue;
        for (let i = 1; i < tr.length; i++) {
          const f = 1 - i / tr.length;
          c.strokeStyle = `rgba(${cols[k]},${f * 0.55 * this.alpha})`;
          c.lineWidth = f * 5;
          c.beginPath(); c.moveTo(tr[i - 1].x, tr[i - 1].y); c.lineTo(tr[i].x, tr[i].y); c.stroke();
        }
        const p = tr[0], s = 1 + p.z * 0.24;
        const og = c.createRadialGradient(p.x, p.y, 0, p.x, p.y, 28 * s);
        og.addColorStop(0, `rgba(255,255,255,${this.alpha})`);
        og.addColorStop(0.16, `rgba(${cols[k]},${0.95 * this.alpha})`);
        og.addColorStop(1, `rgba(${cols[k]},0)`);
        c.fillStyle = og; c.beginPath(); c.arc(p.x, p.y, 28 * s, 0, TAU); c.fill();
      }
      c.globalCompositeOperation = 'source-over';
    }
  }

  const emblem = $('[data-emblem]');
  const binary = emblem ? add(new Binary(emblem), 2) : null;
  const startBtn = $('[data-start]');
  if (startBtn && binary) {
    startBtn.addEventListener('pointerenter', () => { binary.hot = true; });
    startBtn.addEventListener('pointerleave', () => { binary.hot = false; });
    startBtn.addEventListener('focus', () => { binary.hot = true; });
    startBtn.addEventListener('blur', () => { binary.hot = false; });
  }

  // ================================================================ 2. seçim
  const rain = { el: $('.twin-rain'), tilt: $('.twin-rain-tilt'), anims: [] };
  function buildRain() {
    if (rain.anims.length || REDUCE || !(DATA.rain || []).length) return;
    const urls = shuffle([...DATA.rain]);
    const small = view.w < 700;
    const colW = small ? 76 : 108, gap = small ? 10 : 16, ph = colW * 1.5;
    rain.tilt.style.setProperty('--col', `${colW}px`);
    rain.tilt.style.setProperty('--gap', `${gap}px`);
    const per = Math.ceil((view.h * 1.9) / (ph + gap)) + 1;
    const cols = Math.ceil((view.w * 1.45) / (colW + gap)) + 1;
    const dist = per * (ph + gap);
    let k = 0;
    for (let c = 0; c < cols; c++) {
      const col = document.createElement('div');
      col.className = 'twin-rain-col';
      const set = Array.from({ length: per }, () => urls[k++ % urls.length]);
      for (const u of set.concat(set)) col.appendChild(img(u));
      rain.tilt.appendChild(col);
      const ms = (dist / rand(420, 720)) * 1000;
      const anim = col.animate([{ transform: `translate3d(0,${-dist}px,0)` }, { transform: 'translate3d(0,0,0)' }],
        { duration: ms, iterations: Infinity });
      anim.currentTime = Math.random() * ms;
      rain.anims.push(anim);
    }
  }
  function rainRate(r) {
    for (const a of rain.anims) { if (a.updatePlaybackRate) a.updatePlaybackRate(r); else a.playbackRate = r; }
  }

  const grid = $('[data-grid]');
  const slots = $$('[data-slot]');
  const goBtn = $('[data-go]'), goLabel = $('[data-go-label]');
  const countEl = $('[data-count]'), meter = $$('[data-meter] i'), hintEl = $('[data-hint]');
  const searchEl = $('[data-search]'), emptyEl = $('[data-empty]');
  const picks = [];
  const tiles = [];

  function ratingText(r) { return r ? `★ ${(r / 2).toLocaleString('tr-TR')}` : ''; }
  function buildGrid() {
    if (!grid || tiles.length) return;
    const frag = document.createDocumentFragment();
    (DATA.watched || []).forEach((t, i) => {
      const el = document.createElement('button');
      el.type = 'button'; el.className = 'twin-tile';
      el.setAttribute('aria-pressed', 'false');
      el.setAttribute('aria-label', [t.name, t.year].filter(Boolean).join(', '));
      el.style.setProperty('--i', Math.min(i, 36));
      const art = document.createElement('span');
      art.className = 'twin-tile-art'; art.style.setProperty('--h', t.hue);
      if (t.poster) art.appendChild(img(t.poster, true));
      else { const ph = document.createElement('span'); ph.className = 'twin-tile-ph'; ph.textContent = t.name; art.appendChild(ph); }
      const badge = document.createElement('span'); badge.className = 'twin-tile-badge'; art.appendChild(badge);
      const name = document.createElement('span'); name.className = 'twin-tile-name'; name.textContent = t.name;
      const meta = document.createElement('span'); meta.className = 'twin-tile-meta';
      meta.textContent = [t.year, t.kind, ratingText(t.rating)].filter(Boolean).join(' · ');
      el.append(art, name, meta);
      const tile = { t, el, art, badge, key: trLower(t.name), landed: false };
      el.addEventListener('click', () => toggle(tile));
      tiles.push(tile);
      frag.appendChild(el);
    });
    grid.appendChild(frag);
  }

  function toggle(tile) {
    if (scene !== 'pick' || busy) return;
    const k = picks.indexOf(tile);
    if (k >= 0) { unpick(k); return; }
    if (picks.length >= PICKS) { nudge(); return; }
    picks.push(tile);
    tile.landed = false;
    tile.el.classList.add('is-picked');
    tile.el.setAttribute('aria-pressed', 'true');
    const b = box(tile.art);
    burst(b.cx, b.cy, 18, { min: 60, max: 280, life: 0.75, size: 2.4 });
    flyTo(tile);
    refresh();
  }
  function unpick(k) {
    const [tile] = picks.splice(k, 1);
    tile.el.classList.remove('is-picked');
    tile.el.setAttribute('aria-pressed', 'false');
    renderSlots(k);
    refresh();
  }
  slots.forEach((s, i) => s.addEventListener('click', () => { if (picks[i] && scene === 'pick' && !busy) unpick(i); }));

  function flyTo(tile) {
    const i = picks.indexOf(tile), slot = slots[i];
    const from = tile.art.getBoundingClientRect(), to = slot.getBoundingClientRect();
    renderSlots();
    const fly = document.createElement('div');
    fly.className = 'twin-fly';
    fly.style.setProperty('--h', tile.t.hue);
    Object.assign(fly.style, { left: `${from.left}px`, top: `${from.top}px`, width: `${from.width}px`, height: `${from.height}px` });
    if (tile.t.poster) fly.appendChild(img(tile.t.poster));
    document.body.appendChild(fly);
    const dx = to.left + to.width / 2 - (from.left + from.width / 2);
    const dy = to.top + to.height / 2 - (from.top + from.height / 2);
    const s = to.width / from.width;
    const anim = fly.animate([
      { transform: 'translate(0,0) scale(1) rotate(0deg)' },
      { transform: `translate(${dx * 0.4}px, ${dy * 0.4 - 80}px) scale(${(1 + s) / 2 + 0.1}) rotate(-12deg)`, offset: 0.42 },
      { transform: `translate(${dx}px, ${dy}px) scale(${s}) rotate(0deg)` },
    ], { duration: REDUCE ? 1 : 640, easing: 'cubic-bezier(.5,0,.25,1)', fill: 'forwards' });
    const land = () => {
      fly.remove();
      if (!picks.includes(tile)) return; // uçarken vazgeçildi
      tile.landed = true;
      renderSlots();
      const sl = slots[picks.indexOf(tile)];
      sl.animate([{ transform: 'scale(1.4)' }, { transform: 'scale(.9)' }, { transform: 'scale(1)' }],
        { duration: 500, easing: 'cubic-bezier(.3,1.6,.5,1)' });
      const b = box(sl);
      burst(b.cx, b.cy, 24, { min: 70, max: 320, life: 0.85, size: 2.6 });
      ring(b.cx, b.cy, 10, 50, { life: 0.6, width: 3, color: '#f0abfc' });
    };
    anim.onfinish = land;
    anim.oncancel = () => fly.remove();
  }

  function renderSlots(shiftFrom = -1) {
    slots.forEach((slot, i) => {
      const tile = picks[i];
      const im = slot.querySelector('img');
      const filled = !!(tile && tile.landed);
      slot.classList.toggle('is-filled', filled);
      slot.classList.toggle('is-incoming', !!(tile && !tile.landed));
      if (filled) {
        if (tile.t.poster && im.getAttribute('src') !== tile.t.poster) im.src = tile.t.poster;
        if (!tile.t.poster) im.removeAttribute('src');
        slot.style.setProperty('--h', tile.t.hue);
        slot.setAttribute('aria-label', `${i + 1}. seçim: ${tile.t.name}. Kaldırmak için dokun.`);
        if (shiftFrom >= 0 && i >= shiftFrom && !REDUCE) {
          slot.animate([{ transform: 'translateX(52px)', opacity: 0.3 }, { transform: 'none', opacity: 1 }],
            { duration: 380, easing: 'cubic-bezier(.2,.9,.3,1.2)' });
        }
      } else {
        im.removeAttribute('src');
        slot.setAttribute('aria-label', `${i + 1}. seçim boş`);
      }
    });
    picks.forEach((p, i) => { p.badge.textContent = i + 1; });
  }

  let cheered = false;
  function refresh() {
    const n = picks.length, ready = n === PICKS;
    if (countEl) {
      countEl.textContent = n;
      countEl.animate([{ transform: 'scale(1.4)' }, { transform: 'scale(1)' }], { duration: 400, easing: 'cubic-bezier(.3,1.8,.5,1)' });
    }
    meter.forEach((m, i) => m.classList.toggle('is-on', i < n));
    goBtn.disabled = !ready;
    goBtn.classList.toggle('is-ready', ready);
    goLabel.textContent = ready ? 'Tamam, ikizimi bul' : n === 0 ? `${PICKS} yapım seç` : `${PICKS - n} yapım daha seç`;
    grid.classList.toggle('is-full', ready);
    rainRate(1 + n * 0.34);
    Stars.speed = 1 + n * 0.9;
    if (ready && !cheered) {
      cheered = true;
      const b = box(goBtn);
      burst(b.cx, b.cy, 36, { min: 90, max: 380, life: 1, size: 2.8 });
      ring(b.cx, b.cy, 20, 150, { life: 0.8, width: 3, color: '#fbcfe8' });
    }
    if (!ready) cheered = false;
    if (n < PICKS) hintEl.classList.remove('is-on');
  }

  let hintTimer = 0;
  function nudge() {
    $('[data-slots]').animate([
      { transform: 'none' }, { transform: 'translateX(-9px)' }, { transform: 'translateX(8px)' },
      { transform: 'translateX(-5px)' }, { transform: 'translateX(3px)' }, { transform: 'none' },
    ], { duration: 420 });
    hintEl.textContent = `${PICKS} yapımı seçtin. Değiştirmek için seçtiklerinden birine tekrar dokun.`;
    hintEl.classList.add('is-on');
    clearTimeout(hintTimer);
    hintTimer = setTimeout(() => hintEl.classList.remove('is-on'), 2800);
  }

  searchEl?.addEventListener('input', () => {
    const q = trLower(searchEl.value.trim());
    let shown = 0;
    for (const t of tiles) {
      const ok = !q || t.key.includes(q);
      t.el.hidden = !ok;
      if (ok) shown++;
    }
    emptyEl.hidden = shown > 0;
  });

  async function begin() {
    if (!startBtn || startBtn.disabled) return;
    startBtn.disabled = true;
    say('Seçim ekranı açılıyor');
    buildGrid();
    if (binary && !REDUCE) await binary.start();
    else if (binary) drop(binary);
    await swap('pick', true);
    buildRain();
    requestAnimationFrame(() => rain.el.classList.add('is-on'));
    refresh();
  }
  startBtn?.addEventListener('click', begin);

  // ================================================================ 3. kara delik
  class BlackHole {
    constructor(x, y, R) {
      this.x = x; this.y = y; this.R = R; this.r = 0; this.g = 0;
      this.flash = 0; this.boost = 0; this.spin = 1; this.dying = 0; this.twist = 0; this.pull = 0;
      this.tilt = 0.24; this.rot = -0.2;
      const n = REDUCE ? 220 : view.w * view.h > 700000 ? 1300 : 760;
      this.ps = Array.from({ length: n }, () => this.particle());
    }
    particle() {
      const d = 1.35 + Math.random() ** 1.7 * 2.6; // yarıçapın katı; çoğu iç kenara yakın
      return { d, a: Math.random() * TAU, c: d < 1.8 ? 0 : d < 2.3 ? 1 : d < 2.95 ? 2 : 3, len: rand(0.05, 0.14) };
    }
    gulp() {
      this.flash = 1; this.boost = 1; this.R *= 1.05;
      ring(this.x, this.y, this.R * 1.05, this.R * 4.5, { life: 0.9, width: 5, color: '#fde68a' });
      ring(this.x, this.y, this.R, this.R * 2.6, { life: 0.6, width: 3, color: '#f0abfc' });
      for (let k = 0; k < 4; k++) { // ufuktan dışarı saçılan ışık
        const a = rand(0, TAU), rx = this.x + Math.cos(a) * this.r * 1.08, ry = this.y + Math.sin(a) * this.r * 1.08;
        burst(rx, ry, 9, { angle: a, spread: 0.9, colors: ['#fde68a', '#f472b6', '#ffffff', '#c084fc'], min: 80, max: 380 });
      }
      shake(7);
    }
    collapse() { return new Promise((res) => { this.onDone = res; this.dying = 1e-4; }); }
    update(dt) {
      this.g = Math.min(1, this.g + dt / 0.9);
      this.flash = Math.max(0, this.flash - dt * 2.2);
      this.boost = Math.max(0, this.boost - dt * 0.9);
      let scale = REDUCE ? this.g : ease.outBack(this.g);
      if (this.dying) {
        this.dying += dt;
        const swell = clamp(this.dying / 0.6), fall = clamp((this.dying - 0.6) / 0.32);
        this.spin = lerp(this.spin, 7, dt * 3);
        scale *= (1 + 0.22 * ease.out3(swell)) * (1 - ease.in3(fall));
        if (fall >= 1) {
          flash(1, 900);
          ring(this.x, this.y, 4, Math.hypot(view.w, view.h) * 0.7, { life: 1.2, width: 14, color: '#fbcfe8' });
          ring(this.x, this.y, 4, Math.hypot(view.w, view.h) * 0.45, { life: 0.9, width: 6, color: '#67e8f9' });
          burst(this.x, this.y, 140, { min: 200, max: 900, life: 1.4, size: 3.2 });
          shake(12);
          this.onDone();
          return false;
        }
      } else {
        this.spin = lerp(this.spin, 1 + this.boost * 2.4, Math.min(1, dt * 4));
      }
      this.r = this.R * scale * (1 + this.flash * 0.08);
      this.twist += dt * (0.5 + this.spin * 0.35);
      this.pull = Math.min(0.55, this.pull + dt * 0.25);
      const w = dt * this.spin * 2.1;
      for (const p of this.ps) p.a -= w / p.d ** 1.5;
    }
    disk(c, back) {
      const { x, y, r, tilt } = this, cs = Math.cos(this.rot), sn = Math.sin(this.rot);
      const tints = ['255,244,224', '253,186,116', '244,114,182', '167,139,250'];
      const base = this.dying ? 0.95 : 0.7 + this.flash * 0.3;
      c.lineCap = 'round';
      for (let ci = 0; ci < 4; ci++) {
        for (let bright = 0; bright < 2; bright++) {
          c.strokeStyle = `rgba(${tints[ci]},${(bright ? 1 : 0.45) * base * (back ? 0.8 : 1)})`;
          c.lineWidth = ci === 0 ? 1.8 : 1.3;
          c.beginPath();
          for (const p of this.ps) {
            if (p.c !== ci) continue;
            const s1 = Math.sin(p.a);
            if ((s1 < 0) !== back || (Math.cos(p.a) > 0.15) !== !!bright) continue;
            const R = p.d * r, a2 = p.a + p.len;
            const x1 = Math.cos(p.a) * R, y1 = s1 * R * tilt, x2 = Math.cos(a2) * R, y2 = Math.sin(a2) * R * tilt;
            c.moveTo(x + x1 * cs - y1 * sn, y + x1 * sn + y1 * cs);
            c.lineTo(x + x2 * cs - y2 * sn, y + x2 * sn + y2 * cs);
          }
          c.stroke();
        }
      }
    }
    halo(c) { // diskin arka yüzünün ışığı deliğin üstünden ve altından bükülerek görünür
      const { x, y, r } = this;
      c.lineWidth = 1.2;
      for (const top of [true, false]) {
        c.strokeStyle = `rgba(253,224,200,${top ? 0.5 : 0.2})`;
        c.beginPath();
        for (const p of this.ps) {
          const s1 = Math.sin(p.a);
          if ((s1 < 0) !== top) continue;
          const rho = r * (1.1 + (p.d - 1.35) * 0.13), a2 = p.a + p.len * 0.7;
          c.moveTo(x + Math.cos(p.a) * rho, y + s1 * rho);
          c.lineTo(x + Math.cos(a2) * rho, y + Math.sin(a2) * rho);
        }
        c.stroke();
      }
    }
    draw(c) {
      const { x, y, r } = this;
      if (r < 0.5) return;
      const glow = c.createRadialGradient(x, y, r * 0.8, x, y, r * 6.5);
      glow.addColorStop(0, `rgba(168,85,247,${0.38 + this.flash * 0.35})`);
      glow.addColorStop(0.35, 'rgba(236,72,153,.13)');
      glow.addColorStop(1, 'rgba(7,6,12,0)');
      c.fillStyle = glow; c.beginPath(); c.arc(x, y, r * 6.5, 0, TAU); c.fill();
      c.globalCompositeOperation = 'lighter';
      this.disk(c, true);
      this.halo(c);
      c.globalCompositeOperation = 'source-over';
      c.fillStyle = '#000'; c.beginPath(); c.arc(x, y, r, 0, TAU); c.fill();
      c.globalCompositeOperation = 'lighter';
      c.strokeStyle = `rgba(251,207,232,${0.2 + this.flash * 0.25})`; c.lineWidth = 9 + this.flash * 16;
      c.beginPath(); c.arc(x, y, r * 1.05, 0, TAU); c.stroke();
      c.strokeStyle = `rgba(255,236,214,${0.75 + this.flash * 0.25})`; c.lineWidth = 1.6 + this.flash * 3;
      c.beginPath(); c.arc(x, y, r * 1.03, 0, TAU); c.stroke();
      this.disk(c, false);
      c.globalCompositeOperation = 'source-over';
    }
  }

  // Seçilen afiş: önce yerinden hafifçe kalkar, sonra sarmal çizerek deliğe düşer, düşerken uzar (spagettileşme)
  function projectile(shot, hole, delay) {
    return new Promise((resolve) => {
      const el = document.createElement('div');
      el.className = 'twin-proj';
      el.style.setProperty('--h', shot.hue);
      el.style.width = `${shot.w}px`; el.style.height = `${shot.h}px`;
      if (shot.poster) el.appendChild(img(shot.poster));
      root.appendChild(el);
      const x0 = shot.cx, y0 = shot.cy;
      const dx = x0 - hole.x, dy = (y0 - hole.y) / 0.62;
      const r0 = Math.max(Math.hypot(dx, dy), hole.R * 2.5), a0 = Math.atan2(dy, dx);
      const T = REDUCE ? 0.5 : rand(1.45, 1.8), wait0 = delay / 1000;
      const settle = ((((a0 + Math.PI / 2) % TAU) + TAU + Math.PI) % TAU) - Math.PI; // dik duruştan radyal duruşa geçiş açısı
      let t = 0, spark = 0;
      const place = (x, y, rot, sx, sy, op, br) => {
        el.style.transform = `translate3d(${x.toFixed(1)}px, ${y.toFixed(1)}px, 0) translate(-50%, -50%) rotate(${rot.toFixed(3)}rad) scale(${sx.toFixed(3)}, ${sy.toFixed(3)})`;
        el.style.opacity = op.toFixed(3);
        el.style.filter = br > 1.01 ? `brightness(${br.toFixed(2)}) saturate(${(1 + (br - 1) * 0.6).toFixed(2)})` : '';
      };
      place(x0, y0, 0, 1, 1, 1, 1);
      add({
        update(dt, now) {
          t += dt;
          if (t < wait0) { // havada asılı, hafifçe büyür ve sallanır
            const k = ease.out3(clamp(t / 0.35));
            place(x0, y0 - 14 * k + Math.sin(now * 6 + delay) * 2.5 * k, Math.sin(now * 4 + delay) * 0.05 * k, 1 + 0.35 * k, 1 + 0.35 * k, 1, 1 + 0.2 * k);
            return;
          }
          const u = clamp((t - wait0) / T);
          const r = lerp(r0, hole.r * 0.5, u ** 1.7);
          const a = a0 - 2.5 * Math.log(r0 / Math.max(r, 1));
          const x = hole.x + Math.cos(a) * r, y = hole.y + Math.sin(a) * r * 0.62 - 14 * (1 - u);
          const near = clamp(1 - (r - hole.r) / (hole.r * 1.7));
          const s = 1.35 * (0.16 + 0.84 * (r / r0) ** 0.85);
          const rot = (a - a0) * 0.9 + settle * ease.io3(near);
          place(x, y, rot, s * (1 - 0.55 * near), s * (1 + 1.9 * near * near),
            clamp((r - hole.r * 0.62) / (hole.r * 0.5)), 1.2 + near * 1.6);
          if ((spark += dt) > 0.025 && !REDUCE) {
            spark = 0;
            Sparks.list.push({ x, y, hole, t: 0, life: 3, size: rand(1, 2.4), a: 0.95, vx: 0, vy: 0, drag: 1, g: 0, color: pickOne(COLORS) });
          }
          if (u >= 1 || r <= hole.r * 0.62) { el.remove(); hole.gulp(); resolve(); return false; }
        },
      }, 6);
    });
  }

  function findTwin(ids) {
    const body = new URLSearchParams();
    ids.forEach((id) => body.append('ids', id));
    return fetch(DATA.find, { method: 'POST', body, credentials: 'same-origin', headers: { 'X-CSRFToken': DATA.csrf } })
      .then(async (res) => {
        const j = await res.json().catch(() => ({}));
        return res.ok && j.place ? { ok: true, data: j } : { ok: false, error: j.error || 'Bir şeyler ters gitti, tekrar dene.' };
      })
      .catch(() => ({ ok: false, error: 'Bağlantı kurulamadı, tekrar dene.' }));
  }

  let busy = false;
  let hole = null;
  async function launch() {
    if (picks.length !== PICKS || busy) return;
    busy = true;
    const ids = picks.map((p) => p.t.id);
    const request = findTwin(ids);
    say('Seçtiğin yapımlar kara deliğe çekiliyor');
    const shots = slots.map((s, i) => {
      const b = box(s), t = picks[i].t;
      return { ...b, poster: t.poster, hue: t.hue };
    });
    root.dataset.stage = 'hole';
    const R = Math.max(42, Math.min(view.w, view.h) * (view.w < 700 ? 0.1 : 0.095));
    hole = add(new BlackHole(view.w / 2, view.h * 0.46, R), 3);
    Stars.hole = hole;
    Stars.speed = 1;
    if (rain.anims.length) {
      rainRate(5);
      rain.el.animate([{ transform: 'none', opacity: 1 }, { transform: 'scale(.03) rotate(-260deg)', opacity: 0 }],
        { duration: 1700, easing: 'cubic-bezier(.55,0,.85,.35)', fill: 'forwards' });
    }
    const falls = shots.map((s, i) => projectile(s, hole, 650 + i * 260));
    await wait(460);
    $('[data-scene="pick"]').hidden = true;
    await Promise.all(falls);
    await wait(280);
    await hole.collapse();
    Stars.hole = null;
    hole = null;
    rain.anims.forEach((a) => a.pause());
    rain.el.hidden = true; // görünmeyen afişler ekran kartında yer tutmasın
    return scan(request);
  }
  goBtn?.addEventListener('click', launch);

  // ================================================================ 4. dünya ve tarama
  let WP = null;
  function worldPoints() {
    if (WP) return WP;
    const n = WORLD.n, bin = atob(WORLD.land), G = Math.PI * (3 - Math.sqrt(5)), tr = new Set(WORLD.tr);
    const cl = [], sl = [], lon = [], isTR = [];
    for (let i = 0; i < n; i++) {
      if (!((bin.charCodeAt(i >> 3) >> (i & 7)) & 1)) continue;
      const y = 1 - ((i + 0.5) * 2) / n, r = Math.sqrt(1 - y * y), t = i * G;
      cl.push(r); sl.push(y); lon.push(Math.atan2(Math.sin(t) * r, Math.cos(t) * r)); isTR.push(tr.has(i) ? 1 : 0);
    }
    WP = { cl: Float32Array.from(cl), sl: Float32Array.from(sl), lon: Float32Array.from(lon), tr: Uint8Array.from(isTR) };
    return WP;
  }
  function inRing(x, y, ring) {
    let hit = false;
    for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
      const xi = ring[i][0], yi = ring[i][1], xj = ring[j][0], yj = ring[j][1];
      if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) hit = !hit;
    }
    return hit;
  }
  function inTurkey(lo, la) {
    return WORLD.turkey.some((r) => inRing(lo, la, r)) && !WORLD.lakes.some((r) => inRing(lo, la, r));
  }
  function turkeyPoints(dLat, dLon) { // satırları kaydırılmış (petek) nokta dizisi
    const out = [];
    let row = 0;
    for (let la = 42.15; la >= 35.75; la -= dLat, row++) {
      for (let lo = 25.6 + (row % 2) * (dLon / 2); lo <= 44.9; lo += dLon) if (inTurkey(lo, la)) out.push([lo, la]);
    }
    return out;
  }

  const BANDS = [[0.25, 0.28], [0.5, 0.48], [0.75, 0.72], [1, 0.95]]; // derinlik dilimleri: [üst sınır, saydamlık]

  class Globe {
    constructor(slot) {
      this.slot = slot; this.t = 0; this.alpha = 0; this.zoom = 0.55; this.leaving = 0;
      const w = worldPoints();
      Object.assign(this, { cl: w.cl, sl: w.sl, lon: w.lon, tr: w.tr, n: w.lon.length });
      this.px = new Float32Array(this.n); this.py = new Float32Array(this.n); this.pz = new Float32Array(this.n);
      const tp = turkeyPoints(0.34, 0.42);
      this.trg = tp.map(([lo, la]) => ({ cl: Math.cos(la * DEG), sl: Math.sin(la * DEG), lon: lo * DEG }));
      this.lam = rand(-60, 0) * DEG; this.phi = 20 * DEG; this.v = REDUCE ? -0.15 : -2.8;
      this.pings = []; this.arcs = []; this.nextPing = 0.2; this.nextArc = 0.8;
      this.sats = [{ a: 0.5, rx: 1.36, ry: 0.3, rot: -0.38, v: 0.95 }, { a: 3.4, rx: 1.24, ry: 0.4, rot: 0.48, v: -0.7 }];
      this.place = null; this.lock = null;
    }
    resize() {
      const b = box(this.slot);
      this.cx = b.cx; this.cy = b.cy;
      this.R0 = Math.max(70, Math.min(b.w * 0.42, b.h * 0.47));
    }
    proj(cl, sl, lon) {
      const d = lon - this.lam, cd = Math.cos(d), R = this.R0 * this.zoom;
      return [this.cx + R * cl * Math.sin(d), this.cy - R * (sl * this.cp - cl * cd * this.sp), sl * this.sp + cl * cd * this.cp];
    }
    target(place) { this.place = { cl: Math.cos(place.lat * DEG), sl: Math.sin(place.lat * DEG), lon: place.lon * DEG }; }
    leave() { this.leaving = 1e-4; }
    update(dt) {
      this.t += dt;
      const t = this.t;
      this.alpha = this.leaving ? Math.max(0, 1 - this.leaving / 0.55) : Math.min(1, t / 0.6);
      if (this.leaving) {
        this.leaving += dt;
        this.zoom *= 1 + dt * 1.6;
        if (this.leaving > 0.6) return false;
      }
      const LOCK = 6.8, T = 2.5;
      if (t < LOCK || !this.place) {
        if (!this.leaving) this.zoom = lerp(0.55, 1, REDUCE ? clamp(t / 0.6) : ease.outBack(clamp(t / 0.9)));
        this.v = lerp(this.v, REDUCE ? -0.15 : -0.42, Math.min(1, dt * 1.6));
        this.lam += this.v * dt;
      } else {
        if (!this.lock) {
          const goal = 35.2 * DEG;
          let d = (((goal - this.lam) % TAU) + TAU) % TAU; // ileri yönde (azalan boylam) en kısa yol
          d -= TAU;
          if (d > -0.5) d -= TAU;
          this.lock = { lam: this.lam, phi: this.phi, zoom: this.zoom, v: this.v, d, t: t };
        }
        const L = this.lock, u = clamp((t - L.t) / T), e = ease.io3(u);
        this.lam = L.lam + L.v * T * u * (1 - u) ** 2 + L.d * e;
        this.phi = lerp(L.phi, 39 * DEG, e);
        if (!this.leaving) this.zoom = lerp(L.zoom, 4.3, ease.io3(u) ** 1.2) + Math.max(0, t - L.t - T) * 0.05;
      }
      this.cp = Math.cos(this.phi); this.sp = Math.sin(this.phi);
      for (const s of this.sats) s.a += s.v * dt;
      // ışık noktaları: önce dünyanın her yerinde, kilitlenirken yalnız Türkiye'de
      if ((this.nextPing -= dt) <= 0) {
        const focus = t > LOCK + 0.6 && this.place;
        this.nextPing = focus ? 0.12 : 0.26;
        const src = focus ? pickOne(this.trg) : this.randomFront();
        if (src) this.pings.push({ ...src, t: 0, life: focus ? 1 : 1.3, size: focus ? 12 : 18, col: focus ? '244,114,182' : pickOne(['103,232,249', '244,114,182', '216,180,254']) });
      }
      if ((this.nextArc -= dt) <= 0 && t < LOCK) {
        this.nextArc = 0.55;
        const a = this.randomFront(), b = this.randomFront();
        if (a && b) this.arcs.push({ a, b, t: 0, life: 1.3 });
      }
      this.pings = this.pings.filter((p) => (p.t += dt) < p.life);
      this.arcs = this.arcs.filter((p) => (p.t += dt) < p.life);
    }
    randomFront() {
      for (let k = 0; k < 12; k++) {
        const i = (Math.random() * this.n) | 0;
        if (this.pz[i] > 0.35) return { cl: this.cl[i], sl: this.sl[i], lon: this.lon[i] };
      }
      return null;
    }
    sat(c, R, front) {
      const fade = clamp(1 - (this.zoom - 1.2) / 0.8);
      if (fade <= 0) return;
      for (const s of this.sats) {
        const cs = Math.cos(s.rot), sn = Math.sin(s.rot);
        c.strokeStyle = `rgba(196,181,253,${(front ? 0.22 : 0.1) * fade})`;
        c.lineWidth = 1;
        c.beginPath();
        c.ellipse(this.cx, this.cy, R * s.rx, R * s.ry, s.rot, front ? 0 : Math.PI, front ? Math.PI : TAU);
        c.stroke();
        const sa = Math.sin(s.a);
        if ((sa > 0) !== front) continue;
        const lx = Math.cos(s.a) * R * s.rx, ly = sa * R * s.ry;
        const x = this.cx + lx * cs - ly * sn, y = this.cy + lx * sn + ly * cs;
        const g = c.createRadialGradient(x, y, 0, x, y, 12);
        g.addColorStop(0, `rgba(255,255,255,${fade})`); g.addColorStop(0.3, `rgba(103,232,249,${0.8 * fade})`); g.addColorStop(1, 'rgba(103,232,249,0)');
        c.fillStyle = g; c.beginPath(); c.arc(x, y, 12, 0, TAU); c.fill();
      }
    }
    draw(c) {
      const A = this.alpha;
      if (A <= 0 || this.cp === undefined) return;
      const R = this.R0 * this.zoom, cx = this.cx, cy = this.cy;
      const zoomed = clamp((this.zoom - 1.6) / 1.6); // 0: tüm dünya, 1: Türkiye'ye yakın
      c.globalAlpha = A;
      // atmosfer ve küre gövdesi
      let g = c.createRadialGradient(cx, cy, R * 0.86, cx, cy, R * 1.3);
      g.addColorStop(0, 'rgba(139,92,246,0)'); g.addColorStop(0.32, 'rgba(139,92,246,.34)'); g.addColorStop(1, 'rgba(139,92,246,0)');
      c.fillStyle = g; c.beginPath(); c.arc(cx, cy, R * 1.3, 0, TAU); c.fill();
      this.sat(c, R, false);
      g = c.createRadialGradient(cx - R * 0.35, cy - R * 0.4, R * 0.05, cx, cy, R);
      g.addColorStop(0, 'rgba(91,33,182,.55)'); g.addColorStop(0.55, 'rgba(25,17,52,.92)'); g.addColorStop(1, 'rgba(9,7,20,.96)');
      c.fillStyle = g; c.beginPath(); c.arc(cx, cy, R, 0, TAU); c.fill();

      // noktaların ekrandaki yerleri
      const { n, cl, sl, lon, tr, px, py, pz } = this;
      const cp = this.cp, sp = this.sp, lam = this.lam;
      for (let i = 0; i < n; i++) {
        const d = lon[i] - lam, cd = Math.cos(d);
        px[i] = cx + R * cl[i] * Math.sin(d);
        py[i] = cy - R * (sl[i] * cp - cl[i] * cd * sp);
        pz[i] = sl[i] * sp + cl[i] * cd * cp;
      }
      const scanning = this.t < 7.2 && !REDUCE;
      const sy = cy + Math.sin(this.t * 1.7) * R * 0.94;
      const dot = clamp(this.R0 * 0.0105 * this.zoom ** 0.35, 1, 3.4);
      const W = view.w + 20, H = view.h + 20;
      const worldFade = 1 - 0.65 * zoomed, showTr = zoomed > 0;
      // Noktalar tek geçişte derinliğe göre ayrılır, her öbek bir kerede boyanır
      const paths = BANDS.map(() => new Path2D()), hotPath = new Path2D(), nearPath = new Path2D();
      // Çok küçük noktalarda ve yavaş cihazlarda kare, daireden ayırt edilmez ama çok daha ucuzdur
      const put = dot < 1.7 || quality < 1
        ? (path, x, y, size) => { const q = size * 0.88; path.rect(x - q, y - q, q * 2, q * 2); }
        : (path, x, y, size) => { path.moveTo(x + size, y); path.arc(x, y, size, 0, TAU); };
      const back = 0.07 * (1 - zoomed), bs = dot * 0.7;
      c.globalAlpha = A * back; c.fillStyle = '#a78bfa';
      for (let i = 0; i < n; i++) {
        const z = pz[i], x = px[i], y = py[i];
        if (x < -20 || y < -20 || x > W || y > H) continue;
        if (z <= 0) { if (back > 0.004 && quality === 1) c.fillRect(x - bs, y - bs, bs * 2, bs * 2); } // arka yüz (yarı saydam küre)
        else if (scanning && Math.abs(y - sy) < 11) put(hotPath, x, y, dot * 1.35);
        else if (showTr && tr[i]) put(nearPath, x, y, dot * 1.2);
        else { const k = Math.min(3, (z * 4) | 0); put(paths[k], x, y, dot * (0.7 + 0.3 * BANDS[k][0])); }
      }
      c.fillStyle = '#cec1ff';
      paths.forEach((path, k) => { c.globalAlpha = A * BANDS[k][1] * worldFade; c.fill(path); });
      c.globalAlpha = A;
      if (scanning) { c.fillStyle = '#a5f3fc'; c.fill(hotPath); }
      if (showTr) { // yakınlaşınca Türkiye sık noktalarla belirir
        c.globalAlpha = A * zoomed;
        c.fillStyle = '#f472b6'; c.fill(nearPath);
        const size = clamp(R * 0.0034, 0.9, 2.6), path = new Path2D();
        for (const p of this.trg) {
          const [x, y, z] = this.proj(p.cl, p.sl, p.lon);
          if (z > 0) put(path, x, y, size);
        }
        c.fillStyle = '#f9a8d4'; c.fill(path);
      }
      c.globalAlpha = A;

      c.globalCompositeOperation = 'lighter';
      // tarama çizgisi ve arkasındaki iz
      if (scanning) {
        const dy = sy - cy, hw = Math.sqrt(Math.max(0, R * R - dy * dy)), dir = Math.cos(this.t * 1.7) > 0 ? -1 : 1;
        c.save();
        c.beginPath(); c.arc(cx, cy, R, 0, TAU); c.clip();
        const bg = c.createLinearGradient(0, sy, 0, sy + dir * 70);
        bg.addColorStop(0, 'rgba(34,211,238,.32)'); bg.addColorStop(1, 'rgba(34,211,238,0)');
        c.fillStyle = bg; c.fillRect(cx - R, Math.min(sy, sy + dir * 70), R * 2, 70);
        c.restore();
        const lg = c.createLinearGradient(cx - hw, 0, cx + hw, 0);
        lg.addColorStop(0, 'rgba(103,232,249,0)'); lg.addColorStop(0.5, 'rgba(236,254,255,1)'); lg.addColorStop(1, 'rgba(103,232,249,0)');
        c.strokeStyle = lg;
        c.beginPath(); c.moveTo(cx - hw, sy); c.lineTo(cx + hw, sy);
        c.globalAlpha = A * 0.25; c.lineWidth = 9; c.stroke();
        c.globalAlpha = A; c.lineWidth = 2; c.stroke();
      }
      // noktalar arasında uçan bağlantılar
      for (const a of this.arcs) {
        const [x1, y1, z1] = this.proj(a.a.cl, a.a.sl, a.a.lon), [x2, y2, z2] = this.proj(a.b.cl, a.b.sl, a.b.lon);
        if (z1 <= 0.05 || z2 <= 0.05) continue;
        const k = a.t / a.life, prog = ease.out3(clamp(k / 0.55)), fade = 1 - clamp((k - 0.6) / 0.4);
        const mx = (x1 + x2) / 2, my = (y1 + y2) / 2, ox = mx - cx, oy = my - cy, ol = Math.hypot(ox, oy) || 1;
        const lift = Math.hypot(x2 - x1, y2 - y1) * 0.45;
        const qx = mx + (ox / ol) * lift, qy = my + (oy / ol) * lift;
        c.strokeStyle = `rgba(244,114,182,${0.85 * fade})`; c.lineWidth = 1.4;
        c.beginPath(); c.moveTo(x1, y1);
        for (let s = 1; s <= 20; s++) {
          const u = (s / 20) * prog, v = 1 - u;
          c.lineTo(v * v * x1 + 2 * v * u * qx + u * u * x2, v * v * y1 + 2 * v * u * qy + u * u * y2);
        }
        c.stroke();
      }
      // ışık halkaları
      for (const p of this.pings) {
        const [x, y, z] = this.proj(p.cl, p.sl, p.lon);
        if (z <= 0) continue;
        const k = p.t / p.life;
        c.strokeStyle = `rgba(${p.col},${(1 - k) * 0.95})`; c.lineWidth = 1.5;
        c.beginPath(); c.arc(x, y, 2 + ease.out3(k) * p.size, 0, TAU); c.stroke();
        c.fillStyle = `rgba(${p.col},${1 - k})`;
        c.beginPath(); c.arc(x, y, 2.2, 0, TAU); c.fill();
      }
      // hedefe kilitlenen nişangâh
      if (this.place && this.lock && this.t > this.lock.t + 1.6) {
        const [x, y, z] = this.proj(this.place.cl, this.place.sl, this.place.lon);
        if (z > 0) {
          const k = ease.out3(clamp((this.t - this.lock.t - 1.6) / 0.8));
          const size = lerp(90, 20, k), rot = (1 - k) * Math.PI / 2;
          const blink = k >= 1 ? 0.6 + 0.4 * Math.sin(this.t * 18) : 1;
          c.save(); c.translate(x, y); c.rotate(rot);
          c.strokeStyle = `rgba(244,114,182,${blink})`; c.lineWidth = 2.2; c.lineCap = 'round';
          for (let q = 0; q < 4; q++) {
            c.rotate(Math.PI / 2);
            c.beginPath(); c.moveTo(size, size - 9); c.lineTo(size, size); c.lineTo(size - 9, size); c.stroke();
          }
          c.fillStyle = '#fff'; c.beginPath(); c.arc(0, 0, 3.2, 0, TAU); c.fill();
          c.restore();
        }
      }
      c.globalCompositeOperation = 'source-over';
      this.sat(c, R, true);
      c.globalAlpha = 1;
    }
  }

  function setText(el, text) { // süren bir çözülme efektini de durdurur
    el.dataset.decode = (+el.dataset.decode || 0) + 1;
    el.textContent = text;
  }
  function decode(el, text, ms = 900) {
    const upper = 'ABCÇDEFGĞHIİJKLMNOÖPRSŞTUÜVYZ', lower = 'abcçdefgğhıijklmnoöprsştuüvyz';
    const start = performance.now();
    const id = String((+el.dataset.decode || 0) + 1);
    el.dataset.decode = id;
    return new Promise((res) => {
      const tick = (now) => {
        if (el.dataset.decode !== id) { res(); return; }
        const k = clamp((now - start) / ms), shown = Math.floor(k * text.length);
        let out = text.slice(0, shown);
        for (let i = shown; i < text.length; i++) {
          const ch = text[i];
          out += /\s/.test(ch) ? ch : ch === trLower(ch) ? pickOne(lower) : pickOne(upper);
        }
        el.textContent = out;
        if (k < 1) requestAnimationFrame(tick); else { el.textContent = text; res(); }
      };
      if (REDUCE) { el.textContent = text; res(); } else requestAnimationFrame(tick);
    });
  }

  const STATUS = [
    [0, `Seçtiğin ${PICKS} yapım çözümleniyor`],
    [1900, 'Zevk haritan çıkarılıyor'],
    [3800, 'Benzer izleyiciler taranıyor'],
    [5600, "Türkiye'nin 81 ili taranıyor"],
    [7300, 'Bir eşleşme var'],
    [8900, 'Konum doğrulanıyor'],
  ];

  async function scan(request) {
    await swap('scan', true);
    say('İkiziniz aranıyor');
    const statusEl = $('[data-status]'), progress = $('[data-progress]'), titleEl = $('[data-scan-title]');
    $('[data-error]').hidden = true;
    $('[data-scene="scan"]').classList.remove('is-failed');
    setText(titleEl, 'İkiziniz aranıyor');
    setText(statusEl, '');
    globe = add(new Globe($('[data-globe]')), 4);
    decode(titleEl, 'İkiziniz aranıyor', 800);
    progress.getAnimations().forEach((x) => x.cancel());
    const bar = progress.animate([{ transform: 'scaleX(0)' }, { transform: 'scaleX(1)' }], { duration: SEARCH_MS, easing: 'linear', fill: 'forwards' });
    const timers = STATUS.map(([ms, text]) => setTimeout(() => decode(statusEl, text, 500), ms));
    const t0 = performance.now();
    const result = await request;
    if (!result.ok) {
      timers.forEach(clearTimeout);
      bar.pause();
      setText(statusEl, '');
      $('[data-scene="scan"]').classList.add('is-failed');
      setText(titleEl, 'Bir sorun çıktı');
      $('[data-error-text]').textContent = result.error;
      $('[data-error]').hidden = false;
      say(result.error);
      return;
    }
    globe.target(result.data.place);
    for (const r of result.data.recs || []) if (r.poster) img(r.poster).decode().catch(() => {}); // sonuç ekranında takılmasın
    await wait(Math.max(0, SEARCH_MS - (performance.now() - t0)));
    timers.forEach(clearTimeout);
    return found(result.data);
  }
  $('[data-retry]')?.addEventListener('click', () => backToPick(true));

  // ================================================================ 5. ikiz bulundu
  function splitTitle(el, text) {
    el.textContent = '';
    el.setAttribute('aria-label', text);
    const stops = [[245, 208, 254], [244, 114, 182], [251, 146, 60]];
    const chars = [...text.replace(/ /g, '')].length;
    let i = 0;
    text.split(' ').forEach((word, wi) => {
      if (wi) el.appendChild(document.createTextNode(' '));
      const w = document.createElement('span');
      w.className = 'w'; w.setAttribute('aria-hidden', 'true');
      for (const ch of word) {
        const s = document.createElement('span');
        s.className = 'ch'; s.textContent = ch; s.style.setProperty('--i', i);
        const k = i / Math.max(1, chars - 1), seg = k < 0.5 ? 0 : 1, f = k < 0.5 ? k * 2 : (k - 0.5) * 2;
        const col = stops[seg].map((v, j) => Math.round(lerp(v, stops[seg + 1][j], f)));
        s.style.color = `rgb(${col.join(',')})`;
        w.appendChild(s);
        i++;
      }
      el.appendChild(w);
    });
  }

  let mapRun = 0;
  function buildMap(place) {
    const el = $('[data-map]');
    if (!el || !WORLD) return;
    const K = Math.cos(39 * DEG), S = 36, X0 = 25.55, Y0 = 42.25;
    const P = (lo, la) => [(lo - X0) * K * S + 10, (Y0 - la) * S + 40]; // kenarlarda iğne ve parıltı payı
    const W = Math.round((44.95 - X0) * K * S + 20), H = Math.round((Y0 - 35.7) * S + 50);
    const [tx, ty] = P(place.lon, place.lat);
    el.style.aspectRatio = `${W} / ${H}`;
    el.innerHTML = `<canvas></canvas>
      <div class="tm-mark" style="left:${((tx / W) * 100).toFixed(2)}%;top:${((ty / H) * 100).toFixed(2)}%">
        <i class="tm-halo"></i><i class="tm-ripple"></i><i class="tm-ripple"></i>
        <svg class="tm-pin" viewBox="-14 -38 28 39"><defs><linearGradient id="tm-pin" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#f472b6"/><stop offset="1" stop-color="#a855f7"/></linearGradient></defs><path d="M0 0C-7-10-13-16-13-24a13 13 0 0 1 26 0c0 8-6 14-13 24z" fill="url(#tm-pin)" stroke="#fff" stroke-width="1.5"/><circle cy="-24" r="5" fill="#fff"/></svg>
      </div>`;
    const scale = (Math.max(el.clientWidth, 280) / W) * Math.min(window.devicePixelRatio || 1, 2);
    const canvas = (cv) => {
      cv.width = Math.round(W * scale); cv.height = Math.round(H * scale);
      const c = cv.getContext('2d');
      c.scale(scale, scale);
      return c;
    };
    // Kıyı çizgisi, göller ve iller bir kez çizilir
    const base = document.createElement('canvas'), b = canvas(base);
    const trace = (rings) => {
      b.beginPath();
      for (const r of rings) { r.forEach(([lo, la], k) => (k ? b.lineTo(...P(lo, la)) : b.moveTo(...P(lo, la)))); b.closePath(); }
    };
    b.lineJoin = 'round';
    trace(WORLD.turkey);
    b.fillStyle = 'rgba(139,92,246,.08)'; b.fill();
    b.shadowColor = 'rgba(168,85,247,.8)'; b.shadowBlur = 10 * scale;
    b.strokeStyle = 'rgba(196,181,253,.5)'; b.lineWidth = 1.2; b.stroke();
    b.shadowBlur = 0;
    trace(WORLD.lakes);
    b.fillStyle = '#0b0916'; b.fill(); b.strokeStyle = 'rgba(103,232,249,.35)'; b.lineWidth = 0.8; b.stroke();
    b.fillStyle = 'rgba(255,255,255,.5)';
    for (const [, la, lo] of WORLD.cities) { const [x, y] = P(lo, la); b.beginPath(); b.arc(x, y, 1.3, 0, TAU); b.fill(); }

    const dots = turkeyPoints(0.2, 0.25).map(([lo, la]) => {
      const [x, y] = P(lo, la), d = Math.hypot(x - tx, y - ty), near = d < 30;
      return { x, y, near, at: d * 2.2 + 300, r: near ? 2.2 : 1.5, o: near ? 1 : 0.22 + 0.45 * Math.max(0, 1 - d / 420) };
    });
    const end = Math.max(...dots.map((d) => d.at)) + 700;
    const c = canvas(el.firstElementChild), run = ++mapRun;
    const dotAt = (c, d, r, a) => {
      c.globalAlpha = a; c.fillStyle = d.near ? '#f472b6' : '#a78bfa';
      c.beginPath(); c.arc(d.x, d.y, r, 0, TAU); c.fill();
    };
    let t0 = 0, waiting = dots;
    const draw = (now) => { // noktalar ilden dışarı doğru dalga dalga belirir, bitince tuval bir daha çizilmez
      if (run !== mapRun) return;
      t0 = t0 || now;
      const t = REDUCE ? end : now - t0;
      c.clearRect(0, 0, W, H);
      c.drawImage(base, 0, 0, W, H);
      waiting = waiting.filter((d) => {
        const k = clamp((t - d.at) / 700);
        if (k >= 1) { dotAt(c, d, d.r, d.o); dotAt(b, d, d.r, d.o); return false; } // oturan nokta zemine işlenir
        if (k > 0) { const up = clamp(k / 0.55), down = clamp((k - 0.55) / 0.45); dotAt(c, d, d.r * (2 * up - down), lerp(up, d.o, down)); }
        return true;
      });
      c.globalAlpha = 1;
      if (t < end) requestAnimationFrame(draw);
    };
    requestAnimationFrame(draw);
  }

  const recsEl = $('[data-recs]'), saveAllBtn = $('[data-save-all]'), saveAllLabel = $('[data-save-all-label]');
  const BOOKMARK = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M6 3h12v18l-6-4-6 4z"/></svg>';
  let recs = [];

  function renderRecs(list) {
    recs = list.map((r) => ({ ...r, saved: false }));
    recsEl.textContent = '';
    saveAllBtn.hidden = !recs.length;
    if (!recs.length) {
      const p = document.createElement('p');
      p.className = 'twin-recs-empty';
      p.textContent = 'Şu an önerebileceğimiz yeni bir yapım bulamadık. Birkaç yapım daha izleyince yeniden dene.';
      recsEl.appendChild(p);
      return;
    }
    recs.forEach((r, i) => {
      const card = document.createElement('article');
      card.className = 'twin-rec'; card.style.setProperty('--i', i);
      const art = document.createElement('a');
      art.className = 'twin-rec-art'; art.href = r.url; art.style.setProperty('--h', r.hue);
      art.setAttribute('aria-label', r.name);
      if (r.poster) art.appendChild(img(r.poster));
      else { const ph = document.createElement('span'); ph.className = 'twin-rec-ph'; ph.textContent = r.name; art.appendChild(ph); }
      const glare = document.createElement('span'); glare.className = 'twin-rec-glare'; art.appendChild(glare);
      const rank = document.createElement('span'); rank.className = 'twin-rec-rank'; rank.textContent = `#${i + 1}`; art.appendChild(rank);
      if (r.because) { // önerinin dayandığı seçim: küçük afişi ve adı
        const why = document.createElement('span');
        why.className = 'twin-rec-why'; why.title = `${r.because.name} gibi`;
        if (r.because.poster) why.appendChild(img(r.because.poster));
        const label = document.createElement('span'); label.textContent = `${r.because.name} gibi`;
        why.appendChild(label);
        art.appendChild(why);
        art.setAttribute('aria-label', `${r.name}, ${r.because.name} gibi`);
      }
      const name = document.createElement('a'); name.className = 'twin-rec-name'; name.href = r.url; name.textContent = r.name;
      const meta = document.createElement('p'); meta.className = 'twin-rec-meta';
      meta.textContent = [r.year, r.kind, r.genres.join(', ')].filter(Boolean).join(' · ');
      const btn = document.createElement('button');
      btn.type = 'button'; btn.className = 'twin-save'; btn.setAttribute('aria-pressed', 'false');
      btn.innerHTML = `${BOOKMARK}<span>Kaydet</span>`;
      btn.setAttribute('aria-label', `${r.name}: izleyeceklerime kaydet`);
      btn.addEventListener('click', () => save([r], !r.saved));
      r.btn = btn;
      card.append(art, name, meta, btn);
      tilt(art);
      recsEl.appendChild(card);
    });
    updateSaveAll();
  }

  function tilt(el) {
    if (REDUCE || !matchMedia('(hover: hover)').matches) return;
    el.addEventListener('pointermove', (e) => {
      const r = el.getBoundingClientRect(), x = (e.clientX - r.left) / r.width, y = (e.clientY - r.top) / r.height;
      el.classList.add('is-tilting');
      el.style.setProperty('--ry', `${((x - 0.5) * 16).toFixed(1)}deg`);
      el.style.setProperty('--rx', `${((0.5 - y) * 14).toFixed(1)}deg`);
      el.style.setProperty('--gx', `${(x * 100).toFixed(0)}%`);
      el.style.setProperty('--gy', `${(y * 100).toFixed(0)}%`);
    });
    el.addEventListener('pointerleave', () => {
      el.classList.remove('is-tilting');
      el.style.setProperty('--rx', '0deg'); el.style.setProperty('--ry', '0deg');
    });
  }

  function markSaved(r, on) {
    r.saved = on;
    r.btn.classList.toggle('is-saved', on);
    r.btn.setAttribute('aria-pressed', String(on));
    r.btn.querySelector('span').textContent = on ? 'Kaydedildi' : 'Kaydet';
    r.btn.setAttribute('aria-label', `${r.name}: ${on ? 'izleyeceklerinden çıkar' : 'izleyeceklerime kaydet'}`);
    if (on && !REDUCE) {
      r.btn.animate([{ transform: 'scale(.8)' }, { transform: 'scale(1.12)' }, { transform: 'scale(1)' }], { duration: 420, easing: 'cubic-bezier(.3,1.6,.5,1)' });
      const b = box(r.btn);
      burst(b.cx, b.cy, 16, { min: 50, max: 220, life: 0.7, size: 2.2, colors: ['#f0abfc', '#f472b6', '#ffffff', '#c084fc'] });
    }
  }
  function updateSaveAll() {
    const all = recs.length && recs.every((r) => r.saved);
    saveAllBtn.disabled = !!all;
    saveAllLabel.textContent = all ? 'Hepsi izleyeceklerinde' : recs.length === 3 ? 'Üçünü de izleyeceklerime kaydet' : 'Hepsini izleyeceklerime kaydet';
  }

  async function save(list, on) {
    if (!list.length) return;
    const body = new URLSearchParams();
    list.forEach((r) => body.append('ids', r.id));
    if (!on) body.append('remove', '1');
    list.forEach((r) => r.btn.classList.add('is-busy'));
    try {
      const res = await fetch(DATA.save, { method: 'POST', body, credentials: 'same-origin', headers: { 'X-CSRFToken': DATA.csrf } });
      const j = await res.json();
      if (!res.ok) throw new Error();
      if (on) {
        const ok = new Set(j.saved);
        list.forEach((r) => { if (ok.has(r.id)) markSaved(r, true); });
        toast(ok.size > 1 ? `${ok.size} yapım izleyeceklerine eklendi` : ok.size ? 'İzleyeceklerine eklendi' : 'Bunları zaten izlemişsin');
      } else {
        list.forEach((r) => markSaved(r, false));
        toast('İzleyeceklerinden çıkarıldı');
      }
    } catch {
      toast('Kaydedilemedi, tekrar dene');
    } finally {
      list.forEach((r) => r.btn.classList.remove('is-busy'));
      updateSaveAll();
    }
  }
  saveAllBtn?.addEventListener('click', async () => {
    const todo = recs.filter((r) => !r.saved);
    await save(todo, true);
    if (recs.length && recs.every((r) => r.saved)) {
      const b = box(saveAllBtn);
      confetti(b.cx, b.cy, 70, { min: 260, max: 640, spread: 0.8 });
    }
  });

  async function found(data) {
    const { place } = data;
    say(`İkiziniz bulundu: ${place.label}`);
    if (navigator.vibrate && !REDUCE) navigator.vibrate([30, 50, 30]);
    flash(0.85, 800);
    if (globe) globe.leave();
    const bigBurst = box($('[data-globe]'));
    burst(bigBurst.cx, bigBurst.cy, 120, { min: 180, max: 900, life: 1.3, size: 3 });
    await swap('found', true);
    if (globe) { drop(globe); globe = null; }
    stale = true;
    window.scrollTo({ top: Math.max(0, window.scrollY + root.getBoundingClientRect().top - 64), behavior: REDUCE ? 'auto' : 'smooth' });
    splitTitle($('[data-found-title]'), 'İkiziniz bulundu!');
    buildMap(place);
    const ilce = $('[data-ilce]'), il = $('[data-il]');
    setText(ilce, ''); setText(il, '');
    renderRecs(data.recs || []);
    await wait(REDUCE ? 0 : 950);
    decode(ilce, place.ilce === 'Merkez' ? `${place.il} Merkez` : place.ilce, 900);
    decode(il, place.ilce === 'Merkez' ? 'Türkiye' : place.il, 700);
    const title = box($('[data-found-title]'));
    confetti(title.x + title.w * 0.3, title.cy, 90, { min: 380, max: 950, spread: 1.0 });
    await wait(REDUCE ? 0 : 450);
    const pin = $('.tm-pin');
    if (pin) {
      const b = box(pin);
      confetti(b.cx, b.y + b.h, 120, { min: 300, max: 900, spread: 1.15 });
      ring(b.cx, b.y + b.h, 6, 120, { life: 0.9, width: 4, color: '#f472b6' });
      burst(b.cx, b.y + b.h, 40, { min: 80, max: 360, life: 1, size: 2.8 });
    }
  }

  // ================================================================ yeniden dene
  async function backToPick(keep = false) {
    if (globe) { drop(globe); globe = null; }
    if (hole) { drop(hole); hole = null; Stars.hole = null; }
    $$('.twin-proj').forEach((el) => el.remove());
    if (!keep) {
      picks.splice(0).forEach((tile) => { tile.el.classList.remove('is-picked'); tile.el.setAttribute('aria-pressed', 'false'); });
    }
    renderSlots();
    rain.el.hidden = false;
    rain.el.getAnimations().forEach((a) => a.cancel());
    rain.anims.forEach((a) => a.play());
    $('[data-scene="pick"]').getAnimations().forEach((a) => a.cancel());
    busy = false;
    cheered = keep && picks.length === PICKS;
    await swap('pick', true);
    window.scrollTo({ top: Math.max(0, window.scrollY + root.getBoundingClientRect().top - 64), behavior: REDUCE ? 'auto' : 'smooth' });
    refresh();
  }
  $('[data-again]')?.addEventListener('click', () => backToPick(false));

  // ================================================================ başlat
  new ResizeObserver(resize).observe(root);
  resize();
  kick();
})();
