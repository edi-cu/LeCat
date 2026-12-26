// LeCat local Persian OCR worker
// Ketab OCR reader (v10) + PP-OCRv5 text-line detector, running offline via ONNX Runtime Web.
// Models: iw4p/ketab-ocr (Apache-2.0) — https://huggingface.co/iw4p/ketab-ocr
// This worker receives page pixels from the page, finds text lines, reads them and returns logical-order text.

const ORT_BASE = "/tinyava/ort/";
importScripts(ORT_BASE + "ort.wasm.min.js");
ort.env.wasm.wasmPaths = ORT_BASE;
const CAN_THREAD = typeof SharedArrayBuffer !== "undefined" && self.crossOriginIsolated === true;
const THREADS = CAN_THREAD ? Math.max(1, Math.min(4, (self.navigator && self.navigator.hardwareConcurrency) || 2)) : 1;
ort.env.wasm.numThreads = THREADS;

const MODEL_BASE = "/ketab/";
const LINE_HEIGHT = 48;
const DET_LONG_SIDE = 960;
const DET_THRESHOLD = 0.3;
const DET_ROW_FRACTION = 0.003;
const MAX_LINE_WIDTH = 1600;
const PAD_RIGHT = 16;
const REC_BATCH = 10;

let detSession = null;
let recSession = null;
let detInputName = "x";
let alphabet = null;
let loadPromise = null;
let lastDebug = {};

function postStatus(text) {
  postMessage({ type: "status", text });
}

async function fetchBytes(url) {
  const resp = await fetch(url);
  if (!resp.ok) throw new Error(`HTTP ${resp.status} برای ${url}`);
  return new Uint8Array(await resp.arrayBuffer());
}

async function ensureModels() {
  if (detSession && recSession && alphabet) return;
  if (loadPromise) return loadPromise;
  loadPromise = (async () => {
    postStatus("بارگذاری مدل OCR فارسی…");
    const [detBytes, recBytes, alphaResp] = await Promise.all([
      fetchBytes(MODEL_BASE + "lines.onnx"),
      fetchBytes(MODEL_BASE + "v10.onnx"),
      fetch(MODEL_BASE + "v10-alphabet.json"),
    ]);
    if (!alphaResp.ok) throw new Error("فایل حروف الفبای OCR پیدا نشد.");
    alphabet = await alphaResp.json();
    postStatus("راه‌اندازی تشخیص خطوط…");
    try {
      detSession = await ort.InferenceSession.create(detBytes, { executionProviders: ["wasm"] });
      detInputName = detSession.inputNames[0] || "x";
      postStatus("راه‌اندازی موتور خواندن متن…");
      recSession = await ort.InferenceSession.create(recBytes, { executionProviders: ["wasm"] });
    } catch (err) {
      // Some WebView/security setups cannot use shared-memory threads; fall back to one thread.
      if (ort.env.wasm.numThreads !== 1) {
        ort.env.wasm.numThreads = 1;
        try { detSession = await ort.InferenceSession.create(detBytes, { executionProviders: ["wasm"] }); } catch (e) { detSession = null; }
        detInputName = (detSession && detSession.inputNames[0]) || "x";
        recSession = await ort.InferenceSession.create(recBytes, { executionProviders: ["wasm"] });
      } else {
        throw err;
      }
    }
    postStatus("موتور OCR آماده است.");
  })();
  try {
    await loadPromise;
  } catch (err) {
    loadPromise = null;
    throw err;
  }
}

/* ---------------- small image helpers ---------------- */

function rgbaToGray(rgba, width, height, invertHint) {
  const n = width * height;
  const gray = new Uint8Array(n);
  const hist = new Uint32Array(256);
  for (let i = 0, p = 0; i < n; i += 1, p += 4) {
    const g = (rgba[p] * 77 + rgba[p + 1] * 150 + rgba[p + 2] * 29) >> 8;
    gray[i] = g;
    hist[g] += 1;
  }
  let median = 128;
  if (invertHint !== true) {
    let acc = 0;
    const half = n / 2;
    for (let i = 0; i < 256; i += 1) {
      acc += hist[i];
      if (acc >= half) { median = i; break; }
    }
  }
  if (invertHint === true || median < 105) {
    for (let i = 0; i < n; i += 1) gray[i] = 255 - gray[i];
  }
  return gray;
}

