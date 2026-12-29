/* LeCat voice mascot
   const cat = LeCatVoice.create(element);
   cat.setState('idle' | 'listening' | 'thinking' | 'speaking');
   cat.setLevel(0..1);          // loudness, optional
   cat.listenTo(micStream);     // MediaStream
   cat.speakFrom(audioElement); // TTS <audio>                                  */
(function () {
  const K = '#1b1b1d';
  const SVG = `<svg class="lc" viewBox="0 0 1024 1024" role="img" aria-label="LeCat">
  <circle class="lc-ring r2" cx="512" cy="512" r="470"/><circle class="lc-ring r1" cx="512" cy="512" r="470"/>
  <circle cx="512" cy="512" r="470" fill="#fff"/>
  <g class="lc-cat">
    <path class="tail" fill="none" stroke="${K}" stroke-width="48" stroke-linecap="round"/>
    <path class="body" fill="${K}"/>
    <g class="winter scarf" style="display:none">
      <path fill="#d8343c" d="M216 632Q505 704 815 622L836 694Q505 784 212 704Z"/>
      <path fill="none" stroke="#fff" stroke-width="12" stroke-dasharray="26 22" d="M218 668Q505 742 826 659"/>
      <path fill="#b9252e" d="M286 694L370 712L350 822L268 804Z"/><path stroke="#fff" stroke-width="12" d="M276 772L356 790"/>
    </g>
    <g class="lc-face">
      <clipPath id="lc-eye"><path class="white"/></clipPath><path class="sclera" fill="#fff"/>
      <g clip-path="url(#lc-eye)"><g class="pupil"><circle cx="365" cy="0" r="41" fill="${K}"/><circle cx="655" cy="0" r="41" fill="${K}"/></g></g>
      <path class="shut" fill="none" stroke="#fff" stroke-width="13" stroke-linecap="round" d="M262 500Q336 526 410 500M590 500Q664 526 738 500"/>
      <g class="glasses" fill="none" stroke="#fff" stroke-width="23"><circle cx="335" cy="452" r="126.5"/><circle cx="665" cy="452" r="126.5"/><path d="M460 446Q500 428 540 446"/></g>
      <g class="winter hat" style="display:none">
        <path fill="#d8343c" d="M352 262C380 130 470 52 570 62C668 72 720 130 748 214L690 232C668 178 640 160 606 156C640 184 652 222 658 262Z"/>
        <rect x="328" y="236" width="354" height="66" rx="33" fill="#fff" stroke="#d9dee8" stroke-width="5"/>
        <g class="pom"><circle cx="724" cy="236" r="44" fill="#fff" stroke="#d9dee8" stroke-width="5"/></g>
      </g>
    </g>
  </g>
  <g class="lc-hand">
    <g transform="translate(512 855) rotate(-41)" stroke="${K}" stroke-width="15" stroke-linejoin="round">
      <path fill="#fff" d="M0 0L76-40V40Z"/><path fill="#ffb400" d="M76-40H390V40H76Z"/><path d="M76 0H390" fill="none"/>
      <path fill="#fff" d="M390-40H424V40H390Z"/><path fill="#ff8aa1" d="M424-40H466Q490-40 490-16V16Q490 40 466 40H424Z"/>
    </g>
    <path fill="${K}" d="M600 790C590 715 670 700 722 735L815 800L790 845H645C612 842 600 818 600 790Z"/>
    <path fill="none" stroke="#fff" stroke-width="14" stroke-linecap="round" d="M766 758C700 712 610 710 600 775C595 812 615 832 646 835"/>
  </g>
  <path fill="${K}" d="M180 856H470Q500 860 512 882Q528 860 560 856H846L868 900Q892 906 872 920H562Q545 944 512 944Q482 944 464 920H150Q132 908 156 900Z"/>
  <path fill="#fff" d="M190 866H462Q495 870 512 896Q532 868 566 866H838L856 900H552Q534 920 512 920Q492 920 474 900H170Z"/>
</svg>`;
  const CSS = `.lc{width:100%;display:block;overflow:visible}.lc-ring{fill:#ffb400;transform-origin:512px 512px}`;
  let ctx; const sources = new WeakMap();
  const rnd = (a, b) => a + Math.random() * (b - a);
  // damped spring: overshoot and settle, never a linear slide
  const spring = (k, d, x = 0) => ({ x, v: 0, to(t, dt) { this.v += ((t - this.x) * k - this.v * d) * dt; return this.x += this.v * dt; } });
  function create(el) {
    if (!document.getElementById('lc-css')) {
      const s = document.createElement('style'); s.id = 'lc-css'; s.textContent = CSS; document.head.appendChild(s);
    }
    const id = 'lc-eye' + Math.random().toString(36).slice(2);
    el.innerHTML = SVG.replaceAll('lc-eye', id);
    const svg = el.querySelector('svg'), q = c => svg.querySelector('.' + c);
    const [cat, face, glasses, white, pupil, sclera, shut, body, tail, hand, r1, r2] =
      ['lc-cat','lc-face','glasses','white','pupil','sclera','shut','body','tail','lc-hand','r1','r2'].map(q);
    const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;
    let state = 'idle', level = 0, slow = 0, soft = 0, raf = 0, last = performance.now(), t = 0;
    let blink = 0, nextBlink = 2, nextGaze = 1, gaze = [0, 0], pointer = null, nextTwitch = 3, since = 0;
    const tilt = spring(60, 9), headY = spring(170, 11), lensY = spring(220, 9), squash = spring(190, 10),
      gx = spring(420, 32), gy = spring(420, 32), wide = spring(90, 14), eL = spring(300, 9), eR = spring(300, 9),
      hx = spring(200, 20), hy = spring(200, 20), swish = spring(20, 6);
    function frame(now) {
      const dt = Math.min(.032, (now - last) / 1000); last = now; t += dt; since += dt;
      soft += (level - soft) * Math.min(1, dt * 11); slow += (level - slow) * Math.min(1, dt * 3);
      const listen = state === 'listening', think = state === 'thinking', talk = state === 'speaking';
      // blinks: irregular, sometimes double
      if ((nextBlink -= dt) < 0) { blink = .24; nextBlink = Math.random() < .15 ? .3 : rnd(2, 5.5); }
      blink = Math.max(0, blink - dt);
      const bp = 1 - blink / .24, close = !blink ? 0 : bp < .35 ? Math.sin(bp / .35 * Math.PI / 2) : (1 + Math.cos((bp - .35) / .65 * Math.PI)) / 2;
      // eyes jump, then hold (real saccades)
      if ((nextGaze -= dt) < 0) { gaze = Math.random() < .45 ? [0, 0] : [rnd(-24, 24), rnd(-4, 12)]; nextGaze = rnd(.7, 2.6); }
      // ear twitch
      if ((nextTwitch -= dt) < 0) { (Math.random() < .5 ? eL : eR).v += rnd(90, 160); nextTwitch = rnd(2.5, 7); }
      let look = pointer || gaze, lean = gaze[0] * .06, down = 0, open = 0, px = 0, py = 0, ears = 0;
      if (listen) { look = pointer || [gaze[0] * .3, 4]; lean = -5 - soft * 2; open = 1; ears = -5; }
      if (talk) { look = pointer || [gaze[0] * .5, 0]; lean = Math.sin(t * 1.7) * 3 * slow; open = slow * .8; down = -soft * 14;
        if (level - slow > .18 && since > .28) { headY.v += 170; squash.v -= .25; since = 0; } } // nod on stressed syllables
      if (think) {
        const c = t % 4.2;
        if (c < 2.7) { // write a line, stroke by stroke
          const p = c / 2.7; px = -90 + p * 100 + Math.sin(t * 14) * 7; py = Math.sin(t * 19) * 4 + 6;
          look = [px * .25 + 6, 22]; lean = 3; down = 16; open = -.3;
        } else { look = [-22, -10]; lean = -6; open = .5; py = -28; px = 8; } // pause and ponder
      }
      const breath = calm ? 0 : Math.sin(t * 1.55);
      const y = headY.to(down, dt), sq = squash.to(0, dt), w = wide.to(open, dt);
      cat.setAttribute('transform', `translate(512 862) scale(${1 - sq * .5 - breath * .006} ${1 + sq + breath * .012}) translate(-512 -862)`);
      face.setAttribute('transform', `translate(0 ${y + breath * 3}) rotate(${tilt.to(lean, dt)} 497 455)`);
      const top = 440 + close * 66 - w * 20, b = top + (528 - top) / .75;
      const d = [251, 573].map(x => `M${x} ${top + 6}q0-6 6-6h164q6 0 6 6C${x + 172} ${b} ${x + 4} ${b} ${x} ${top + 6}Z`).join('');
      white.setAttribute('d', d); sclera.setAttribute('d', d);
      // the pupil sits under the lid and is clipped by the eye, so it never floats loose
      pupil.setAttribute('transform', `translate(${gx.to(look[0] * .75, dt)} ${440 - w * 8 + gy.to(look[1], dt) * .6})`);
      shut.style.opacity = close ** 6;
      const ear = (x, y, px, py, deg) => { const r = deg * Math.PI / 180, c = Math.cos(r), n = Math.sin(r); return [px + (x - px) * c - (y - py) * n, py + (x - px) * n + (y - py) * c]; };
      const [lx, ly] = ear(236, 112, 325, 275, -eL.to(ears, dt)), [rx, ry] = ear(770, 112, 680, 275, eR.to(ears, dt));
      body.setAttribute('d', `M218 862V330C218 250 ${lx - 18} ${ly + 70} ${lx - 8} ${ly + 8}Q${lx} ${ly - 8} ${lx + 16} ${ly + 6}L432 246Q503 236 574 246L${rx - 16} ${ry + 6}Q${rx} ${ry - 8} ${rx + 8} ${ry + 8}C${rx + 18} ${ry + 70} 788 250 788 330V560Q852 700 845 795Q842 862 800 862Z`);
      // tail: a travelling wave, faster when engaged
      const a = swish.to(talk ? 1.4 : think ? 1 : listen ? .4 : .8, dt), ph = t * (think ? 2.6 : 1.5);
      tail.setAttribute('d', `M800 830C${930 + Math.sin(ph) * 20 * a} 850 ${955 + Math.sin(ph - .8) * 40 * a} 720 ${895 + Math.sin(ph - 1.7) * 60 * a} ${625 - Math.cos(ph - 1.7) * 25 * a}`);
      hand.setAttribute('transform', `translate(${hx.to(px, dt)} ${hy.to(py, dt)})`);
      const ring = listen || talk;
      [[r1, .14, .5], [r2, .3, .22]].forEach(([c, g, o]) => {
        const v = c === r1 ? soft : slow;
        c.style.transform = `scale(${1.02 + v * g})`; c.style.opacity = ring ? o * (.4 + v) : 0; c.style.fill = talk ? '#ff8aa1' : '#ffb400';
      });
      raf = requestAnimationFrame(frame);
    }
    raf = requestAnimationFrame(frame);
    let meterId = 0;
    const api = {
      setState(s) { state = s; if (s === 'idle' || s === 'thinking') api.stop(); if (s === 'listening') { eL.v += 130; eR.v += 130; headY.v -= 120; } },
      setLevel(v) { level = Math.max(0, Math.min(1, v)); },
      lookAt(x, y) { pointer = x == null ? null : [x * 26, y * 16]; }, // -1..1
      stop() { cancelAnimationFrame(meterId); level = 0; },
      destroy() { api.stop(); cancelAnimationFrame(raf); el.innerHTML = ''; },
      listenTo(stream) { audio(); api.setState('listening'); meter(ctx.createMediaStreamSource(stream)); },
      speakFrom(media) {
        audio();
        if (!sources.has(media)) { const n = ctx.createMediaElementSource(media); n.connect(ctx.destination); sources.set(media, n); }
        api.setState('speaking'); meter(sources.get(media));
      }
    };
    function audio() { ctx = ctx || new AudioContext(); ctx.resume(); }
    function meter(node) {
      api.stop();
      const an = ctx.createAnalyser(); an.fftSize = 512; node.connect(an);
      const data = new Uint8Array(an.fftSize);
      (function tick() {
        an.getByteTimeDomainData(data);
        let sum = 0; for (const x of data) sum += ((x - 128) / 128) ** 2;
        api.setLevel(Math.sqrt(sum / data.length) * 4); meterId = requestAnimationFrame(tick);
      })();
    }
    // winter outfit follows the app's snow theme
    const pom = q('pom'), outfit = svg.querySelectorAll('.winter');
    const pomY = spring(60, 4);
    let winter = false, forced = null;
    function snowThemeOn() {
      try {
        const ctl = window.LeCatSnow || window.__ARC_SNOW__;
        if (ctl && typeof ctl.isEnabled === 'function') return !!ctl.isEnabled();
      } catch (e) { /* ignore */ }
      try { return localStorage.getItem('lecat_snow_theme_v2') === '1'; } catch (e) { return false; }
    }
    function syncWinter() {
      let on = forced;
      if (on === null) on = snowThemeOn();
      if (on !== winter) { winter = on; outfit.forEach((g) => { g.style.display = on ? '' : 'none'; }); }
      if (!svg.isConnected) return;
      if (winter) pom.setAttribute('transform', `translate(0 ${pomY.to(headY.x * 1.4 + Math.sin(t * 2) * 6, .03)})`);
      requestAnimationFrame(syncWinter);
    }
    api.setWinter = (v) => { forced = v; };
    requestAnimationFrame(syncWinter);
    return api;
  }
  window.LeCatVoice = { create };
})();
