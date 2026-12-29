/* LeCat — TinyASR (offline Persian speech-to-text) client.
   Runs the TinyASR WebAssembly engine in a worker (assets in /tinyasr/) and
   transcribes 16 kHz mono Float32 audio with the downloaded Persian model. */
(function () {
  'use strict';
  const BASE = '/tinyasr/';
  const MODEL_URL = '/api/voice/stt/model';
  const MODEL_FILE = 'fa.tzf';
  const LANG = 'fa';

  let worker = null;
  let workerPromise = null;
  let modelPromise = null;
  let modelLoaded = false;
  let fileJob = null;
  const waiters = new Set();

  function fetchBuf(url) {
    return fetch(url, { cache: 'no-store' }).then((r) => {
      if (!r.ok) throw new Error('tinyasr asset ' + url + ': ' + r.status);
      return r.arrayBuffer();
    });
  }

  function pick(name) {
    return fetchBuf(BASE + name + '-relaxed.wasm')
      .catch(() => null)
      .then((b) => (b && WebAssembly.validate(b) ? b : fetchBuf(BASE + name + '.wasm')));
  }

  function waitFor(pred) {
    return new Promise((resolve) => {
      const entry = { pred, resolve };
      waiters.add(entry);
    });
  }

  function settleWaiters(m) {
    for (const entry of Array.from(waiters)) {
      if (entry.pred(m)) {
        waiters.delete(entry);
        entry.resolve(m);
      }
    }
  }

  function wordsToText(words) {
    let out = '';
    for (let i = 0; i < words.length; i += 1) {
      const w = words[i];
      const t = String(w.text || '');
      if (t === '\n' || t === '\n\n') {
        out += ' ';
        continue;
      }
      if (i && !w.join) out += ' ';
      out += t;
    }
    return out.replace(/\s+/g, ' ').trim();
  }

  function onMessage(ev) {
    const m = ev.data;
    if (m.type === 'events') {
      if (fileJob) {
        for (const e of m.ev) {
          if (e.type === 'commit') fileJob.words.push(...e.words);
          else if (e.type === 'replace') {
            fileJob.words.length = 0;
            fileJob.words.push(...e.words);
          }
        }
      }
    } else if (m.type === 'filedone') {
      const job = fileJob;
      fileJob = null;
      if (job) job.resolve(wordsToText(job.words));
    } else if (m.type === 'error') {
      const job = fileJob;
      fileJob = null;
      if (job) job.reject(new Error(m.text || 'tinyasr error'));
    }
    settleWaiters(m);
  }

  function onWorkerError() {
    const job = fileJob;
    fileJob = null;
    if (job) job.reject(new Error('tinyasr worker error'));
    reset();
  }

  function reset() {
    if (worker) {
      try { worker.terminate(); } catch (e) { /* ignore */ }
    }
    worker = null;
    workerPromise = null;
    modelPromise = null;
    modelLoaded = false;
    settleWaiters({ type: 'error', text: 'tinyasr released' });
  }

  function ensureWorker() {
    if (worker) return Promise.resolve(worker);
    if (workerPromise) return workerPromise;
    workerPromise = (async () => {
      const threads = (typeof SharedArrayBuffer === 'function' && self.crossOriginIsolated)
        ? Math.min(4, navigator.hardwareConcurrency || 1)
        : 1;
      const [wasm, mt, vad, para, helperBuf] = await Promise.all([
        pick('tinyasr'),
        threads > 1 ? pick('tinyasr-mt').catch(() => null) : Promise.resolve(null),
        fetchBuf(BASE + 'vad.bin'),
        fetchBuf(BASE + 'para.bin').catch(() => null),
        fetchBuf(BASE + 'helper.js'),
      ]);
      const helper = new TextDecoder().decode(helperBuf);
      const w = new Worker(BASE + 'worker.js');
      w.onmessage = onMessage;
      w.onerror = onWorkerError;
      worker = w;
      const ready = waitFor((m) => m.type === 'ready' || m.type === 'error');
      w.postMessage(
        { type: 'init', wasm, vad, para, mt, threads, helper },
        [wasm, vad].concat(para ? [para] : []).concat(mt ? [mt] : []),
      );
      const m = await ready;
      if (m.type === 'error') throw new Error(m.text || 'tinyasr init failed');
      return w;
    })().catch((err) => {
      workerPromise = null;
      reset();
      throw err;
    });
    return workerPromise;
  }

  function ensureModel() {
    if (modelLoaded && worker) return Promise.resolve();
    if (modelPromise) return modelPromise;
    modelPromise = (async () => {
      const w = await ensureWorker();
      const buf = await fetchBuf(MODEL_URL);
      const loaded = waitFor((m) => m.type === 'loaded' || m.type === 'error');
      w.postMessage({ type: 'model', file: MODEL_FILE, buf }, [buf]);
      const m = await loaded;
      if (m.type === 'error') throw new Error(m.text || 'tinyasr model load failed');
      modelLoaded = true;
    })().catch((err) => {
      modelPromise = null;
      throw err;
    });
    return modelPromise;
  }

  async function resampleTo16k(samples, rate) {
    if (!samples || !samples.length) return new Float32Array(0);
    if (!rate || rate === 16000) return samples.slice();
    try {
      const OfflineCtx = window.OfflineAudioContext || window.webkitOfflineAudioContext;
      if (OfflineCtx) {
        const frames = Math.max(1, Math.round((samples.length * 16000) / rate));
        const ctx = new OfflineCtx(1, frames, 16000);
        const buffer = ctx.createBuffer(1, samples.length, rate);
        buffer.getChannelData(0).set(samples);
        const src = ctx.createBufferSource();
        src.buffer = buffer;
        src.connect(ctx.destination);
        src.start();
        const rendered = await ctx.startRendering();
        return rendered.getChannelData(0).slice();
      }
    } catch (e) { /* fall back to linear resampling */ }
    const ratio = rate / 16000;
    const outLen = Math.max(1, Math.round(samples.length / ratio));
    const out = new Float32Array(outLen);
    for (let i = 0; i < outLen; i += 1) {
      const pos = i * ratio;
      const i0 = Math.min(samples.length - 1, Math.floor(pos));
      const i1 = Math.min(samples.length - 1, i0 + 1);
      const frac = pos - i0;
      out[i] = samples[i0] * (1 - frac) + samples[i1] * frac;
    }
    return out;
  }

  async function transcribe(samples, sampleRate) {
    await ensureModel();
    if (!worker) throw new Error('tinyasr worker is not ready');
    const pcm = await resampleTo16k(samples, sampleRate || 48000);
    if (!pcm.length) return '';
    const result = new Promise((resolve, reject) => {
      fileJob = { words: [], resolve, reject };
    });
    worker.postMessage({ type: 'file', file: MODEL_FILE, x: pcm, lang: LANG }, [pcm.buffer]);
    return result;
  }

  function prepare() {
    return ensureModel().catch(() => {});
  }

  function release() {
    reset();
  }

  window.LeCatTinyASR = {
    prepare,
    transcribe,
    release,
    isLoaded() { return modelLoaded; },
  };
})();