function grayStats(gray, start = 0, end = gray.length) {
  const hist = new Uint32Array(256);
  const len = end - start;
  for (let i = start; i < end; i += 1) hist[gray[i]] += 1;
  let lo = 0, hi = 255, acc = 0;
  for (let v = 0; v < 256; v += 1) { acc += hist[v]; if (acc >= len * 0.01) { lo = v; break; } }
  acc = 0;
  for (let v = 255; v >= 0; v -= 1) { acc += hist[v]; if (acc >= len * 0.01) { hi = v; break; } }
  return { lo, hi };
}

function stretchBuffer(buf, lo, hi) {
  if (hi - lo < 25) return buf;
  const scale = 255 / (hi - lo);
  for (let i = 0; i < buf.length; i += 1) {
    let v = (buf[i] - lo) * scale;
    buf[i] = v < 0 ? 0 : (v > 255 ? 255 : Math.round(v));
  }
  return buf;
}

function resizeGrayBilinear(src, sw, sh, dw, dh) {
  const out = new Uint8Array(dw * dh);
  const sx = sw / dw, sy = sh / dh;
  for (let y = 0; y < dh; y += 1) {
    const fy = Math.min(sh - 1, Math.max(0, (y + 0.5) * sy - 0.5));
    const y0 = Math.floor(fy), y1 = Math.min(sh - 1, y0 + 1), wy = fy - y0;
    for (let x = 0; x < dw; x += 1) {
      const fx = Math.min(sw - 1, Math.max(0, (x + 0.5) * sx - 0.5));
      const x0 = Math.floor(fx), x1 = Math.min(sw - 1, x0 + 1), wx = fx - x0;
      const a = src[y0 * sw + x0] * (1 - wx) + src[y0 * sw + x1] * wx;
      const b = src[y1 * sw + x0] * (1 - wx) + src[y1 * sw + x1] * wx;
      out[y * dw + x] = Math.round(a * (1 - wy) + b * wy);
    }
  }
  return out;
}

function cropGray(src, sw, sh, x0, y0, x1, y1) {
  const w = x1 - x0, h = y1 - y0;
  const out = new Uint8Array(w * h);
  for (let y = 0; y < h; y += 1) {
    const row = (y0 + y) * sw + x0;
    out.set(src.subarray(row, row + w), y * w);
  }
  return out;
}

/* ---------------- text line detection (DBNet probability map) ---------------- */

function connectedComponents(mask, pw, ph) {
  const labels = new Int32Array(pw * ph);
  const stack = new Int32Array(pw * ph);
  const comps = [];
  let label = 0;
  for (let start = 0; start < mask.length; start += 1) {
    if (!mask[start] || labels[start]) continue;
    label += 1;
    let sp = 0;
    stack[sp++] = start;
    labels[start] = label;
    let x0 = pw, y0 = ph, x1 = -1, y1 = -1, area = 0;
    while (sp > 0) {
      const idx = stack[--sp];
      const x = idx % pw, y = (idx / pw) | 0;
      area += 1;
      if (x < x0) x0 = x;
      if (x > x1) x1 = x;
      if (y < y0) y0 = y;
      if (y > y1) y1 = y;
      for (let dy = -1; dy <= 1; dy += 1) {
        const ny = y + dy;
        if (ny < 0 || ny >= ph) continue;
        const row = ny * pw;
        for (let dx = -1; dx <= 1; dx += 1) {
          if (!dx && !dy) continue;
          const nx = x + dx;
          if (nx < 0 || nx >= pw) continue;
          const ni = row + nx;
          if (mask[ni] && !labels[ni]) {
            labels[ni] = label;
            stack[sp++] = ni;
          }
        }
      }
    }
    comps.push({ x0, y0, x1: x1 + 1, y1: y1 + 1, w: x1 - x0 + 1, h: y1 - y0 + 1, area });
  }
  return comps;
}

