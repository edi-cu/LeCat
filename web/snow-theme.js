/* LeCat interactive winter theme
   - natural snowfall inside the app window
   - gradual snow accumulation at the bottom
   - moving the pointer pushes flakes / carves the ground snow
   - drag on empty areas to make a snowball, release to throw it
   - drop/throw snowballs onto each other to build a snowman
   Runs on one canvas with a single requestAnimationFrame loop. */
(function () {
  'use strict';

  const STORAGE_KEY = 'lecat_snow_theme_v2';
  const COL_W = 14;
  const MAX_PILE = 46;
  const MAX_PARTICLES = 220;
  const MAX_GROUPS = 7;
  const REDUCED = !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);

  let enabled = false;
  let canvas = null;
  let ctx = null;
  let hint = null;
  let hintTimer = 0;
  let dpr = 1;
  let W = 0;
  let H = 0;
  let raf = 0;
  let lastTs = 0;
  let time = 0;
  let destroyed = false;

  let cols = 0;
  let pile = [];
  let smoothPile = [];
  let flakes = [];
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

  // ---------------- setup / teardown ----------------
  function ensureCanvas() {
    if (canvas) return true;
    if (!document.body) return false;
    canvas = document.createElement('canvas');
    canvas.id = 'lecat-snow-canvas';
    canvas.setAttribute('aria-hidden', 'true');
    canvas.style.cssText = [
      'position:fixed', 'inset:0', 'width:100vw', 'height:100vh',
      'pointer-events:none', 'z-index:90', 'display:none',
    ].join(';');
    document.body.appendChild(canvas);
    ctx = canvas.getContext('2d');
    ensureHint();
    return true;
  }

  function ensureHint() {
    if (hint) return;
    hint = document.createElement('div');
    hint.id = 'lecat-snow-hint';
    hint.className = 'snow-hint';
    hint.hidden = true;
    hint.textContent = '❄️ موس را حرکت بده تا برف‌ها کنار بروند • روی برف جمع شده در پایین کلیک کن تا گلوله برفی درست شود • بکش و رها کن تا پرتاب شود • گلوله‌ها را روی هم بگذار تا آدم‌برفی بسازی';
    document.body.appendChild(hint);
  }

  function showHint() {
    if (!hint) return;
    hint.hidden = false;
    hint.classList.add('show');
    if (hintTimer) clearTimeout(hintTimer);
    hintTimer = setTimeout(() => {
      if (!hint) return;
      hint.classList.remove('show');
      setTimeout(() => { if (hint && !hint.classList.contains('show')) hint.hidden = true; }, 400);
    }, 9000);
  }

  function hideHint() {
    if (hintTimer) { clearTimeout(hintTimer); hintTimer = 0; }
    if (hint) { hint.classList.remove('show'); hint.hidden = true; }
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
    ensureFlakes();
    for (let i = 0; i < groups.length; i += 1) {
      for (let j = 0; j < groups[i].length; j += 1) {
        const b = groups[i][j];
        b.x = clamp(b.x, b.r + 4, W - b.r - 4);
      }
    }
  }

  function ensureFlakes() {
    const target = REDUCED ? 45 : clamp(Math.round(W / 11), 65, 135);
    while (flakes.length < target) flakes.push(makeFlake(true));
    while (flakes.length > target) flakes.pop();
  }

  function makeFlake(initial) {
    return {
      x: rand(-10, W + 10),
      y: initial ? rand(0, H) : rand(-40, -8),
      r: rand(1.1, 3.1),
      speed: rand(20, 52),
      drift: rand(-9, 9),
      sway: rand(3, 10),
      phase: rand(0, Math.PI * 2),
      swaySpeed: rand(0.7, 1.7),
      alpha: rand(0.45, 0.92),
    };
  }

  function resetSimulation() {
    balls = [];
    groups = [];
    particles = [];
    hand = null;
    firstSnowmanToastShown = false;
    for (let i = 0; i < cols; i += 1) pile[i] = 0;
    for (let i = 0; i < cols; i += 1) smoothPile[i] = 0;
    flakes = [];
    ensureFlakes();
  }

  function start() {
    if (raf || !ensureCanvas()) return;
    ensureCanvas();
    canvas.style.display = 'block';
    resize();
    lastTs = 0;
    raf = requestAnimationFrame(loop);
  }

  function stop() {
    if (raf) { cancelAnimationFrame(raf); raf = 0; }
    hideHint();
    hand = null;
    if (canvas && ctx) {
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      canvas.style.display = 'none';
    }
    flakes = [];
    balls = [];
    groups = [];
    particles = [];
    pointer.inside = false;
  }

  // ---------------- interaction helpers ----------------
  function isInteractiveTarget(target) {
    if (!(target instanceof Element)) return false;
    return !!target.closest('input, textarea, select, button, a, label, summary, [role="button"], [contenteditable="true"], [contenteditable=""], .modal-backdrop, .modal, .voice-stage, .snow-hint, .toast-container');
  }

  function isSnowSafeTarget(target) {
    if (!(target instanceof Element)) return false;
    if (isInteractiveTarget(target)) return false;
    if (target.closest('.panel, .msg-bubble, .card-row, pre, code, .quiz-option, .flashcard, .recommendation-search, .folder-row')) {
      return false;
    }
    return true;
  }

  function groundHeightAt(x) {
    if (!cols) return 0;
    const f = clamp(x / COL_W, 0, cols - 1);
    const i = Math.floor(f);
    const j = Math.min(cols - 1, i + 1);
    const k = f - i;
    return smoothPile[i] * (1 - k) + smoothPile[j] * k;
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
    time += dt;
    const wind = Math.sin(time * 0.35) * 9 + Math.sin(time * 0.11 + 1.3) * 5;

    // Flakes.
    for (let i = 0; i < flakes.length; i += 1) {
      const f = flakes[i];
      f.phase += f.swaySpeed * dt;
      f.x += (f.drift + wind + Math.sin(f.phase) * f.sway) * dt;
      f.y += f.speed * dt;
      if (f.y > H - 3) {
        const c = clamp(Math.round(f.x / COL_W), 0, cols - 1);
        pile[c] = Math.min(MAX_PILE, pile[c] + 0.55 + f.r * 0.22);
        // Wrap to a new flake at the top.
        flakes[i] = makeFlake(false);
      } else if (f.x < -12) {
        f.x = W + 12;
      } else if (f.x > W + 12) {
        f.x = -12;
      }
    }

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
  function drawFlakes() {
    for (let i = 0; i < flakes.length; i += 1) {
      const f = flakes[i];
      ctx.globalAlpha = f.alpha;
      ctx.fillStyle = '#ffffff';
      ctx.beginPath();
      ctx.arc(f.x, f.y, f.r, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.globalAlpha = 1;
  }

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

  function drawGroup(g) {
    if (!g.length) return;
    // Stick arms on completed snowmen (behind the middle ball).
    if (g.length >= 3) {
      const mid = g[1];
      const armLen = mid.r * 1.45;
      ctx.save();
      ctx.strokeStyle = '#7c6a55';
      ctx.lineWidth = Math.max(1.6, mid.r * 0.1);
      ctx.lineCap = 'round';
      ctx.beginPath();
      ctx.moveTo(mid.x - mid.r * 0.75, mid.y - mid.r * 0.15);
      ctx.lineTo(mid.x - mid.r * 0.75 - armLen * 0.8, mid.y - mid.r * 0.45 - armLen * 0.25);
      ctx.moveTo(mid.x - mid.r * 0.75 - armLen * 0.45, mid.y - mid.r * 0.32 - armLen * 0.12);
      ctx.lineTo(mid.x - mid.r * 0.75 - armLen * 0.7, mid.y - mid.r * 0.1);
      ctx.moveTo(mid.x + mid.r * 0.75, mid.y - mid.r * 0.15);
      ctx.lineTo(mid.x + mid.r * 0.75 + armLen * 0.8, mid.y - mid.r * 0.5 - armLen * 0.2);
      ctx.moveTo(mid.x + mid.r * 0.75 + armLen * 0.45, mid.y - mid.r * 0.35 - armLen * 0.1);
      ctx.lineTo(mid.x + mid.r * 0.75 + armLen * 0.7, mid.y - mid.r * 0.12);
      ctx.stroke();
      ctx.restore();
    }

    for (let i = 0; i < g.length; i += 1) {
      const b = g[i];
      const wob = b.wobble ? Math.sin(b.wobble * 18) * b.wobble * 1.2 : 0;
      drawBall({ x: b.x + wob, y: b.y, r: b.r, seed: b.seed || i + 1 }, 1);
    }

    if (g.length >= 3) {
      const mid = g[1];
      const head = g[2];
      // Scarf.
      ctx.save();
      ctx.strokeStyle = '#d9534f';
      ctx.lineWidth = Math.max(2.2, head.r * 0.28);
      ctx.lineCap = 'round';
      ctx.beginPath();
      ctx.arc(head.x, head.y + head.r * 0.74, head.r * 0.62, 0.15 * Math.PI, 0.85 * Math.PI);
      ctx.stroke();
      ctx.beginPath();
      ctx.moveTo(head.x + head.r * 0.55, head.y + head.r * 0.95);
      ctx.lineTo(head.x + head.r * 0.75, head.y + head.r * 1.45);
      ctx.stroke();
      // Buttons.
      ctx.fillStyle = '#2a2a30';
      for (let k = 0; k < 3; k += 1) {
        ctx.beginPath();
        ctx.arc(mid.x, mid.y - mid.r * 0.3 + k * mid.r * 0.36, Math.max(1.2, mid.r * 0.075), 0, Math.PI * 2);
        ctx.fill();
      }
      // Eyes.
      ctx.beginPath();
      ctx.arc(head.x - head.r * 0.3, head.y - head.r * 0.12, Math.max(1.2, head.r * 0.085), 0, Math.PI * 2);
      ctx.arc(head.x + head.r * 0.3, head.y - head.r * 0.12, Math.max(1.2, head.r * 0.085), 0, Math.PI * 2);
      ctx.fill();
      // Carrot nose (pointing right).
      ctx.fillStyle = '#f08a24';
      ctx.beginPath();
      ctx.moveTo(head.x + head.r * 0.05, head.y + head.r * 0.05);
      ctx.lineTo(head.x + head.r * 0.85, head.y + head.r * 0.25);
      ctx.lineTo(head.x + head.r * 0.05, head.y + head.r * 0.32);
      ctx.closePath();
      ctx.fill();
      // Top hat.
      ctx.fillStyle = '#26262d';
      ctx.fillRect(head.x - head.r * 0.52, head.y - head.r * 1.34, head.r * 1.04, head.r * 0.78);
      ctx.fillRect(head.x - head.r * 0.74, head.y - head.r * 0.64, head.r * 1.48, head.r * 0.18);
      ctx.fillStyle = '#d9534f';
      ctx.fillRect(head.x - head.r * 0.52, head.y - head.r * 0.98, head.r * 1.04, head.r * 0.15);
      // Smile (dots of coal).
      ctx.fillStyle = '#2a2a30';
      for (let k = -2; k <= 2; k += 1) {
        ctx.beginPath();
        ctx.arc(head.x + k * head.r * 0.17, head.y + head.r * 0.44 + Math.abs(k) * head.r * 0.05, Math.max(0.8, head.r * 0.045), 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.restore();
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
    drawFlakes();
    drawPile();
    for (let i = 0; i < groups.length; i += 1) drawGroup(groups[i]);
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
      update(dt);
      draw();
    }
    raf = requestAnimationFrame(loop);
  }

  // ---------------- public API ----------------
  function setEnabled(next, persist) {
    next = !!next;
    if (persist) {
      try { localStorage.setItem(STORAGE_KEY, next ? '1' : '0'); } catch (e) { /* ignore */ }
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
      hideHint();
    }
  }

  function init() {
    ensureCanvas();
    if (hint) hint.hidden = true;
    const saved = readEnabled();
    if (saved) setEnabled(true, false);
  }

  window.LeCatSnow = {
    setEnabled(next, persist) { setEnabled(next, persist !== false); },
    isEnabled() { return enabled; },
    showHint() { if (enabled) showHint(); },
  };

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
