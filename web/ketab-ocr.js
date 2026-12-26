/* LeCat offline Persian OCR (Ketab OCR models running in a Web Worker via ONNX Runtime Web).
   Exposes window.LeCatOCR:
     LeCatOCR.recognize(blob) -> Promise<{text, confidence, lines}>
     LeCatOCR.onStatus = (text) => {}
     LeCatOCR.release()       -> terminate worker and free RAM
*/
(function () {
  const MAX_SIDE = 2200;
  let worker = null;
  let seq = 0;
  let idleTimer = null;
  const pending = new Map();
  let statusHandler = null;

  function emitStatus(text) {
    try { if (typeof api.onStatus === 'function') api.onStatus(String(text || '')); } catch (e) { /* ignore */ }
    if (typeof statusHandler === 'function') {
      try { statusHandler(String(text || '')); } catch (e) { /* ignore */ }
    }
  }

  function ensureWorker() {
    if (worker) return worker;
    worker = new Worker('/ketab/ocr-worker.js');
    worker.onmessage = (ev) => {
      const msg = ev.data || {};
      if (msg.type === 'status') {
        emitStatus(msg.text || '');
        return;
      }
      const item = pending.get(msg.id);
      if (!item) return;
      pending.delete(msg.id);
      if (msg.type === 'result') item.resolve({ text: msg.text || '', confidence: Number(msg.confidence) || 0, lines: Number(msg.lines) || 0, debug: msg.debug || null });
      else if (msg.type === 'error') item.reject(new Error(msg.error || 'خطا در OCR محلی'));
    };
    worker.onerror = (ev) => {
      const err = new Error((ev && ev.message) || 'خطای موتور OCR محلی');
      pending.forEach((item) => item.reject(err));
      pending.clear();
      try { worker.terminate(); } catch (e) { /* ignore */ }
      worker = null;
    };
    return worker;
  }

  function scheduleRelease() {
    if (idleTimer) clearTimeout(idleTimer);
    idleTimer = setTimeout(() => {
      idleTimer = null;
      if (!pending.size) api.release();
    }, 45000);
  }

  function canvasToRgba(bitmap) {
    const w0 = bitmap.width || 0, h0 = bitmap.height || 0;
    if (!w0 || !h0) throw new Error('تصویر صفحه نامعتبر است.');
    const ratio = Math.min(1, MAX_SIDE / Math.max(w0, h0));
    const w = Math.max(1, Math.round(w0 * ratio));
    const h = Math.max(1, Math.round(h0 * ratio));
    let canvas, ctx;
    if (typeof OffscreenCanvas !== 'undefined') {
      canvas = new OffscreenCanvas(w, h);
      ctx = canvas.getContext('2d', { willReadFrequently: true });
    } else {
      canvas = document.createElement('canvas');
      canvas.width = w;
      canvas.height = h;
      ctx = canvas.getContext('2d', { willReadFrequently: true });
    }
    ctx.fillStyle = '#ffffff';
    ctx.fillRect(0, 0, w, h);
    ctx.drawImage(bitmap, 0, 0, w, h);
    const imageData = ctx.getImageData(0, 0, w, h);
    return { width: w, height: h, rgba: imageData.data };
  }

  async function recognize(blob) {
    if (idleTimer) { clearTimeout(idleTimer); idleTimer = null; }
    let bitmap;
    try {
      bitmap = await createImageBitmap(blob);
    } catch (err) {
      throw new Error('خواندن تصویر صفحه برای OCR ناموفق بود.');
    }
    let prepared;
    try {
      prepared = canvasToRgba(bitmap);
    } finally {
      try { bitmap.close(); } catch (e) { /* ignore */ }
    }
    const w = ensureWorker();
    const id = ++seq;
    const buffer = prepared.rgba.buffer.slice(prepared.rgba.byteOffset, prepared.rgba.byteOffset + prepared.rgba.byteLength);
    return new Promise((resolve, reject) => {
      pending.set(id, { resolve, reject });
      w.postMessage({ type: 'recognize', id, width: prepared.width, height: prepared.height, rgba: buffer }, [buffer]);
    }).finally(() => scheduleRelease());
  }

  const api = {
    recognize,
    onStatus: null,
    release() {
      if (idleTimer) { clearTimeout(idleTimer); idleTimer = null; }
      if (!worker) return;
      try { worker.postMessage({ type: 'release' }); } catch (e) { /* ignore */ }
      try { worker.terminate(); } catch (e) { /* ignore */ }
      worker = null;
      pending.forEach((item) => item.reject(new Error('OCR لغو شد.')));
      pending.clear();
    },
    get busy() { return pending.size > 0; },
  };
  window.LeCatOCR = api;
})();