async function detectLines(gray, width, height) {
  const longSide = Math.max(width, height);
  const ratio = longSide > DET_LONG_SIDE ? DET_LONG_SIDE / longSide : 1;
  const rh = Math.max(32, Math.round(Math.round(height * ratio) / 32) * 32);
  const rw = Math.max(32, Math.round(Math.round(width * ratio) / 32) * 32);
  const resized = resizeGrayBilinear(gray, width, height, rw, rh);
  const plane = rw * rh;
  const data = new Float32Array(3 * plane);
  const MEAN = [0.485, 0.456, 0.406];
  const STD = [0.229, 0.224, 0.225];
  for (let i = 0; i < plane; i += 1) {
    const v = resized[i] / 255;
    data[i] = (v - MEAN[0]) / STD[0];
    data[plane + i] = (v - MEAN[1]) / STD[1];
    data[plane * 2 + i] = (v - MEAN[2]) / STD[2];
  }
  const tensor = new ort.Tensor("float32", data, [1, 3, rh, rw]);
  const outputs = await detSession.run({ [detInputName]: tensor });
  const outName = detSession.outputNames[0];
  const probTensor = outputs[outName] || outputs[Object.keys(outputs)[0]];
  const dims = probTensor.dims;
  const ph = dims[dims.length - 2], pw = dims[dims.length - 1];
  const prob = probTensor.data;
  const mask = new Uint8Array(pw * ph);
  let maxProb = 0, above = 0;
  for (let i = 0; i < prob.length; i += 1) {
    const v = prob[i];
    if (v > maxProb) maxProb = v;
    if (v > DET_THRESHOLD) { mask[i] = 1; above += 1; }
  }
  lastDebug = { detIn: [rh, rw], detOut: [ph, pw], maxProb: Number(maxProb.toFixed(3)), above };

  // Connected components of the text-probability map. A single large
  // watermark, stamp, table border or logo would otherwise merge every line
  // into one giant band, so filter components by text-line-like height.
  const comps = connectedComponents(mask, pw, ph);
  const candidates = comps.filter((c) => c.area >= 5 && c.w >= 2 && c.h >= 2);
  const heights = candidates.map((c) => c.h).sort((a, b) => a - b);
  const medianH = heights.length ? heights[Math.floor(heights.length / 2)] : 10;
  const maxH = Math.max(medianH * 3.6, 18);
  const minH = Math.max(2, medianH * 0.28);
  const textComps = candidates.filter((c) => {
    if (c.h < minH || c.h > maxH) return false;
    if (c.h < medianH * 0.5 && c.w > medianH * 6) return false;
    if (c.w > pw * 0.85 && c.h < medianH * 0.7) return false;
    return true;
  });
  lastDebug.comps = comps.length;
  lastDebug.textComps = textComps.length;
  lastDebug.medianH = medianH;
  if (!textComps.length) return [];

  // Cluster components that sit on the same text line (by vertical overlap).
  const clusters = [];
  textComps.sort((a, b) => a.y0 - b.y0 || a.x0 - b.x0);
  for (const c of textComps) {
    const cy = (c.y0 + c.y1) / 2;
    let best = null, bestScore = -Infinity;
    for (const cl of clusters) {
      const clh = cl.y1 - cl.y0;
      const overlap = Math.min(cl.y1, c.y1) - Math.max(cl.y0, c.y0);
      const minHh = Math.min(clh, c.h);
      const centerDiff = Math.abs((cl.y0 + cl.y1) / 2 - cy);
      const sameLine = overlap >= Math.min(minHh * 0.4, 4) || centerDiff <= Math.max(c.h, clh) * 0.5;
      if (!sameLine) continue;
      const score = (overlap / Math.max(1, minHh)) - (centerDiff / Math.max(1, ph)) * 5;
      if (score > bestScore) { bestScore = score; best = cl; }
    }
    if (best) {
      best.y0 = Math.min(best.y0, c.y0);
      best.y1 = Math.max(best.y1, c.y1);
      best.x0 = Math.min(best.x0, c.x0);
      best.x1 = Math.max(best.x1, c.x1);
      best.comps.push(c);
    } else {
      clusters.push({ x0: c.x0, y0: c.y0, x1: c.x1, y1: c.y1, comps: [c] });
    }
  }

  // Split a cluster when table columns / wide gutters leave a large x gap.
  const gapLimit = Math.max(medianH * 6, pw * 0.09);
  const segments = [];
  for (const cl of clusters) {
    const list = cl.comps.sort((a, b) => a.x0 - b.x0);
    let group = null;
    for (const c of list) {
      if (group && c.x0 - group.x1 <= gapLimit) {
        group.x0 = Math.min(group.x0, c.x0);
        group.y0 = Math.min(group.y0, c.y0);
        group.x1 = Math.max(group.x1, c.x1);
        group.y1 = Math.max(group.y1, c.y1);
      } else {
        if (group) segments.push(group);
        group = { x0: c.x0, y0: c.y0, x1: c.x1, y1: c.y1 };
      }
    }
    if (group) segments.push(group);
  }
  lastDebug.clusters = clusters.length;
  lastDebug.segments = segments.length;

  const sx = width / pw, sy = height / ph;
  const boxes = [];
  for (const seg of segments) {
    if (seg.x1 - seg.x0 < Math.max(3, medianH * 0.6)) continue;
    const x0 = Math.max(0, Math.floor(seg.x0 * sx));
    const x1 = Math.min(width, Math.ceil(seg.x1 * sx));
    const y0 = Math.max(0, Math.floor(seg.y0 * sy));
    const y1 = Math.min(height, Math.ceil(seg.y1 * sy));
    if (x1 - x0 < 4 || y1 - y0 < 3) continue;
    const lineH = y1 - y0;
    const padY = Math.max(2, Math.round(lineH * 0.32));
    const padX = Math.max(2, Math.round(lineH * 0.40));
    boxes.push({
      x0: Math.max(0, x0 - padX),
      y0: Math.max(0, y0 - padY),
      x1: Math.min(width, x1 + padX),
      y1: Math.min(height, y1 + padY),
      lineH,
    });
  }
  lastDebug.boxes = boxes.length;
  sortReadingOrder(boxes, width);
  return boxes;
}

