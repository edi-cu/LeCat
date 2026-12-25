/* LeCat animated mouse cursor themes (Kitty and KleinCat packs).
   A tiny 64x64 canvas follows the pointer with CSS transforms; the OS cursor is
   hidden only while the pointer is inside the app window. Each pack maps cursor
   roles (normal / pointer / text / busy / disabled / away) to an animation. */
(function () {
  'use strict';

  const STORAGE_KEY = 'lecat_cursor_pack';
  const DEFAULT_PACK = 'kitty';
  const PACKS = window.LeCatCursorPacks || {};
  const FINE_POINTER = !!(window.matchMedia && window.matchMedia('(any-pointer: fine)').matches);
  const IDLE_MS = 7000;

  let packId = DEFAULT_PACK;
  try {
    const saved = localStorage.getItem(STORAGE_KEY);
    if (saved === 'off' || (saved && PACKS[saved])) packId = saved;
    else if (!PACKS[DEFAULT_PACK]) packId = Object.keys(PACKS)[0] || 'off';
  } catch (e) {
    if (!PACKS[DEFAULT_PACK]) packId = Object.keys(PACKS)[0] || 'off';
  }

  let enabled = packId !== 'off' && !!PACKS[packId];
  let active = false;
  let canvas = null;
  let ctx = null;
  let dpr = 1;
  let raf = 0;
  let role = 'normal';
  let animStart = 0;
  let lastFrameKey = '';
  let lastMoveTs = 0;
  let listenersOn = false;
  const pointer = { x: 0, y: 0, inside: false };
  const packImages = {};

  function readEnabled() {
    return packId !== 'off' && !!PACKS[packId];
  }

  function loadPack(id) {
    const pack = PACKS[id];
    if (!pack || packImages[id]) return;
    const cache = {};
    Object.keys(pack.anims || {}).forEach((key) => {
      const anim = pack.anims[key];
      (anim.frames || []).forEach((src) => {
        if (cache[src]) return;
        const img = new Image();
        img.onload = () => { lastFrameKey = ''; };
        img.src = src;
        cache[src] = img;
      });
    });
    packImages[id] = cache;
  }

  function currentAnim() {
    const pack = PACKS[packId];
    if (!pack) return null;
    const animName = (pack.roles && pack.roles[role]) || (pack.roles && pack.roles.normal);
    return (pack.anims && pack.anims[animName]) || null;
  }

  function ensureCanvas() {
    if (canvas) return true;
    if (!document.body) return false;
    canvas = document.createElement('canvas');
    canvas.id = 'lecat-cursor-canvas';
    canvas.setAttribute('aria-hidden', 'true');
    canvas.style.cssText = [
      'position:fixed', 'left:0', 'top:0', 'pointer-events:none',
      'z-index:2147483000', 'display:none', 'image-rendering:pixelated',
      'will-change:transform',
    ].join(';');
    document.body.appendChild(canvas);
    ctx = canvas.getContext('2d');
    updateCanvasSize();
    return true;
  }

  function updateCanvasSize() {
    if (!canvas) return;
    const pack = PACKS[packId];
    const size = (pack && pack.size && pack.size[0]) || 64;
    dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.style.width = size + 'px';
    canvas.style.height = size + 'px';
    canvas.width = Math.max(1, Math.round(size * dpr));
    canvas.height = Math.max(1, Math.round(size * dpr));
    lastFrameKey = '';
  }

  function roleFor(target) {
    if (!target || !(target instanceof Element)) return 'normal';
    if (target.closest('[aria-busy="true"], .voice-orb[data-state="thinking"]')) return 'busy';
    if (target.closest('button:disabled, input:disabled, select:disabled, textarea:disabled, [aria-disabled="true"]')) return 'disabled';
    if (target.closest('textarea, input:not([type]), input[type="text"], input[type="search"], input[type="password"], input[type="email"], input[type="url"], input[type="number"], input[type="time"], input[type="date"], [contenteditable="true"], [contenteditable=""]')) {
      return 'text';
    }
    if (target.closest('a[href]')) return 'link';
    if (target.closest('button, select, label, summary, [role="button"], .nav-item, .suggestion, .source-card, .history-row.clickable, .format-card, .rating, .chip-btn, .subtab, .theme-switch, input[type="checkbox"], input[type="radio"], input[type="range"]')) {
      return 'pointer';
    }
    return 'normal';
  }

  function setRole(next) {
    const pack = PACKS[packId];
    const safe = (pack && pack.roles && pack.roles[next]) ? next : 'normal';
    if (safe === role) return;
    role = safe;
    animStart = performance.now();
    lastFrameKey = '';
  }

  function currentFrame(now) {
    const anim = currentAnim();
    if (!anim || !anim.frames || !anim.frames.length) return null;
    const delay = Math.max(30, Number(anim.delay) || 100);
    const idx = Math.floor((now - animStart) / delay) % anim.frames.length;
    return { anim, src: anim.frames[idx], idx };
  }

  function positionCanvas(anim) {
    if (!canvas) return;
    const pack = PACKS[packId];
    const size = (pack && pack.size && pack.size[0]) || 64;
    const hot = (anim && anim.hot) || [0, 0];
    const hs = (anim && anim.size && anim.size[0]) || size;
    const k = size / (hs || size);
    canvas.style.transform = `translate3d(${Math.round(pointer.x - hot[0] * k)}px, ${Math.round(pointer.y - hot[1] * k)}px, 0)`;
  }

  function setActive(next) {
    if (!enabled || !FINE_POINTER) next = false;
    if (active === next) return;
    active = next;
    const root = document.documentElement;
    if (active) {
      if (!ensureCanvas()) { active = false; return; }
      loadPack(packId);
      canvas.style.display = 'block';
      root.classList.add('custom-cursor-live');
      animStart = performance.now();
      lastFrameKey = '';
      positionCanvas(currentAnim());
      if (!raf) raf = requestAnimationFrame(loop);
    } else {
      root.classList.remove('custom-cursor-live');
      if (canvas) {
        ctx.setTransform(1, 0, 0, 1, 0, 0);
        ctx.clearRect(0, 0, canvas.width, canvas.height);
        canvas.style.display = 'none';
      }
      if (raf) {
        cancelAnimationFrame(raf);
        raf = 0;
      }
      lastFrameKey = '';
    }
  }

  function loop(now) {
    raf = 0;
    if (!active || !enabled) return;
    if (lastMoveTs && now - lastMoveTs > IDLE_MS && role !== 'away') setRole('away');
    const frame = currentFrame(now);
    if (frame) {
      positionCanvas(frame.anim);
      const key = `${role}|${frame.idx}|${packId}`;
      if (key !== lastFrameKey) {
        lastFrameKey = key;
        const pack = PACKS[packId];
        const size = (pack && pack.size && pack.size[0]) || 64;
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        ctx.clearRect(0, 0, size, size);
        ctx.imageSmoothingEnabled = false;
        const img = packImages[packId] && packImages[packId][frame.src];
        if (img && img.complete && img.naturalWidth) {
          ctx.drawImage(img, 0, 0, size, size);
        }
      }
    }
    raf = requestAnimationFrame(loop);
  }

  function updatePointer(e) {
    if (e.pointerType === 'touch') return;
    const now = performance.now();
    pointer.x = e.clientX;
    pointer.y = e.clientY;
    pointer.inside = true;
    lastMoveTs = now;
    setRole(roleFor(e.target));
    if (!active && enabled) setActive(true);
    else positionCanvas(currentAnim());
  }

  function onPointerMove(e) { updatePointer(e); }
  function onPointerDown(e) {
    if (e.pointerType === 'touch') return;
    updatePointer(e);
  }
  function onLeave() {
    pointer.inside = false;
    setActive(false);
  }
  function onBlur() {
    pointer.inside = false;
    setActive(false);
  }
  function onResize() {
    if (!active) return;
    updateCanvasSize();
    positionCanvas(currentAnim());
  }

  function addListeners() {
    if (listenersOn) return;
    listenersOn = true;
    window.addEventListener('pointermove', onPointerMove, { passive: true });
    window.addEventListener('pointerdown', onPointerDown, { passive: true });
    document.documentElement.addEventListener('pointerleave', onLeave, { passive: true });
    window.addEventListener('blur', onBlur);
    window.addEventListener('resize', onResize, { passive: true });
  }

  function removeListeners() {
    if (!listenersOn) return;
    listenersOn = false;
    window.removeEventListener('pointermove', onPointerMove);
    window.removeEventListener('pointerdown', onPointerDown);
    document.documentElement.removeEventListener('pointerleave', onLeave);
    window.removeEventListener('blur', onBlur);
    window.removeEventListener('resize', onResize);
  }

  function applyEnabledState() {
    enabled = readEnabled();
    if (!FINE_POINTER) return;
    if (enabled) {
      loadPack(packId);
      addListeners();
      updateCanvasSize();
      if (pointer.inside) setActive(true);
    } else {
      setActive(false);
      removeListeners();
    }
  }

  function setPack(next, persist) {
    next = String(next || 'off');
    if (next !== 'off' && !PACKS[next]) next = 'off';
    if (persist !== false) {
      try { localStorage.setItem(STORAGE_KEY, next); } catch (e) { /* ignore */ }
    }
    if (next === packId) return;
    setActive(false);
    packId = next;
    role = 'normal';
    applyEnabledState();
    if (enabled && pointer.inside) setActive(true);
  }

  function init() {
    enabled = readEnabled();
    if (!FINE_POINTER) return;
    if (enabled) {
      loadPack(packId);
      addListeners();
    }
  }

  window.LeCatCursor = {
    getPack() { return packId; },
    getAvailable() { return Object.keys(PACKS); },
    setPack,
    isEnabled() { return enabled; },
  };

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
