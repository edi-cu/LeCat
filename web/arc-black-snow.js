/* LeCat interactive winter theme — original 1.3.1 snow system
   - floating flakes: the Arc Obsidian look (crisp specks + 6-arm crystals + soft bokeh)
   - gradual snow accumulation at the bottom: every flake that lands adds to the pile
   - moving the pointer pushes flakes / carves the ground snow
   - drag on empty areas to make a snowball, release to throw it
   - drop/throw snowballs onto each other to build a snowman (current snowman shapes)
   Runs on canvas layers with a single requestAnimationFrame loop. */
(function () {
  'use strict';

  const STORAGE_KEY = 'lecat_snow_theme_v2';
  const COL_W = 14;
  const MAX_PILE = 46;
  const MAX_PARTICLES = 220;
  const MAX_GROUPS = 7;
  const REDUCED = !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);

  const docEl = document.documentElement;
  let enabled = false;
  let canvas = null;      // play layer: pile, snowballs, snowmen, particles, hand
  let ctx = null;
  let dpr = 1;
  let W = 0;
  let H = 0;
  let raf = 0;
  let lastTs = 0;
  let time = 0;

  let cols = 0;
  let pile = [];
  let smoothPile = [];
  let balls = [];      // flying snowballs (resting ones live in groups)
  let groups = [];     // each group is [base, middle, head]; first ball rests on the ground
  let particles = [];
  let hand = null;     // snowball currently being made by dragging
  let firstSnowmanToastShown = false;

  const pointer = {
    x: -999, y: -999, px: -999, py: -999,
    vx: 0, vy: 0, t: 0, inside: false,
  };

  function readEnabled() {
    // Server settings are applied by app.js after load; only an explicit local
    // '1' may start the snow theme before that.
    try { return localStorage.getItem(STORAGE_KEY) === '1'; } catch (e) { return false; }
  }

  function clamp(v, lo, hi) { return v < lo ? lo : (v > hi ? hi : v); }
  function rand(a, b) { return a + Math.random() * (b - a); }
  function mulberry32(a) {
    return function () {
      a |= 0; a = (a + 0x6D2B79F5) | 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  /* ---------- floating flakes: Arc Obsidian look, original landing → pile accumulation ---------- */
  const flakeLayers = [];

  function makeSprite(rgb) {
    const s = document.createElement('canvas');
    s.width = 64; s.height = 64;
    const c = s.getContext('2d');
    const g = c.createRadialGradient(32, 32, 0, 32, 32, 32);
    g.addColorStop(0, 'rgba(' + rgb + ',.98)');
    g.addColorStop(0.34, 'rgba(' + rgb + ',.72)');
    g.addColorStop(0.68, 'rgba(' + rgb + ',.2)');
    g.addColorStop(1, 'rgba(' + rgb + ',0)');
    c.fillStyle = g;
    c.fillRect(0, 0, 64, 64);
    return s;
  }

  function createFlakeLayer(canvas, opt, seed) {
    const fctx = canvas.getContext('2d');
    const rnd = mulberry32(seed);
    const ldpr = Math.min(2, window.devicePixelRatio || 1);
    let lw = 1, lh = 1;
    const flakes = [];
    function makeFlake(initial) {
      return {
        x: rnd() * (lw + 20) - 10,
        y: initial ? rnd() * lh : -14 - rnd() * 30,
        r: opt.rMin + rnd() * (opt.rMax - opt.rMin),
        sp: opt.spMin + rnd() * (opt.spMax - opt.spMin),
        sw: opt.swMin + rnd() * (opt.swMax - opt.swMin),
        ph: rnd() * Math.PI * 2,
        a: opt.aMin + rnd() * (opt.aMax - opt.aMin),
        tw: rnd() * Math.PI * 2,
        crystal: opt.crystalEvery > 0 && (flakes.length % opt.crystalEvery === 0),
        rot: rnd() * Math.PI,
        spin: (rnd() < 0.5 ? -1 : 1) * (0.18 + rnd() * 0.34),
        drift: (rnd() - 0.5) * 12,
      };
    }
    function resize() {
      lw = Math.max(1, window.innerWidth);
      lh = Math.max(1, window.innerHeight);
      canvas.width = Math.round(lw * ldpr);
      canvas.height = Math.round(lh * ldpr);
      canvas.style.width = lw + 'px';
      canvas.style.height = lh + 'px';
      fctx.setTransform(ldpr, 0, 0, ldpr, 0, 0);
    }
    function reset() {
      flakes.length = 0;
      for (let i = 0; i < opt.count; i += 1) flakes.push(makeFlake(true));
    }
    function step(dt, tSec, wind) {
      for (let i = 0; i < flakes.length; i += 1) {
        const f = flakes[i];
        f.x += (f.drift + wind * 0.35) * dt;
        f.y += f.sp * dt;
        if (f.y > lh - 3) {
          const vx = f.x + Math.sin(tSec * 0.45 + f.ph) * f.sw * 6 + Math.sin(tSec * 0.16 + f.ph * 2.1) * f.sw * 2.2;
          addFlakeToPile(vx, f.r);
          flakes[i] = makeFlake(false);
        } else if (f.x < -12) {
          f.x = lw + 12;
        } else if (f.x > lw + 12) {
          f.x = -12;
        }
      }
    }
    function draw(tSec) {
      fctx.clearRect(0, 0, lw, lh);
      const dark = docEl.dataset.theme === 'dark';
      const flakeColor = dark ? '#ffffff' : 'rgba(116,148,190,0.82)';
      for (const f of flakes) {
        const x = f.x + Math.sin(tSec * 0.45 + f.ph) * f.sw * 6 + Math.sin(tSec * 0.16 + f.ph * 2.1) * f.sw * 2.2;
        const y = f.y;
        const tw = 0.8 + 0.2 * Math.sin(tSec * 1.2 + f.tw);
        fctx.globalAlpha = Math.max(0, Math.min(1, f.a * tw));
        if (f.crystal) {
          const rr = f.r * 2.1;
          fctx.save();
          fctx.translate(x, y);
          fctx.rotate(f.rot + tSec * f.spin);
          fctx.strokeStyle = flakeColor;
          fctx.lineWidth = Math.max(0.55, f.r * 0.46);
          fctx.lineCap = 'round';
          fctx.beginPath();
          for (let a = 0; a < 3; a += 1) {
            const ang = (a * Math.PI) / 3;
            const cx = Math.cos(ang) * rr, sy = Math.sin(ang) * rr;
            fctx.moveTo(-cx, -sy); fctx.lineTo(cx, sy);
          }
          fctx.stroke();
          fctx.restore();
          fctx.globalAlpha *= 0.85;
          fctx.fillStyle = flakeColor;
          fctx.beginPath(); fctx.arc(x, y, Math.max(0.5, f.r * 0.5), 0, Math.PI * 2); fctx.fill();
        } else if (opt.bokeh) {
          const d = f.r * 3.3;
          fctx.drawImage(dark ? opt.sprite : opt.spriteLight, x - d, y - d, d * 2, d * 2);
        } else {
          fctx.fillStyle = flakeColor;
          fctx.beginPath(); fctx.arc(x, y, f.r, 0, Math.PI * 2); fctx.fill();
        }
      }
      fctx.globalAlpha = 1;
    }
    function clear() {
      fctx.save();
      fctx.setTransform(1, 0, 0, 1, 0, 0);
      fctx.clearRect(0, 0, canvas.width, canvas.height);
      fctx.restore();
    }
    resize();
    reset();
    window.addEventListener('resize', resize);
    return { step, draw, resize, reset, clear, canvas, flakes };
  }

  function buildFlakeLayers() {
    if (flakeLayers.length) return;
    const mk = (id) => {
      let c = document.getElementById(id);
      if (!c) {
        c = document.createElement('canvas');
        c.id = id;
        c.setAttribute('aria-hidden', 'true');
        document.body.appendChild(c);
      }
      return c;
    };
    const far = mk('arc-snow-canvas');
    const near = mk('arc-snow-near');
    const sprite = makeSprite('255,255,255');
    const spriteLight = makeSprite('116,148,190');
    /* far layer: sparse crisp specks + a handful of tiny 6-arm crystals */
    flakeLayers.push(createFlakeLayer(far, {
      count: 46, rMin: 0.55, rMax: 1.55, spMin: 8, spMax: 30,
      swMin: 2, swMax: 9, aMin: 0.2, aMax: 0.58, bokeh: false, crystalEvery: 6,
    }, 12262026));
    /* near layer: a few soft bokeh flakes for depth */
    flakeLayers.push(createFlakeLayer(near, {
      count: 6, rMin: 1.35, rMax: 2.25, spMin: 22, spMax: 42,
      swMin: 3, swMax: 9, aMin: 0.18, aMax: 0.34, bokeh: true, sprite, spriteLight, crystalEvery: 0,
    }, 13131));
  }

  // ---------------- setup / teardown ----------------
  function ensureCanvas() {
    if (canvas) return true;
    if (!document.body) return false;
    let c = document.getElementById('arc-snow-play');
    if (!c) {
      c = document.createElement('canvas');
      c.id = 'arc-snow-play';
      c.setAttribute('aria-hidden', 'true');
      document.body.appendChild(c);
    }
    canvas = c;
    ctx = canvas.getContext('2d');
    buildFlakeLayers();
    return true;
  }

  function resize() {
    if (!canvas) return;
    // A full-screen canvas at DPR 1 keeps memory usage low; snow is soft anyway.
    dpr = 1;
    W = window.innerWidth || 900;
    H = window.innerHeight || 650;
    canvas.width = Math.max(1, Math.round(W * dpr));
    canvas.height = Math.max(1, Math.round(H * dpr));
    const newCols = Math.ceil(W / COL_W) + 1;
    const old = pile;
    const oldCols = cols;
    const next = new Array(newCols).fill(0);
    if (oldCols > 0) {
      for (let i = 0; i < newCols; i += 1) {
        const src = Math.min(oldCols - 1, Math.round(i * (oldCols - 1) / Math.max(1, newCols - 1)));
        next[i] = old[src] || 0;
      }
    }
    cols = newCols;
    pile = next;
    smoothPile = new Array(newCols).fill(0);
    for (let i = 0; i < groups.length; i += 1) {
      for (let j = 0; j < groups[i].length; j += 1) {
        const b = groups[i][j];
        b.x = clamp(b.x, b.r + 4, W - b.r - 4);
      }
    }
  }

  function resetSimulation() {
    balls = [];
    groups = [];
    particles = [];
    hand = null;
    firstSnowmanToastShown = false;
    for (let i = 0; i < cols; i += 1) pile[i] = 0;
    for (let i = 0; i < cols; i += 1) smoothPile[i] = 0;
    for (let i = 0; i < flakeLayers.length; i += 1) flakeLayers[i].reset();
  }

  function start() {
    if (raf || !ensureCanvas()) return;
    resize();
    lastTs = 0;
    raf = requestAnimationFrame(loop);
  }

  function stop() {
    if (raf) { cancelAnimationFrame(raf); raf = 0; }
    hand = null;
    if (canvas && ctx) {
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.clearRect(0, 0, canvas.width, canvas.height);
    }
    for (let i = 0; i < flakeLayers.length; i += 1) flakeLayers[i].clear();
    balls = [];
    groups = [];
    particles = [];
    pointer.inside = false;
  }

  // ---------------- interaction helpers ----------------
  function isInteractiveTarget(target) {
    if (!(target instanceof Element)) return false;
    return !!target.closest('input, textarea, select, button, a, label, summary, [role="button"], [contenteditable="true"], [contenteditable=""], .modal-backdrop, .modal, .voice-stage, .toast-container');
  }

  function isSnowSafeTarget(target) {
    if (!(target instanceof Element)) return false;
    if (isInteractiveTarget(target)) return false;
    if (target.closest('.panel, .msg-bubble, .card-row, pre, code, .quiz-option, .flashcard, .recommendation-search, .folder-row')) {
      return false;
    }
    return true;
  }

  function scrollbarContext(target, x, y) {
    let el = target instanceof Element ? target : null;
    while (el && el !== document.documentElement) {
      const cs = getComputedStyle(el);
      const canY = cs.overflowY === 'auto' || cs.overflowY === 'scroll';
      const canX = cs.overflowX === 'auto' || cs.overflowX === 'scroll';
      if (canY || canX) {
        const r = el.getBoundingClientRect();
        if (canY) {
          const sb = el.offsetWidth - el.clientWidth;
          if (sb > 0 && y >= r.top && y <= r.bottom) {
            const barLeft = x >= r.left && x <= r.left + sb;
            const barRight = x <= r.right && x >= r.right - sb;
            if (cs.direction === 'rtl' ? barLeft : barRight) {
              if (el.scrollHeight > el.clientHeight) return { el, axis: 'y', rect: r, bar: sb, side: barLeft ? 'left' : 'right' };
            }
          }
        }
        if (canX) {
          const sbH = el.offsetHeight - el.clientHeight;
          if (sbH > 0 && x >= r.left && x <= r.right && y >= r.bottom - sbH && y <= r.bottom) {
            if (el.scrollWidth > el.clientWidth) return { el, axis: 'x', rect: r, bar: sbH };
          }
        }
      }
      el = el.parentElement;
    }
    return null;
  }

  function isScrollbarHit(target, x, y) {
    return !!scrollbarContext(target, x, y);
  }

  /* the browser swallows pointer events while a native scrollbar is dragged, which froze
     the custom cursor; so the bars are dragged here instead and the page keeps the pointer. */
  let barDrag = null;

  function onBarPointerMove(e) {
    if (!barDrag) return;
    const drag = barDrag;
    const el = drag.el;
    if (drag.axis === 'y') {
      const max = el.scrollHeight - el.clientHeight;
      const thumb = Math.max(24, (el.clientHeight * el.clientHeight) / el.scrollHeight);
      const track = Math.max(1, el.clientHeight - thumb);
      const next = drag.startTop + ((e.clientY - drag.startY) * max) / track;
      drag.moved = drag.moved || Math.abs(e.clientY - drag.startY) > 2;
      el.scrollTop = clamp(next, 0, max);
    } else {
      const max = el.scrollWidth - el.clientWidth;
      const thumb = Math.max(24, (el.clientWidth * el.clientWidth) / el.scrollWidth);
      const track = Math.max(1, el.clientWidth - thumb);
      const next = drag.startLeft + ((e.clientX - drag.startX) * max) / track;
      drag.moved = drag.moved || Math.abs(e.clientX - drag.startX) > 2;
      el.scrollLeft = clamp(next, 0, max);
    }
  }

  function onBarPointerUp(e) {
    const drag = barDrag;
    barDrag = null;
    if (barOverlay && drag && drag.pointerId !== undefined) {
      try { barOverlay.releasePointerCapture(drag.pointerId); } catch (err) { /* ignore */ }
    }
    if (!drag || drag.moved) { trackBarHover(e); return; }
    // a plain click on the track pages the view, like the native bar does
    const el = drag.el;
    if (drag.axis === 'y') {
      const max = el.scrollHeight - el.clientHeight;
      const thumb = Math.max(24, (el.clientHeight * el.clientHeight) / el.scrollHeight);
      const track = Math.max(1, el.clientHeight - thumb);
      const thumbTop = (el.scrollTop / Math.max(1, max)) * track;
      const pos = e.clientY - drag.rect.top;
      el.scrollTop = clamp(el.scrollTop + (pos < thumbTop ? -1 : 1) * el.clientHeight * 0.9, 0, max);
    } else {
      const max = el.scrollWidth - el.clientWidth;
      const thumb = Math.max(24, (el.clientWidth * el.clientWidth) / el.scrollWidth);
      const track = Math.max(1, el.clientWidth - thumb);
      const thumbLeft = (el.scrollLeft / Math.max(1, max)) * track;
      const pos = e.clientX - drag.rect.left;
      el.scrollLeft = clamp(el.scrollLeft + (pos < thumbLeft ? -1 : 1) * el.clientWidth * 0.9, 0, max);
    }
  }

  let barOverlay = null;
  let barTarget = null;

  function ensureBarOverlay() {
    if (barOverlay) return barOverlay;
    const el = document.createElement('div');
    el.setAttribute('aria-hidden', 'true');
    el.style.cssText = 'position:fixed;z-index:2147482000;display:none;background:transparent;';
    el.addEventListener('pointerdown', onBarDown);
    el.addEventListener('pointermove', onBarPointerMove);
    el.addEventListener('pointerup', onBarPointerUp);
    el.addEventListener('pointercancel', onBarPointerUp);
    el.addEventListener('wheel', onBarWheel, { passive: false });
    document.body.appendChild(el);
    barOverlay = el;
    return el;
  }

  function placeBarOverlay(ctx) {
    if (!ctx) return;
    const o = ensureBarOverlay();
    const r = ctx.rect;
    if (ctx.axis === 'y') {
      const onLeft = ctx.side === 'left';
      o.style.left = Math.round(onLeft ? r.left : r.right - ctx.bar) + 'px';
      o.style.top = Math.round(r.top) + 'px';
      o.style.width = Math.round(ctx.bar) + 'px';
      o.style.height = Math.round(r.height) + 'px';
    } else {
      o.style.left = Math.round(r.left) + 'px';
      o.style.top = Math.round(r.bottom - ctx.bar) + 'px';
      o.style.width = Math.round(r.width) + 'px';
      o.style.height = Math.round(ctx.bar) + 'px';
    }
    o.style.display = 'block';
    barTarget = ctx;
  }

  function hideBarOverlay() {
    if (barDrag || !barOverlay) return;
    barOverlay.style.display = 'none';
    barTarget = null;
  }

  function onBarDown(e) {
    if (e.pointerType !== 'mouse' || e.button !== 0 || !barTarget) return;
    e.preventDefault();
    const el = barTarget.el;
    barDrag = {
      el,
      axis: barTarget.axis,
      rect: barTarget.rect,
      startX: e.clientX,
      startY: e.clientY,
      startTop: el.scrollTop,
      startLeft: el.scrollLeft,
      moved: false,
      pointerId: e.pointerId,
    };
    try { barOverlay.setPointerCapture(e.pointerId); } catch (err) { /* ignore */ }
  }

  function onBarWheel(e) {
    if (!barTarget) return;
    e.preventDefault();
    if (barTarget.axis === 'y') barTarget.el.scrollTop += e.deltaY;
    else barTarget.el.scrollLeft += e.deltaX || e.deltaY;
  }

  function trackBarHover(e) {
    if (barDrag) return;
    if (barOverlay && e.target === barOverlay) return;
    const ctx = scrollbarContext(e.target, e.clientX, e.clientY);
    if (ctx) placeBarOverlay(ctx);
    else hideBarOverlay();
  }

  function installScrollbarDrag() {
    window.addEventListener('pointermove', trackBarHover, { passive: true });
  }

  function groundHeightAt(x) {
    if (!cols) return 0;
    const f = clamp(x / COL_W, 0, cols - 1);
    const i = Math.floor(f);
    const j = Math.min(cols - 1, i + 1);
    const k = f - i;
    return smoothPile[i] * (1 - k) + smoothPile[j] * k;
  }

  /* every flake that lands adds to the bottom pile (the original 1.3.1 accumulation model).
     The Arc Obsidian flake layers are sparser and slower than the original's 65-135 flakes,
     so each landing adds proportionally more snow to keep the same gradual build-up pace. */
  function addFlakeToPile(x, r) {
    if (!cols) return;
    const c = clamp(Math.round(x / COL_W), 0, cols - 1);
    pile[c] = Math.min(MAX_PILE, pile[c] + (0.55 + r * 0.22) * 5);
  }

  function carvePile(x, amount) {
    if (!cols) return;
    const radiusCols = Math.ceil(32 / COL_W);
    const center = Math.round(x / COL_W);
    const start = Math.max(0, center - radiusCols);
    const end = Math.min(cols - 1, center + radiusCols);
    for (let i = start; i <= end; i += 1) {
      const d = Math.abs(i - center) / Math.max(1, radiusCols);
      const w = 1 - d;
      pile[i] = Math.max(0, pile[i] - amount * w * w);
    }
  }

  // Take up to `want` units of piled snow around x and return how much was actually removed.
  function scoopPile(x, want) {
    if (!cols) return 0;
    const radiusCols = Math.ceil(44 / COL_W);
    const center = Math.round(x / COL_W);
    const start = Math.max(0, center - radiusCols);
    const end = Math.min(cols - 1, center + radiusCols);
    let totalW = 0;
    let availableW = 0;
    for (let i = start; i <= end; i += 1) {
      const d = Math.abs(i - center) / Math.max(1, radiusCols);
      const w = (1 - d) * (1 - d);
      if (w <= 0) continue;
      totalW += w;
      availableW += Math.min(pile[i], want) * w;
    }
    if (totalW <= 0 || availableW <= 0) return 0;
    const scale = Math.min(want, availableW) / totalW;
    let removed = 0;
    for (let i = start; i <= end; i += 1) {
      const d = Math.abs(i - center) / Math.max(1, radiusCols);
      const w = (1 - d) * (1 - d);
      if (w <= 0) continue;
      const take = Math.min(pile[i], scale * w);
      pile[i] = Math.max(0, pile[i] - take);
      removed += take;
    }
    return removed;
  }

  function pushFlakesFromPointer(dx, dy) {
    if (Math.abs(dx) + Math.abs(dy) < 0.8) return;
    const R = 62;
    for (let li = 0; li < flakeLayers.length; li += 1) {
      const flakes = flakeLayers[li].flakes;
      for (let i = 0; i < flakes.length; i += 1) {
        const f = flakes[i];
        const ddx = f.x - pointer.x;
        const ddy = f.y - pointer.y;
        const d2 = ddx * ddx + ddy * ddy;
        if (d2 < R * R) {
          const d = Math.sqrt(d2) || 0.001;
          const k = (1 - d / R) * 1.15;
          f.x += (ddx / d) * Math.abs(dx) * k + dx * 0.35;
          f.y += (ddy / d) * Math.abs(dy) * k + dy * 0.25;
        }
      }
    }
  }

  function crumbleGroup(index, hitX, hitY) {
    const group = groups[index];
    if (!group) return;
    groups.splice(index, 1);
    for (let i = 0; i < group.length; i += 1) {
      const b = group[i];
      spawnParticles(b.x, b.y, 9, b.r * 0.7, 120);
    }
    // A little extra snow falls where the snowman stood.
    if (hitX !== undefined && hitY !== undefined) spawnParticles(hitX, hitY, 10, 12, 150);
  }

  function swipeBreaksSnowmen(speed) {
    if (hand || !groups.length || speed < 200) return;
    for (let gi = 0; gi < groups.length; gi += 1) {
      const g = groups[gi];
      for (let bi = 0; bi < g.length; bi += 1) {
        const b = g[bi];
        const dx = pointer.x - b.x;
        const dy = pointer.y - b.y;
        if (dx * dx + dy * dy <= (b.r + 2) * (b.r + 2)) {
          crumbleGroup(gi, pointer.x, pointer.y);
          return;
        }
      }
    }
  }

  function spawnParticles(x, y, count, spread, power) {
    for (let i = 0; i < count; i += 1) {
      if (particles.length >= MAX_PARTICLES) particles.shift();
      const a = rand(0, Math.PI * 2);
      const sp = rand(10, power || 70);
      particles.push({
        x: x + rand(-spread, spread),
        y: y + rand(-spread * 0.6, spread * 0.6),
        vx: Math.cos(a) * sp,
        vy: Math.sin(a) * sp - rand(10, 60),
        r: rand(1.2, 3.2),
        life: rand(0.35, 0.85),
        age: 0,
        alpha: rand(0.55, 0.95),
      });
    }
  }

  function onPointerMove(e) {
    if (e.pointerType !== 'mouse') return;
    const now = performance.now();
    const x = e.clientX;
    const y = e.clientY;
    updateLook(x, y);
    const dt = Math.max(0.004, (now - pointer.t) / 1000);
    if (pointer.t > 0) {
      pointer.vx = (x - pointer.x) / dt;
      pointer.vy = (y - pointer.y) / dt;
      const dx = x - pointer.x;
      const dy = y - pointer.y;
      if (pointer.inside) {
        pushFlakesFromPointer(dx, dy);
        if (y > H - 95) {
          carvePile(x, clamp((Math.abs(dx) + Math.abs(dy)) * 0.045, 0.1, 2.2));
          if (Math.random() < 0.35) spawnParticles(x, H - groundHeightAt(x) - 2, 1, 4, 30);
        }
      }
    }
    pointer.px = pointer.x;
    pointer.py = pointer.y;
    pointer.x = x;
    pointer.y = y;
    pointer.t = now;
    pointer.inside = true;
    if (!hand) swipeBreaksSnowmen(Math.hypot(pointer.vx, pointer.vy));

    if (hand) {
      const dx = x - hand.startX;
      const dy = y - hand.startY;
      hand.dist = Math.hypot(dx, dy);
      hand.r = Math.min(27, hand.baseR + hand.dist * (hand.fromPile ? 0.055 : 0.085));
      hand.x = x;
      hand.y = y;
      hand.samples.push({ x, y, t: now });
      while (hand.samples.length > 2 && now - hand.samples[0].t > 140) hand.samples.shift();
      if (Math.random() < 0.25) {
        spawnParticles(x + rand(-hand.r, hand.r), y + rand(-hand.r, hand.r), 1, 2, 26);
      }
    }
  }

  function onPointerDown(e) {
    if (!enabled || e.pointerType !== 'mouse' || (e.button !== undefined && e.button !== 0)) return;
    if (hand) return;
    if (barOverlay && e.target === barOverlay) return;
    if (isScrollbarHit(e.target, e.clientX, e.clientY)) return;
    const x = e.clientX;
    const y = e.clientY;
    const pileH = groundHeightAt(x);
    const onPile = pileH > 1.2 && y > H - pileH - 18;
    if (onPile) {
      // Snow gathered at the bottom can be collected even over panels, as long as
      // the click is not on an actual control (button, input, link, ...).
      if (isInteractiveTarget(e.target)) return;
    } else if (!isSnowSafeTarget(e.target)) {
      return;
    }
    e.preventDefault();
    let fromPile = false;
    let baseR = 9;
    if (onPile) {
      // Left click on the gathered snow at the bottom packs it into a snowball.
      const taken = scoopPile(x, clamp(5 + pileH * 0.85, 4, 32));
      if (taken > 0.4) {
        fromPile = true;
        baseR = clamp(9 + taken * 0.42, 10, 21);
        spawnParticles(x, H - pileH, 7, 11, 75);
      }
    } else if (y > H - 95) {
      carvePile(x, 0.8);
    }
    const drawY = fromPile ? Math.max(40, H - pileH - baseR * 0.9) : y;
    hand = {
      startX: x,
      startY: y,
      x,
      y: drawY,
      r: baseR,
      baseR,
      fromPile,
      dist: 0,
      samples: [{ x, y, t: performance.now() }],
    };
    pointer.x = x;
    pointer.y = y;
    pointer.inside = true;
  }

  function handVelocity() {
    if (!hand || hand.samples.length < 2) return { vx: 0, vy: 0 };
    const now = performance.now();
    const recent = hand.samples.filter((s) => now - s.t <= 140);
    if (recent.length < 2) return { vx: 0, vy: 0 };
    const first = recent[0];
    const last = recent[recent.length - 1];
    const dt = Math.max(0.016, (last.t - first.t) / 1000);
    let vx = (last.x - first.x) / dt;
    let vy = (last.y - first.y) / dt;
    const maxSpeed = 760;
    const sp = Math.hypot(vx, vy);
    if (sp > maxSpeed) { vx *= maxSpeed / sp; vy *= maxSpeed / sp; }
    return { vx, vy };
  }

  function topBallOfGroup(g) { return g[g.length - 1]; }

  function tryDropOnGroup(ball, velocity) {
    // Gently releasing near the top of an existing ball places it directly on top.
    const speed = Math.hypot(velocity.vx, velocity.vy);
    if (speed > 260) return false;
    let best = null;
    let bestDist = Infinity;
    for (let i = 0; i < groups.length; i += 1) {
      const g = groups[i];
      if (!g.length || g.length >= 3) continue;
      const top = topBallOfGroup(g);
      const dx = Math.abs(ball.x - top.x);
      const dy = ball.y - (top.y - top.r);
      const reachX = top.r * 1.05 + ball.r * 0.75;
      if (dx <= reachX && dy > -top.r * 1.2 && dy < top.r + ball.r * 2.2) {
        const score = dx * dx + dy * dy * 0.35;
        if (score < bestDist) { bestDist = score; best = g; }
      }
    }
    if (!best) return false;
    attachToGroup(best, ball);
    return true;
  }

  function attachToGroup(group, ball) {
    const top = topBallOfGroup(group);
    const x = top.x;
    const y = top.y - top.r * 0.78 - ball.r * 0.86;
    ball.x = x;
    ball.y = y;
    ball.vx = 0;
    ball.vy = 0;
    ball.resting = true;
    ball.stacked = true;
    ball.group = group;
    ball.wobble = 1;
    group.push(ball);
    spawnParticles(x, y, 6, top.r * 0.8, 55);
    if (group.length >= 3) {
      spawnParticles(x, y - 12, 18, 20, 95);
      if (!firstSnowmanToastShown && typeof window.toast === 'function') {
        firstSnowmanToastShown = true;
        window.toast('⛄ آدم‌برفی ساخته شد!', 'ok');
      }
    }
  }

  function makeRestingFromFlying(ball) {
    const floor = H - groundHeightAt(ball.x);
    ball.resting = true;
    ball.stacked = false;
    ball.vx = 0;
    ball.vy = 0;
    ball.y = floor - ball.r * 0.86;
    const group = [ball];
    ball.group = group;
    groups.push(group);
    // Add the impact to the snow pile around the ball.
    const c = Math.round(ball.x / COL_W);
    for (let i = Math.max(0, c - 2); i <= Math.min(cols - 1, c + 2); i += 1) {
      pile[i] = Math.min(MAX_PILE, pile[i] + 2.0);
    }
    if (groups.length > MAX_GROUPS) {
      const removed = groups.shift();
      for (let i = 0; i < removed.length; i += 1) {
        spawnParticles(removed[i].x, removed[i].y, 4, removed[i].r * 0.7, 45);
      }
    }
  }

  function finishHand() {
    if (!hand) return;
    const h = hand;
    hand = null;
    const vel = handVelocity();
    const ball = {
      x: h.x, y: h.y, r: h.r, vx: 0, vy: 0,
      resting: false, stacked: false, group: null, wobble: 1, rot: rand(0, 6),
    };
    // If the pointer barely moved, throw with a little upward toss; otherwise
    // use the drag velocity as the throw direction.
    if (h.dist < 14) {
      ball.vx = rand(-35, 35);
      ball.vy = -rand(h.fromPile ? 175 : 210, h.fromPile ? 255 : 290);
      ball.r = clamp(h.r, 10, h.fromPile ? 22 : 14);
    } else {
      ball.vx = vel.vx;
      ball.vy = vel.vy;
    }
    // Gentle placement on an existing snowman / ball when released slowly near it.
    if (tryDropOnGroup(ball, vel)) {
      // attached directly; ball object now sits in the group
      return;
    }
    // If released very slowly on the ground, let physics settle it naturally.
    balls.push(ball);
    pushFlakesFromPointer(ball.vx * 0.02, ball.vy * 0.02);
  }

  function onPointerUp(e) {
    if (e.pointerType !== 'mouse') return;
    if (hand) finishHand();
  }

  function cancelHand() {
    if (!hand) return;
    hand = null;
  }

  function onLeave() {
    pointer.inside = false;
    cancelHand();
  }

  function onBlur() {
    cancelHand();
  }

  function onKeyDown(e) {
    if (e.key === 'Escape' && hand) cancelHand();
  }

  function bindEvents() {
    window.addEventListener('pointermove', onPointerMove, { passive: true });
    window.addEventListener('pointerdown', onPointerDown, { passive: false });
    window.addEventListener('pointerup', onPointerUp, { passive: true });
    window.addEventListener('pointercancel', onSceneLeave, { passive: true });
    document.documentElement.addEventListener('pointerleave', onLeave, { passive: true });
    window.addEventListener('blur', onBlur);
    window.addEventListener('resize', onResize, { passive: true });
    window.addEventListener('keydown', onKeyDown);
    document.addEventListener('visibilitychange', onVisibility);
  }

  function unbindEvents() {
    window.removeEventListener('pointermove', onPointerMove);
    window.removeEventListener('pointerdown', onPointerDown);
    window.removeEventListener('pointerup', onPointerUp);
    window.removeEventListener('pointercancel', onSceneLeave);
    document.documentElement.removeEventListener('pointerleave', onLeave);
    window.removeEventListener('blur', onBlur);
    window.removeEventListener('resize', onResize);
    window.removeEventListener('keydown', onKeyDown);
    document.removeEventListener('visibilitychange', onVisibility);
  }

  function onSceneLeave() { cancelHand(); }

  function onResize() {
    if (!enabled) return;
    resize();
  }

  function onVisibility() {
    lastTs = 0;
  }

  // ---------------- simulation ----------------
  function update(dt) {
    // Smooth the ground pile (cheap diffusion + averaging).
    for (let i = 0; i < cols; i += 1) {
      const left = pile[i > 0 ? i - 1 : i];
      const right = pile[i < cols - 1 ? i + 1 : i];
      smoothPile[i] = pile[i] * 0.6 + (left + right) * 0.2;
      if (smoothPile[i] < 0.05) smoothPile[i] = 0;
    }

    // Flying snowballs.
    for (let i = balls.length - 1; i >= 0; i -= 1) {
      const b = balls[i];
      b.wobble = Math.max(0, b.wobble - dt * 4);
      b.vy += 900 * dt;
      b.vx *= (1 - dt * 0.18);
      b.x += b.vx * dt;
      b.y += b.vy * dt;
      b.rot += (b.vx * 0.01) * dt;

      // Walls.
      if (b.x < b.r) { b.x = b.r; b.vx = Math.abs(b.vx) * 0.5; }
      if (b.x > W - b.r) { b.x = W - b.r; b.vx = -Math.abs(b.vx) * 0.5; }

      // Try stacking / colliding with resting groups.
      let resolved = false;
      for (let gi = 0; gi < groups.length && !resolved; gi += 1) {
        const g = groups[gi];
        if (!g.length) continue;
        if (g.length < 3) {
          const top = topBallOfGroup(g);
          const dx = b.x - top.x;
          const dy = b.y - top.y;
          const dist = Math.hypot(dx, dy);
          if (b.vy > -60 && b.y < top.y + top.r * 0.4 && dist < top.r * 0.92 + b.r * 0.95) {
            attachToGroup(g, b);
            balls.splice(i, 1);
            resolved = true;
            break;
          }
        }
        // Bounce off the sides of any ball in the group.
        for (let bi = 0; bi < g.length; bi += 1) {
          const e = g[bi];
          const dx = b.x - e.x;
          const dy = b.y - e.y;
          const minDist = e.r + b.r * 0.9;
          const dist = Math.hypot(dx, dy) || 0.001;
          if (dist < minDist) {
            const nx = dx / dist;
            const ny = dy / dist;
            const overlap = minDist - dist;
            b.x += nx * overlap;
            b.y += ny * overlap;
            const vn = b.vx * nx + b.vy * ny;
            if (vn < 0) {
              b.vx -= 1.45 * vn * nx;
              b.vy -= 1.45 * vn * ny;
              b.vx *= 0.72;
              b.vy *= 0.72;
            }
            spawnParticles(b.x, b.y, 3, b.r * 0.5, 40);
          }
        }
      }
      if (resolved) continue;

      // Ground collision.
      const floor = H - groundHeightAt(b.x) - 1;
      if (b.y + b.r * 0.88 >= floor) {
        b.y = floor - b.r * 0.88;
        if (b.vy > 110) {
          spawnParticles(b.x, b.y + b.r * 0.5, 5, b.r * 0.5, 55);
          b.vy = -b.vy * 0.32;
          b.vx *= 0.68;
        } else {
          makeRestingFromFlying(b);
          balls.splice(i, 1);
          continue;
        }
      }
      if (b.y - b.r > H + 40 || b.x < -80 || b.x > W + 80) {
        balls.splice(i, 1);
      }
    }

    // Particles.
    for (let i = particles.length - 1; i >= 0; i -= 1) {
      const p = particles[i];
      p.age += dt;
      if (p.age >= p.life) { particles.splice(i, 1); continue; }
      p.vy += 55 * dt;
      p.x += p.vx * dt;
      p.y += p.vy * dt;
      p.vx *= (1 - dt * 1.6);
    }
  }

  // ---------------- drawing ----------------
  function drawPile() {
    let maxH = 0;
    for (let i = 0; i < cols; i += 1) if (smoothPile[i] > maxH) maxH = smoothPile[i];
    if (maxH < 0.3) return;

    ctx.beginPath();
    ctx.moveTo(0, H);
    ctx.lineTo(0, H - smoothPile[0]);
    for (let i = 1; i < cols; i += 1) {
      const x = i * COL_W;
      const y = H - smoothPile[i];
      const px = (i - 1) * COL_W;
      const py = H - smoothPile[i - 1];
      ctx.quadraticCurveTo(px, py, (px + x) / 2, (py + y) / 2);
    }
    const lastX = (cols - 1) * COL_W;
    ctx.quadraticCurveTo(lastX, H - smoothPile[cols - 1], W, H - smoothPile[cols - 1]);
    ctx.lineTo(W, H);
    ctx.closePath();
    const grad = ctx.createLinearGradient(0, H - maxH, 0, H);
    grad.addColorStop(0, 'rgba(255,255,255,0.96)');
    grad.addColorStop(1, 'rgba(225,240,252,0.93)');
    ctx.fillStyle = grad;
    ctx.fill();

    // Soft blue top edge.
    ctx.beginPath();
    ctx.moveTo(0, H - smoothPile[0]);
    for (let i = 1; i < cols; i += 1) {
      const x = i * COL_W;
      const y = H - smoothPile[i];
      const px = (i - 1) * COL_W;
      const py = H - smoothPile[i - 1];
      ctx.quadraticCurveTo(px, py, (px + x) / 2, (py + y) / 2);
    }
    ctx.strokeStyle = 'rgba(145,185,225,0.42)';
    ctx.lineWidth = 1.2;
    ctx.stroke();
  }

  function drawBall(b, alpha) {
    const r = b.r;
    ctx.save();
    ctx.globalAlpha = alpha === undefined ? 1 : alpha;
    const grad = ctx.createRadialGradient(b.x - r * 0.32, b.y - r * 0.35, r * 0.1, b.x, b.y, r);
    grad.addColorStop(0, '#ffffff');
    grad.addColorStop(0.72, '#f2f8ff');
    grad.addColorStop(1, '#d4e5f5');
    ctx.fillStyle = grad;
    ctx.beginPath();
    ctx.arc(b.x, b.y, r, 0, Math.PI * 2);
    ctx.fill();
    ctx.strokeStyle = 'rgba(120,160,200,0.45)';
    ctx.lineWidth = 1.1;
    ctx.stroke();
    // Snowy speckles.
    ctx.fillStyle = 'rgba(150,185,220,0.35)';
    const seed = (b.seed || 1);
    for (let i = 0; i < 3; i += 1) {
      const a = seed * 1.7 + i * 2.1;
      const rr = r * (0.28 + 0.18 * i);
      ctx.beginPath();
      ctx.arc(b.x + Math.cos(a) * rr, b.y + Math.sin(a * 1.4) * rr * 0.7, Math.max(0.8, r * 0.055), 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.restore();
  }

  /* ---------- current snowman shapes (Arc Obsidian) ---------- */
  function drawSnowball(ctx, x, y, r) {
    ctx.save();
    /* soft cool-white 3D body with a gentle blue underside (matches the starter SVG snowman) */
    const g = ctx.createRadialGradient(x - r * 0.38, y - r * 0.42, r * 0.08, x + r * 0.06, y + r * 0.10, r * 1.12);
    g.addColorStop(0, '#ffffff');
    g.addColorStop(0.34, '#f8fbff');
    g.addColorStop(0.62, '#e6f0fb');
    g.addColorStop(0.84, '#cadcf0');
    g.addColorStop(1, '#a6c0de');
    ctx.fillStyle = g;
    ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.fill();
    /* cool blue crescent hugging the underside (grounded weight) */
    ctx.strokeStyle = 'rgba(132, 163, 201, .42)';
    ctx.lineWidth = Math.max(1, r * 0.14);
    ctx.lineCap = 'round';
    ctx.beginPath(); ctx.arc(x, y, r * 0.84, Math.PI * 0.14, Math.PI * 0.86); ctx.stroke();
    /* whisper of warm amber rim light on the right side (from the top-right glow) */
    ctx.strokeStyle = 'rgba(255, 224, 179, .62)';
    ctx.lineWidth = Math.max(1, r * 0.11);
    ctx.beginPath(); ctx.arc(x, y, r * 0.93, -Math.PI * 0.30, Math.PI * 0.18); ctx.stroke();
    /* crisp soft highlight upper-left + a second tiny sparkle */
    ctx.fillStyle = 'rgba(255,255,255,.92)';
    ctx.beginPath(); ctx.ellipse(x - r * 0.36, y - r * 0.42, r * 0.19, r * 0.30, -0.5, 0, Math.PI * 2); ctx.fill();
    ctx.fillStyle = 'rgba(255,255,255,.55)';
    ctx.beginPath(); ctx.ellipse(x - r * 0.12, y - r * 0.60, r * 0.08, r * 0.12, -0.3, 0, Math.PI * 2); ctx.fill();
    /* soft outer rim on the lit side so the ball separates cleanly from the dark floor */
    ctx.strokeStyle = 'rgba(255, 255, 255, .26)';
    ctx.lineWidth = Math.max(0.6, r * 0.05);
    ctx.beginPath(); ctx.arc(x, y, r * 0.97, Math.PI * 0.95, Math.PI * 1.72); ctx.stroke();
    ctx.restore();
  }

  /* little forked twig arm, anchored inside the snowball silhouette (drawn before the balls → never detached) */
  function drawTwigArm(ctx, ax, ay, dir, len, lift, width) {
    const tipX = ax + dir * len * 0.92;
    const tipY = ay - len * lift;
    const cX = ax + dir * len * 0.5;
    const cY = ay - len * lift * 0.34;
    ctx.save();
    ctx.strokeStyle = '#7a5438';
    ctx.lineWidth = width;
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    /* main twig — gentle upward curve */
    ctx.beginPath();
    ctx.moveTo(ax, ay);
    ctx.quadraticCurveTo(cX, cY, tipX, tipY);
    ctx.stroke();
    /* two tiny fork fingers near the tip */
    ctx.lineWidth = Math.max(1, width * 0.82);
    const bx = ax + dir * len * 0.62, by = ay - len * lift * 0.55;
    ctx.beginPath();
    ctx.moveTo(bx, by);
    ctx.lineTo(bx + dir * len * 0.12, by - len * 0.36);   /* finger: up */
    ctx.moveTo(bx, by);
    ctx.lineTo(bx + dir * len * 0.38, by - len * 0.10);   /* finger: outward */
    ctx.stroke();
    /* warm highlight along the upper edge of the twig */
    ctx.strokeStyle = 'rgba(255, 214, 160, .30)';
    ctx.lineWidth = Math.max(0.5, width * 0.34);
    ctx.beginPath();
    ctx.moveTo(ax + dir * len * 0.14, ay - len * lift * 0.12);
    ctx.quadraticCurveTo(cX, cY - width * 0.3, tipX, tipY);
    ctx.stroke();
    ctx.restore();
  }

  function drawCoalButton(ctx, x, y, r) {
    ctx.save();
    ctx.fillStyle = '#1c2333';
    ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.fill();
    ctx.strokeStyle = 'rgba(255,255,255,.16)';
    ctx.lineWidth = Math.max(0.45, r * 0.3);
    ctx.lineCap = 'round';
    ctx.beginPath(); ctx.arc(x, y, r * 0.86, Math.PI * 1.02, Math.PI * 1.72); ctx.stroke();
    ctx.fillStyle = 'rgba(255,255,255,.78)';
    ctx.beginPath(); ctx.arc(x - r * 0.3, y - r * 0.32, r * 0.3, 0, Math.PI * 2); ctx.fill();
    ctx.restore();
  }

  /* bright orange carrot nose pointing toward the warm right side */
  function drawCarrot(ctx, top) {
    const r = top.r;
    ctx.save();
    ctx.beginPath();
    ctx.moveTo(top.x + r * 0.02, top.y + r * 0.02);
    ctx.lineTo(top.x + r * 1.06, top.y + r * 0.20);
    ctx.lineTo(top.x + r * 0.06, top.y + r * 0.29);
    ctx.closePath();
    const cg = ctx.createLinearGradient(top.x, top.y - r * 0.1, top.x + r * 0.9, top.y + r * 0.3);
    cg.addColorStop(0, '#ffd47e'); cg.addColorStop(0.4, '#ffa62e'); cg.addColorStop(0.82, '#f28513'); cg.addColorStop(1, '#dc6a0c');
    ctx.fillStyle = cg; ctx.fill();
    ctx.strokeStyle = 'rgba(190, 86, 12, .9)'; ctx.lineWidth = Math.max(0.5, r * 0.055); ctx.lineJoin = 'round'; ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(top.x + r * 0.16, top.y + r * 0.075);
    ctx.lineTo(top.x + r * 0.84, top.y + r * 0.185);
    ctx.strokeStyle = 'rgba(255, 240, 200, .8)'; ctx.lineWidth = Math.max(0.5, r * 0.06); ctx.lineCap = 'round'; ctx.stroke();
    ctx.restore();
  }

  /* neat cozy terracotta knitted scarf: wrapped band + gently fluttering tail with fringes */
  function drawScarf(ctx, top, mid, tSec, seedX) {
    const sw = mid.r * 1.78;
    const sh = Math.max(3.6, top.r * 0.66);
    const sy = top.y + top.r * 0.55;
    const sway = Math.sin(tSec * 2.3 + seedX * 0.05) * top.r * 0.16;
    ctx.save();
    /* tail first (its top tucks under the wrap band) */
    const tx = top.x - sw * 0.40, ty = sy + sh * 0.30;
    const tg = ctx.createLinearGradient(tx, ty, tx - sw * 0.2, ty + sh * 2.4);
    tg.addColorStop(0, '#c9684a'); tg.addColorStop(1, '#9c4227');
    ctx.beginPath();
    ctx.moveTo(tx + sw * 0.06, ty - sh * 0.1);
    ctx.bezierCurveTo(tx - sw * 0.10 + sway * 0.5, ty + sh * 0.9, tx - sw * 0.26 + sway, ty + sh * 1.7, tx - sw * 0.16 + sway * 1.6, ty + sh * 2.5);
    ctx.lineTo(tx + sw * 0.06 + sway * 1.6, ty + sh * 2.34);
    ctx.bezierCurveTo(tx - sw * 0.03 + sway, ty + sh * 1.56, tx + sw * 0.04 + sway * 0.5, ty + sh * 0.86, tx + sw * 0.2, ty + sh * 0.4);
    ctx.closePath();
    ctx.fillStyle = tg; ctx.fill();
    ctx.strokeStyle = 'rgba(125, 52, 28, .8)'; ctx.lineWidth = Math.max(0.5, sh * 0.12); ctx.lineJoin = 'round'; ctx.stroke();
    /* fringes at the tail end */
    ctx.strokeStyle = '#b4522f'; ctx.lineWidth = Math.max(0.7, sh * 0.16); ctx.lineCap = 'round';
    ctx.beginPath();
    ctx.moveTo(tx - sw * 0.14 + sway * 1.6, ty + sh * 2.5); ctx.lineTo(tx - sw * 0.20 + sway * 1.7, ty + sh * 2.92);
    ctx.moveTo(tx - sw * 0.04 + sway * 1.6, ty + sh * 2.42); ctx.lineTo(tx - sw * 0.06 + sway * 1.7, ty + sh * 2.88);
    ctx.moveTo(tx + sw * 0.06 + sway * 1.6, ty + sh * 2.34); ctx.lineTo(tx + sw * 0.09 + sway * 1.7, ty + sh * 2.76);
    ctx.stroke();
    /* wrapped band with a soft knit feel */
    const sg = ctx.createLinearGradient(top.x - sw / 2, sy, top.x + sw / 2, sy + sh);
    sg.addColorStop(0, '#e58a64'); sg.addColorStop(0.5, '#cc6442'); sg.addColorStop(1, '#a94a2c');
    ctx.fillStyle = sg;
    ctx.beginPath();
    if (ctx.roundRect) ctx.roundRect(top.x - sw / 2, sy, sw, sh, sh * 0.55);
    else ctx.rect(top.x - sw / 2, sy, sw, sh);
    ctx.fill();
    ctx.strokeStyle = 'rgba(125, 52, 28, .75)'; ctx.lineWidth = Math.max(0.45, sh * 0.11); ctx.stroke();
    /* knit ribbing */
    ctx.strokeStyle = 'rgba(255, 206, 180, .55)'; ctx.lineWidth = Math.max(0.5, sh * 0.14); ctx.lineCap = 'round';
    ctx.beginPath();
    const ribs = 6;
    for (let i = 1; i < ribs; i++) {
      const rx = top.x - sw / 2 + (sw * i) / ribs;
      ctx.moveTo(rx, sy + sh * 0.28); ctx.lineTo(rx, sy + sh * 0.74);
    }
    ctx.stroke();
    /* soft top sheen */
    ctx.strokeStyle = 'rgba(255, 235, 215, .5)'; ctx.lineWidth = Math.max(0.5, sh * 0.1);
    ctx.beginPath(); ctx.moveTo(top.x - sw * 0.36, sy + sh * 0.2); ctx.lineTo(top.x + sw * 0.3, sy + sh * 0.2); ctx.stroke();
    ctx.restore();
  }

  function drawSnowman(g, tSec) {
    const count = g.length;
    if (!count) return;
    const bottom = g[0];
    const top = g[count - 1];

    /* soft radial contact shadow resting on the ground */
    ctx.save();
    const shR = bottom.r * 1.62, shRy = Math.max(3.2, bottom.r * 0.30);
    ctx.translate(bottom.x, bottom.y + bottom.r * 0.9);
    ctx.scale(1, shRy / shR);
    const shG = ctx.createRadialGradient(0, 0, shR * 0.1, 0, 0, shR);
    shG.addColorStop(0, 'rgba(3, 9, 20, .62)');
    shG.addColorStop(0.55, 'rgba(3, 9, 20, .34)');
    shG.addColorStop(1, 'rgba(3, 9, 20, 0)');
    ctx.fillStyle = shG;
    ctx.beginPath(); ctx.arc(0, 0, shR, 0, Math.PI * 2); ctx.fill();
    ctx.restore();

    /* little forked twig arms tucked behind the snowballs (3-tier: middle-ball shoulders · 2-tier: body sides) */
    if (count >= 2) {
      const three = count >= 3;
      const at = three ? g[1] : g[0];
      const len = at.r * (three ? 1.75 : 1.42);
      const lift = 0.78;
      const ay = at.y - at.r * (three ? 0.16 : 0.30);
      const axOff = at.r * 0.74;
      const width = Math.max(1.5, at.r * 0.125);
      drawTwigArm(ctx, at.x - axOff, ay, -1, len, lift, width);
      drawTwigArm(ctx, at.x + axOff, ay, 1, len, lift, width);
    }

    for (let i = 0; i < count; i += 1) drawSnowball(ctx, g[i].x, g[i].y, g[i].r);

    if (count >= 2) {
      /* tiny crisp coal buttons down the belly */
      const bRad = Math.max(1, bottom.r * 0.088);
      const bYs = count >= 3 ? [-0.10, 0.26, 0.62] : [-0.06, 0.34];
      for (const f of bYs) drawCoalButton(ctx, bottom.x, bottom.y + bottom.r * f, bRad);
      if (count >= 3) {
        const mid = g[1];
        const mRad = Math.max(0.9, mid.r * 0.09);
        for (const f of [-0.04, 0.38]) drawCoalButton(ctx, mid.x, mid.y + mid.r * f, mRad);
      }

      /* face on the head ball: rosy cheeks, pointer-tracking coal eyes with catchlights, smile */
      const lx = clamp((pointer.x - top.x) / 140, -1, 1);
      const ly = clamp((pointer.y - top.y) / 140, -1, 1);
      ctx.save();
      const er = Math.max(1.05, top.r * 0.165);
      ctx.fillStyle = 'rgba(255, 143, 154, .36)';
      ctx.beginPath(); ctx.arc(top.x - top.r * 0.58, top.y + top.r * 0.10, top.r * 0.21, 0, Math.PI * 2); ctx.fill();
      ctx.beginPath(); ctx.arc(top.x + top.r * 0.58, top.y + top.r * 0.10, top.r * 0.21, 0, Math.PI * 2); ctx.fill();
      for (const sgn of [-1, 1]) {
        const ex = top.x + sgn * top.r * 0.34 + lx * top.r * 0.13;
        const ey = top.y - top.r * 0.16 + ly * top.r * 0.11;
        ctx.fillStyle = '#141c2e';
        ctx.beginPath(); ctx.arc(ex, ey, er, 0, Math.PI * 2); ctx.fill();
        ctx.fillStyle = 'rgba(255,255,255,.96)';
        ctx.beginPath(); ctx.arc(ex - er * 0.32, ey - er * 0.34, er * 0.38, 0, Math.PI * 2); ctx.fill();
        ctx.fillStyle = 'rgba(255,255,255,.55)';
        ctx.beginPath(); ctx.arc(ex + er * 0.30, ey + er * 0.30, er * 0.16, 0, Math.PI * 2); ctx.fill();
      }
      ctx.strokeStyle = 'rgba(64, 74, 96, .95)';
      ctx.lineWidth = Math.max(0.9, top.r * 0.09);
      ctx.lineCap = 'round';
      ctx.beginPath(); ctx.arc(top.x, top.y + top.r * 0.20, top.r * 0.31, Math.PI * 0.18, Math.PI * 0.82); ctx.stroke();
      ctx.restore();

      /* bright orange carrot nose */
      drawCarrot(ctx, top);

      /* 3-tier: neat cozy terracotta knitted scarf with a gently fluttering tail */
      if (count >= 3) drawScarf(ctx, top, g[1], tSec, bottom.x);
    }
  }

  function drawParticles() {
    for (let i = 0; i < particles.length; i += 1) {
      const p = particles[i];
      ctx.globalAlpha = p.alpha * (1 - p.age / p.life);
      ctx.fillStyle = '#ffffff';
      ctx.beginPath();
      ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.globalAlpha = 1;
  }

  function drawHand() {
    if (!hand) return;
    const vel = handVelocity();
    const speed = Math.hypot(vel.vx, vel.vy);
    // Dotted throw preview when dragging fast enough.
    if (speed > 160) {
      ctx.save();
      let sx = hand.x;
      let sy = hand.y;
      let vx = vel.vx;
      let vy = vel.vy;
      const step = 0.055;
      for (let i = 0; i < 9; i += 1) {
        vy += 900 * step;
        sx += vx * step;
        sy += vy * step;
        ctx.globalAlpha = 0.5 - i * 0.045;
        ctx.fillStyle = '#ffffff';
        ctx.beginPath();
        ctx.arc(sx, sy, Math.max(1.2, 3.2 - i * 0.25), 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.restore();
    }
    drawBall({ x: hand.x, y: hand.y, r: hand.r, seed: 3 }, 1);
    // Sparkle ring while growing.
    if (hand.dist > 20) {
      ctx.save();
      ctx.globalAlpha = 0.55;
      ctx.strokeStyle = '#bfe3ff';
      ctx.lineWidth = 1.3;
      ctx.beginPath();
      ctx.arc(hand.x, hand.y, hand.r + 4, 0, Math.PI * 2);
      ctx.stroke();
      ctx.restore();
    }
  }

  function draw() {
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, W, H);
    drawPile();
    for (let i = 0; i < groups.length; i += 1) drawSnowman(groups[i], time);
    for (let i = 0; i < balls.length; i += 1) {
      const b = balls[i];
      drawBall({ x: b.x, y: b.y, r: b.r, seed: 2 }, 1);
    }
    drawParticles();
    drawHand();
  }

  function loop(ts) {
    raf = 0;
    if (!enabled) return;
    if (!lastTs) lastTs = ts;
    const dt = Math.min(0.04, Math.max(0.001, (ts - lastTs) / 1000));
    lastTs = ts;
    if (!document.hidden) {
      time += dt;
      const wind = Math.sin(time * 0.35) * 9 + Math.sin(time * 0.11 + 1.3) * 5;
      for (let i = 0; i < flakeLayers.length; i += 1) flakeLayers[i].step(dt, time, wind);
      update(dt);
      look.x += (lookTarget.x - look.x) * 0.16;
      look.y += (lookTarget.y - look.y) * 0.16;
      applyLook();
      draw();
      for (let i = 0; i < flakeLayers.length; i += 1) flakeLayers[i].draw(time);
    }
    raf = requestAnimationFrame(loop);
  }

  /* ---------- fixed little snowman standing on the composer's top edge ---------- */
  const MAX_LOOK = 1.25;
  const HEAD_CX_FRAC = 0.5;
  const HEAD_CY_FRAC = (23.2 - 6) / 71;
  let snowmanEl = null;
  let eyeL = null, eyeR = null;
  const look = { x: 0.35, y: 0.2 };
  const lookTarget = { x: 0.35, y: 0.2 };

  /* ---------- 2. adorable miniature snowman (viewBox 3 6 90 71), same scale 1.24 ---------- */
  const SNOWMAN_SVG =
    '<svg viewBox="3 6 90 71" preserveAspectRatio="xMidYMid meet" role="img" aria-label="آدم‌برفی کوچک روی کادر پیام">' +
      '<defs>' +
        '<radialGradient id="arcBall" cx="0.36" cy="0.27" r="0.82">' +
          '<stop offset="0" stop-color="#ffffff"/><stop offset=".42" stop-color="#f6faff"/>' +
          '<stop offset=".78" stop-color="#d7e5f7"/><stop offset="1" stop-color="#aec6e2"/>' +
        '</radialGradient>' +
        '<radialGradient id="arcCarrot" cx="0.25" cy="0.35" r="0.9">' +
          '<stop offset="0" stop-color="#ffc673"/><stop offset=".55" stop-color="#f8962f"/><stop offset="1" stop-color="#dd6c12"/>' +
        '</radialGradient>' +
        '<linearGradient id="arcScarf" x1="0" y1="0" x2="1" y2="1">' +
          '<stop offset="0" stop-color="#e18561"/><stop offset=".55" stop-color="#c65f3e"/><stop offset="1" stop-color="#a5482b"/>' +
        '</linearGradient>' +
        '<linearGradient id="arcScarfTail" x1="0" y1="0" x2="1" y2="1">' +
          '<stop offset="0" stop-color="#cf6a48"/><stop offset="1" stop-color="#9c4227"/>' +
        '</linearGradient>' +
        '<linearGradient id="arcLip" gradientUnits="userSpaceOnUse" x1="0" y1="65" x2="0" y2="71">' +
          '<stop offset="0" stop-color="#e3edf9"/><stop offset=".45" stop-color="#c6d8ec"/><stop offset="1" stop-color="#93a9c4"/>' +
        '</linearGradient>' +
        '<filter id="arcSoftBlur" x="-45%" y="-140%" width="190%" height="380%"><feGaussianBlur stdDeviation="2.2"/></filter>' +
      '</defs>' +

      /* soft contact shadow resting on the snow bank */
      '<ellipse cx="48.4" cy="67" rx="20" ry="3.2" fill="#08111f" opacity=".42" filter="url(#arcSoftBlur)"/>' +

      /* little twig arms (behind the snowballs) — the right arm waves gently (CSS) */
      '<g fill="none" stroke="#7a5438" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">' +
        '<path d="M 37.6 39.4 C 32.8 37.4 28.8 34.6 25.2 31"/>' +
        '<path d="M 30.8 35.8 L 28.6 32"/>' +
        '<path d="M 27.4 33.3 L 24.2 33"/>' +
      '</g>' +
      '<g id="arcSnowArmR" fill="none" stroke="#7a5438" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">' +
        '<path d="M 58.4 38.6 C 62.8 37 67 34.6 70.8 31.6"/>' +
        '<path d="M 66 34.8 L 67.4 31"/>' +
        '<path d="M 68.8 32.8 L 71.8 32.5"/>' +
      '</g>' +

      /* three soft shaded snowballs */
      '<circle cx="48" cy="52.5" r="15.5" fill="url(#arcBall)" stroke="#ffffff" stroke-opacity=".5" stroke-width=".6"/>' +
      '<circle cx="48" cy="37.2" r="11.8" fill="url(#arcBall)" stroke="#ffffff" stroke-opacity=".5" stroke-width=".6"/>' +
      '<circle cx="48" cy="23.2" r="9.4" fill="url(#arcBall)" stroke="#ffffff" stroke-opacity=".5" stroke-width=".6"/>' +

      /* soft blue crescent shading at the base of each ball */
      '<path d="M 36.4 58.8 A 15.5 15.5 0 0 0 60.6 59.6" fill="none" stroke="#9fbad9" stroke-width="1.4" opacity=".45" stroke-linecap="round"/>' +
      '<path d="M 38.4 42.4 A 11.8 11.8 0 0 0 57.2 42.8" fill="none" stroke="#9fbad9" stroke-width="1.2" opacity=".4" stroke-linecap="round"/>' +
      '<path d="M 40.2 27.6 A 9.4 9.4 0 0 0 55.8 27.8" fill="none" stroke="#9fbad9" stroke-width="1" opacity=".35" stroke-linecap="round"/>' +

      /* crisp highlights on the upper-left of each ball */
      '<ellipse cx="41.2" cy="45" rx="3" ry="4.4" fill="#ffffff" opacity=".9" transform="rotate(-28 41.2 45)"/>' +
      '<ellipse cx="42.2" cy="32.6" rx="2.1" ry="3" fill="#ffffff" opacity=".85" transform="rotate(-28 42.2 32.6)"/>' +
      '<ellipse cx="43.8" cy="19.4" rx="1.5" ry="2.1" fill="#ffffff" opacity=".85" transform="rotate(-28 43.8 19.4)"/>' +

      /* whisper of warm amber rim light on the right-facing sides (from the top-right glow) */
      '<g fill="none" stroke="#ffe0b3" stroke-linecap="round" opacity=".5">' +
        '<path d="M 54 16 A 9.4 9.4 0 0 1 57.3 24.8" stroke-width="1"/>' +
        '<path d="M 59.4 34.2 A 11.8 11.8 0 0 1 57.7 44" stroke-width="1.1"/>' +
        '<path d="M 60.7 43.6 A 15.5 15.5 0 0 1 61.4 60.3" stroke-width="1.2"/>' +
      '</g>' +

      /* face: rosy cheeks, bold coal eyes + white catchlights (track the pointer), carrot nose, smile */
      '<circle cx="42.5" cy="24.2" r="2" fill="#ff8f9a" opacity=".36"/>' +
      '<circle cx="53.5" cy="24.2" r="2" fill="#ff8f9a" opacity=".36"/>' +
      '<g id="arcSnowEyeL" transform="translate(0.35 0.2)">' +
        '<circle cx="44.6" cy="21.7" r="2.05" fill="#141c2e"/>' +
        '<circle cx="43.94" cy="21" r=".78" fill="#ffffff" opacity=".96"/>' +
        '<circle cx="45.22" cy="22.32" r=".33" fill="#ffffff" opacity=".55"/>' +
      '</g>' +
      '<g id="arcSnowEyeR" transform="translate(0.35 0.2)">' +
        '<circle cx="51.2" cy="21.7" r="2.05" fill="#141c2e"/>' +
        '<circle cx="50.54" cy="21" r=".78" fill="#ffffff" opacity=".96"/>' +
        '<circle cx="51.82" cy="22.32" r=".33" fill="#ffffff" opacity=".55"/>' +
      '</g>' +
      '<path d="M 45.4 26.7 Q 48 28.7 50.6 26.7" fill="none" stroke="#404a60" stroke-width="1.05" stroke-linecap="round" opacity=".95"/>' +
      '<path d="M 51.9 23.7 L 62.3 25.6 Q 63.1 25.75 62.3 26.05 L 51.6 26.2 Z" fill="url(#arcCarrot)" stroke="#c95e12" stroke-width=".35" stroke-linejoin="round"/>' +
      '<path d="M 52.8 24.5 L 60.3 25.55" fill="none" stroke="#ffe0b1" stroke-width=".7" stroke-linecap="round" opacity=".7"/>' +

      /* coal buttons */
      '<circle cx="48" cy="38.1" r="1.25" fill="#2a3245" opacity=".9"/>' +
      '<circle cx="48" cy="43.2" r="1.25" fill="#2a3245" opacity=".9"/>' +
      '<circle cx="47.6" cy="37.7" r=".4" fill="#ffffff" opacity=".6"/>' +

      /* cozy terracotta knitted scarf: wrapped band + fluttering tail */
      '<path d="M 37 29.8 C 40.4 33.3 55.6 33.5 59 29.6 C 59.8 31.3 60 33.2 59.6 34.8 ' +
        'C 54.8 38.6 41.2 38.6 36.4 34.9 C 36 33.2 36.3 31.3 37 29.8 Z" fill="url(#arcScarf)" stroke="#8d3e26" stroke-width=".5" stroke-linejoin="round"/>' +
      '<g stroke="#f3b89f" stroke-width=".8" stroke-linecap="round" opacity=".5" fill="none">' +
        '<path d="M 42 34.6 L 42.3 37.1"/><path d="M 45.4 35.1 L 45.5 37.9"/><path d="M 48.6 35.2 L 48.6 38.1"/>' +
        '<path d="M 52 35.1 L 51.8 37.9"/><path d="M 55.4 34.6 L 55 37.2"/>' +
      '</g>' +
      '<path d="M 38.2 33.4 C 34 35.8 29.6 38.6 26.2 42.4 C 24.2 44.6 23.4 47.8 25.2 49.6 ' +
        'C 27 50.8 29.2 49.4 30.4 47 C 32.2 43.4 35 40.4 39.2 37.5 Z" fill="url(#arcScarfTail)" stroke="#8d3e26" stroke-width=".5" stroke-linejoin="round"/>' +
      '<g stroke="#b4522f" stroke-width="1" stroke-linecap="round" opacity=".85" fill="none">' +
        '<path d="M 25.4 49.5 L 24.2 52.1"/><path d="M 27 50 L 26.6 52.7"/><path d="M 28.6 49 L 29 51.5"/>' +
      '</g>' +
      '<path d="M 32.2 40.6 C 34.4 38.4 36.4 36.7 38.4 35.4" fill="none" stroke="#f3b89f" stroke-width=".7" opacity=".45" stroke-linecap="round"/>' +

      /* soft snow roll hugging the base of the bottom ball (nestled-in-snow look, blends into the bank front) */
      '<path d="M 28.6 67.4 C 34 65.6 40.4 67.6 48 67.4 C 55.6 67.2 62 65.2 67.4 67.2 C 61 70.9 35 70.9 28.6 67.4 Z" fill="url(#arcLip)"/>' +
      '<path d="M 32.8 66.9 C 38 65.7 44 66.9 48 66.9 C 53 66.8 58 65.5 63.2 66.7" fill="none" stroke="#ffffff" stroke-width=".9" opacity=".78" stroke-linecap="round"/>' +
    '</svg>';

  function snowmanOffset() {
    let offset = 160;
    const composer = document.querySelector('.composer');
    if (!composer) return offset;
    const compRect = composer.getBoundingClientRect();
    const chips = document.querySelectorAll('#attached-sources .attached-chip');
    if (chips.length) {
      let minLeft = Infinity;
      chips.forEach((chip) => {
        const r = chip.getBoundingClientRect();
        if (r.width > 0) minLeft = Math.min(minLeft, r.left);
      });
      if (Number.isFinite(minLeft)) {
        const chipLeftFromRight = compRect.right - minLeft;
        offset = Math.max(offset, chipLeftFromRight + 62);
      }
    }
    return Math.min(offset, Math.max(140, compRect.width - 130));
  }

  function placeSnowman() {
    if (!snowmanEl) return;
    snowmanEl.style.left = 'calc(100% - ' + Math.round(snowmanOffset()) + 'px)';
  }

  /* ---------- eye tracking (fixed snowman) ---------- */
  function applyLook() {
    const tf = 'translate(' + look.x.toFixed(2) + ' ' + look.y.toFixed(2) + ')';
    if (eyeL) eyeL.setAttribute('transform', tf);
    if (eyeR) eyeR.setAttribute('transform', tf);
  }
  function updateLook(clientX, clientY) {
    if (!snowmanEl) return;
    const r = snowmanEl.getBoundingClientRect();
    if (!r.width) return;
    const hx = r.left + r.width * HEAD_CX_FRAC;
    const hy = r.top + r.height * HEAD_CY_FRAC;
    const dx = clientX - hx, dy = clientY - hy;
    const d = Math.sqrt(dx * dx + dy * dy) || 1;
    const mag = Math.min(1, d / 220) * MAX_LOOK;
    lookTarget.x = (dx / d) * mag;
    lookTarget.y = (dy / d) * mag * 0.85;
    if (REDUCED) { look.x = lookTarget.x; look.y = lookTarget.y; applyLook(); }
  }

  function buildSnowman() {
    const composer = document.querySelector('.composer');
    if (!composer || composer.querySelector('.arc-snowman')) return;
    const man = document.createElement('div');
    man.className = 'arc-snow-layer arc-snowman';
    man.setAttribute('aria-hidden', 'true');
    man.innerHTML = SNOWMAN_SVG;
    composer.insertBefore(man, composer.firstChild);
    snowmanEl = man;
    eyeL = man.querySelector('#arcSnowEyeL');
    eyeR = man.querySelector('#arcSnowEyeR');
    placeSnowman();
    if (window.ResizeObserver) {
      let pending = 0;
      const ro = new ResizeObserver(() => {
        if (pending) return;
        pending = requestAnimationFrame(() => { pending = 0; placeSnowman(); });
      });
      ro.observe(composer);
    } else {
      window.addEventListener('resize', placeSnowman);
    }
    const attachedEl = document.getElementById('attached-sources');
    if (attachedEl && window.MutationObserver) {
      let pendingAttached = 0;
      const amo = new MutationObserver(() => {
        if (pendingAttached) return;
        pendingAttached = requestAnimationFrame(() => { pendingAttached = 0; placeSnowman(); });
      });
      amo.observe(attachedEl, { childList: true, subtree: true });
    }
    applyLook();
  }

  // ---------------- public API ----------------
  function setEnabled(next, persist) {
    next = !!next;
    if (persist) {
      try { localStorage.setItem(STORAGE_KEY, next ? '1' : '0'); } catch (e) { /* ignore */ }
    }
    docEl.classList.toggle('arc-snow-off', !next);
    const btn = document.getElementById('snow-toggle-btn');
    if (btn) {
      btn.setAttribute('aria-pressed', next ? 'true' : 'false');
      btn.classList.toggle('active', next);
    }
    if (enabled === next) return;
    enabled = next;
    if (enabled) {
      if (!ensureCanvas()) return;
      bindEvents();
      resetSimulation();
      start();
    } else {
      unbindEvents();
      stop();
    }
  }

  function initScrollFade() {
    document.querySelectorAll('.view').forEach((view) => {
      const sync = () => view.classList.toggle('is-scrolled', view.scrollTop > 2);
      sync();
      view.addEventListener('scroll', sync, { passive: true });
    });
  }

  function init() {
    ensureCanvas();
    buildSnowman();
    initScrollFade();
    installScrollbarDrag();
    docEl.classList.add('arc-snow-off');
    const saved = readEnabled();
    if (saved) setEnabled(true, false);
  }

  window.LeCatSnow = {
    setEnabled(next, persist) { setEnabled(next, persist !== false); },
    isEnabled() { return enabled; },
    state() {
      let maxPile = 0;
      for (let i = 0; i < cols; i += 1) if (smoothPile[i] > maxPile) maxPile = smoothPile[i];
      return {
        enabled: enabled,
        pileMax: Math.round(maxPile * 100) / 100,
        groups: groups.map((g) => g.length),
        balls: balls.length,
        particles: particles.length,
        hand: hand ? { r: Math.round(hand.r * 10) / 10, fromPile: !!hand.fromPile } : null,
        flakes: flakeLayers.reduce((n, l) => n + l.flakes.length, 0),
        time: Math.round(time * 100) / 100,
        hidden: !!document.hidden,
      };
    },
  };
  window.__ARC_SNOW__ = window.LeCatSnow;

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