function sortReadingOrder(boxes, pageWidth) {
  if (boxes.length < 3) {
    boxes.sort((a, b) => a.y0 - b.y0 || b.x1 - a.x1);
    return;
  }
  // If there is a wide empty vertical gutter, read the right column fully before the left (RTL).
  const intervals = boxes.map((b) => [b.x0, b.x1]).sort((a, b) => a[0] - b[0]);
  let rightEdge = -1, bestGap = 0, bestSplit = 0;
  for (const [a, b] of intervals) {
    if (rightEdge >= 0 && a - rightEdge > bestGap) {
      const leftCount = boxes.filter((box) => (box.x0 + box.x1) / 2 < (rightEdge + a) / 2).length;
      const rightCount = boxes.length - leftCount;
      if (leftCount >= 2 && rightCount >= 2) {
        bestGap = a - rightEdge;
        bestSplit = (rightEdge + a) / 2;
      }
    }
    if (b > rightEdge) rightEdge = b;
  }
  if (bestGap >= pageWidth * 0.05) {
    const right = boxes.filter((b) => (b.x0 + b.x1) / 2 >= bestSplit).sort((a, b) => a.y0 - b.y0);
    const left = boxes.filter((b) => (b.x0 + b.x1) / 2 < bestSplit).sort((a, b) => a.y0 - b.y0);
    boxes.length = 0;
    boxes.push(...right, ...left);
    return;
  }
  boxes.sort((a, b) => a.y0 - b.y0 || b.x1 - a.x1);
}

/* ---------------- line recognition ---------------- */

function prepareLineCrop(gray, width, height, box) {
  const cw = box.x1 - box.x0, ch = box.y1 - box.y0;
  if (cw < 3 || ch < 3) return null;
  let crop = cropGray(gray, width, height, box.x0, box.y0, box.x1, box.y1);
  const stats = grayStats(crop);
  if (stats.hi - stats.lo < 20) return null;
  // Even out contrast only for faint print; the reader was trained on natural paper contrast.
  if (stats.hi - stats.lo < 100) crop = stretchBuffer(crop, stats.lo, stats.hi);
  // Trim empty margins to the ink box, then add back a small margin.
  let top = ch, bottom = -1, left = cw, right = -1;
  const cut = (stats.lo + stats.hi) / 2;
  for (let y = 0; y < ch; y += 1) {
    const off = y * cw;
    for (let x = 0; x < cw; x += 1) {
      if (crop[off + x] < cut) {
        if (y < top) top = y;
        if (y > bottom) bottom = y;
        if (x < left) left = x;
        if (x > right) right = x;
      }
    }
  }
  if (bottom < top || right < left) return null;
  const textH = bottom - top + 1;
  const padV = Math.max(2, Math.round(textH * 0.2));
  const padH = Math.max(2, Math.round(textH * 0.45));
  const tx0 = Math.max(0, left - padH), ty0 = Math.max(0, top - padV);
  const tx1 = Math.min(cw, right + 1 + padH), ty1 = Math.min(ch, bottom + 1 + padV);
  const trimmed = cropGray(crop, cw, ch, tx0, ty0, tx1, ty1);
  const tw = tx1 - tx0, th = ty1 - ty0;
  if (th < 4 || tw < 4) return null;
  let outW = Math.round(tw * LINE_HEIGHT / th);
  outW = Math.max(8, Math.min(MAX_LINE_WIDTH, outW));
  const resized = resizeGrayBilinear(trimmed, tw, th, outW, LINE_HEIGHT);
  const input = new Float32Array(LINE_HEIGHT * outW);
  for (let i = 0; i < input.length; i += 1) input[i] = 1 - resized[i] / 255;
  return { width: outW, data: input };
}

const MIRROR = { "(": ")", ")": "(", "[": "]", "]": "[", "{": "}", "}": "{", "<": ">", ">": "<", "«": "»", "»": "«", "‹": "›", "›": "‹" };

function charKind(c) {
  const code = c.codePointAt(0);
  if ((code >= 0x0590 && code <= 0x08ff) || (code >= 0xfb50 && code <= 0xfdff) || (code >= 0xfe70 && code <= 0xfeff)) return "rtl";
  if ((code >= 0x41 && code <= 0x5a) || (code >= 0x61 && code <= 0x7a) || (code >= 0xc0 && code <= 0x24f)) return "ltr";
  if ((code >= 0x30 && code <= 0x39) || (code >= 0x06f0 && code <= 0x06f9)) return "digit";
  return "neutral";
}

function openBrackets(s) {
  let n = 0;
  for (const c of s) {
    if (c === "(" || c === "[" || c === "{") n += 1;
    else if (c === ")" || c === "]" || c === "}") n -= 1;
  }
  return n;
}

function logicalFromVisual(visual) {
  const chars = Array.from(visual);
  if (!chars.some((c) => charKind(c) === "rtl")) return visual;
  const kinds = chars.map(charKind);
  const tokens = [];
  let i = 0;
  while (i < chars.length) {
    if (kinds[i] === "ltr" || kinds[i] === "digit") {
      const kind = kinds[i];
      let j = i, last = i;
      while (j < chars.length && kinds[j] !== "rtl" && !((kinds[j] === "ltr" || kinds[j] === "digit") && kinds[j] !== kind)) {
        if (kinds[j] === kind) last = j;
        j += 1;
      }
      while (last + 1 < chars.length && ")]}".includes(chars[last + 1]) && openBrackets(chars.slice(i, last + 1).join("")) > 0) last += 1;
      tokens.push(chars.slice(i, last + 1).join(""));
      i = last + 1;
    } else {
      tokens.push(MIRROR[chars[i]] || chars[i]);
      i += 1;
    }
  }
  return tokens.reverse().join("");
}

function decodeOutput(logprobs, lengths, totalT, classes, row) {
  const T = Number(lengths[row]);
  let prev = 0;
  const chars = [];
  const confs = [];
  for (let t = 0; t < T; t += 1) {
    const base = (row * totalT + t) * classes;
    let best = 0, bestVal = logprobs[base];
    for (let k = 1; k < classes; k += 1) {
      const v = logprobs[base + k];
      if (v > bestVal) { bestVal = v; best = k; }
    }
    const p = Math.exp(bestVal);
    if (best !== 0 && best !== prev) {
      chars.push(alphabet[best - 1] || "");
      confs.push(p);
    } else if (best !== 0 && confs.length) {
      if (p > confs[confs.length - 1]) confs[confs.length - 1] = p;
    }
    prev = best;
  }
  const visual = chars.join("").trim();
  const confidence = confs.length ? confs.reduce((a, b) => a + b, 0) / confs.length : 0;
  return { text: logicalFromVisual(visual).trim(), confidence };
}

async function recognizeSegments(segments) {
  const results = [];
  for (let start = 0; start < segments.length; start += REC_BATCH) {
    const batch = segments.slice(start, start + REC_BATCH);
    const maxW = Math.max(...batch.map((s) => s.width));
    const W = Math.ceil((maxW + PAD_RIGHT) / 4) * 4;
    const data = new Float32Array(batch.length * LINE_HEIGHT * W);
    const widths = new BigInt64Array(batch.length);
    batch.forEach((seg, n) => {
      widths[n] = BigInt(seg.width);
      const off = n * LINE_HEIGHT * W;
      for (let y = 0; y < LINE_HEIGHT; y += 1) {
        data.set(seg.data.subarray(y * seg.width, (y + 1) * seg.width), off + y * W);
      }
    });
    const feeds = {
      image: new ort.Tensor("float32", data, [batch.length, 1, LINE_HEIGHT, W]),
      widths: new ort.Tensor("int64", widths, [batch.length]),
    };
    const outputs = await recSession.run(feeds);
    const logprobsTensor = outputs.logprobs || outputs[Object.keys(outputs)[0]];
    const lengthsTensor = outputs.lengths;
    const dims = logprobsTensor.dims;
    const totalT = dims[1], classes = dims[2];
    const lengths = lengthsTensor.data;
    for (let n = 0; n < batch.length; n += 1) {
      results.push(decodeOutput(logprobsTensor.data, lengths, totalT, classes, n));
    }
  }
  return results;
}

async function recognizePage(msg) {
  await ensureModels();
  const rgba = new Uint8Array(msg.rgba);
  const width = msg.width | 0, height = msg.height | 0;
  if (width < 8 || height < 8) return { text: "", confidence: 0, lines: 0 };
  const gray = rgbaToGray(rgba, width, height, msg.darkBackground === true);
  const stats = grayStats(gray);
  if (stats.hi - stats.lo < 20) return { text: "", confidence: 0, lines: 0 };
  const pageGray = stats.hi - stats.lo < 120 ? stretchBuffer(gray, stats.lo, stats.hi) : gray;
  lastDebug = { grayRange: [stats.lo, stats.hi] };
  const boxes = await detectLines(pageGray, width, height);
  lastDebug.boxes = boxes.length;
  lastDebug.crops = {};
  if (!boxes.length) return { text: "", confidence: 0, lines: 0, debug: lastDebug };
  const segments = [];
  for (const box of boxes) {
    const seg = prepareLineCrop(pageGray, width, height, box);
    if (seg) segments.push(seg);
    else lastDebug.crops.skip = (lastDebug.crops.skip || 0) + 1;
  }
  lastDebug.segments = segments.length;
  if (!segments.length) return { text: "", confidence: 0, lines: 0, debug: lastDebug };
  const lines = await recognizeSegments(segments);
  const textLines = lines.map((l) => l.text).filter(Boolean);
  const confidence = lines.length ? lines.reduce((a, l) => a + l.confidence, 0) / lines.length : 0;
  return { text: textLines.join("\n"), confidence, lines: textLines.length, debug: lastDebug };
}

self.onmessage = async (ev) => {
  const msg = ev.data || {};
  if (msg.type === "recognize") {
    try {
      const result = await recognizePage(msg);
      postMessage({ type: "result", id: msg.id, ...result });
    } catch (err) {
      postMessage({ type: "error", id: msg.id, error: String((err && err.message) || err) });
    }
  } else if (msg.type === "release") {
    try { if (detSession && detSession.release) detSession.release(); } catch (e) { /* ignore */ }
    try { if (recSession && recSession.release) recSession.release(); } catch (e) { /* ignore */ }
    detSession = null; recSession = null; loadPromise = null;
    postMessage({ type: "released" });
  }
};
