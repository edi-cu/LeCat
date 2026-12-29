/* ===================== LeCat Frontend ===================== */
'use strict';

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

const PAGE_META = {
  chat: ['گفتگو با LeCat', 'دستیار مطالعه منبع‌محور شما'],
  library: ['کتابخانه و منابع', 'منابع مطالعاتی‌ات را اضافه و مدیریت کن'],
  cards: ['فلش‌کارت‌ها', 'مرور فاصله‌دار و به‌یادسپاری فعال'],
  quiz: ['آزمون و سنجش', 'آمادگی‌ات را با سوال‌های منبع‌محور بسنج'],
  'summary-translate': ['خلاصه و ترجمه', 'خلاصه‌سازی و ترجمه منبع‌های درسی'],
  'study-guide': ['کمک آموزشی', 'ساخت کمک آموزشی ساختاریافته از منبع'],
  notebook: ['دفترچه یادداشت', 'یادداشت‌برداری کنار منابع با برچسب و جستجو'],
  progress: ['پیشرفت من', 'زنجیره مطالعه، مرورها و نتیجه آزمون‌ها'],
  settings: ['تنظیمات', 'سرویس‌دهنده، مدل و اطلاعات برنامه'],
};

const KIND_LABELS = {
  pdf: 'PDF', docx: 'DOCX', pptx: 'PPTX', text: 'متن', html: 'HTML',
};

const QUIZ_TYPE_META = {
  mcq: 'چهارگزینه‌ای',
  true_false: 'درست / غلط',
  fill_blank: 'جای خالی',
  short_answer: 'پاسخ کوتاه',
  essay: 'تشریحی',
};

function quizQuestionType(q) {
  const t = String((q && q.type) || 'mcq').toLowerCase();
  if (t === 'mcq' || t === 'true_false' || t === 'fill_blank' || t === 'short_answer' || t === 'essay') return t;
  return 'mcq';
}

function isOpenQuizType(type) {
  return !['mcq', 'true_false'].includes(String(type || 'mcq').toLowerCase());
}

const THINKING_PHRASES = [
  'یه لحظه… دارم فکرم را جمع می‌کنم 🐾',
  'در حال مرتب کردن جواب از منبعت…',
  'چند لحظه صبر کن، دارم پاسخ را آماده می‌کنم…',
  'دارم بین خطوط منبع دنبال جواب می‌گردم 👀',
  'یه نفس عمیق… دارم جواب را مرتب می‌کنم ✏️',
];

const state = {
  settings: null,
  sources: [],
  sessions: [],
  currentSessionId: null,
  messages: [],
  attachedSourceIds: new Set(),
  cards: [],
  cardStats: { total: 0, due: 0, learned: 0 },
  selectedCardGroups: new Set(),
  expandedCardGroups: new Set(),
  quizHistory: [],
  outputFiles: [],
  outputFilesTotal: 0,
  outputGroupCollapsed: {},
  stTab: 'summary',
  stResult: null,
  sgResult: null,
  soundEnabled: true,
  reviewQueue: [],
  reviewIndex: 0,
  reviewActive: false,
  quiz: null,
  quizIndex: 0,
  quizSelected: null,
  quizOpenAnswer: '',
  quizGrading: false,
  quizSubmitted: false,
  podcast: null,
  podcastIndex: 0,
  podcastPlaying: false,
  podcastSeq: 0,
  podcastAudio: null,
  podcastSpeed: 1,
  podcastSavedPath: '',
  podcastStageOpen: false,
  notes: [],
  currentNoteId: null,
  notesQuery: '',
  quizAnswers: [],
  quizTimed: false,
  quizTimeLimit: 0,
  quizDeadline: 0,
  quizTimerId: null,
  quizRecorded: false,
  quizTimeUp: false,
  quizSelectedSources: new Set(),
  quizHistoryCollapsed: true,
  wrongBankCollapsed: true,
  wrongQuestions: [],
  sending: false,
  currentView: 'chat',
  modelsAutoFetch: false,
  plan: null,
  dueBannerDismissed: false,
  reminderShownFor: null,
  ttsStatus: null,
  ttsStatusLoading: false,
  ttsAudio: null,
  ttsAudioUrl: '',
  ttsPreviewAudio: null,
  ttsPreviewUrl: '',
  ttsRequestSeq: 0,
  ttsDownloadTimer: null,
  voiceSttStatus: null,
  voiceSttTimer: null,
  tinyAvaWorker: null,
  tinyAvaReady: false,
  tinyAvaSeq: 0,
  tinyAvaChain: Promise.resolve(),
  tinyAvaPending: new Map(),
  tinyAvaCurrent: null,
  autoSpeakTimer: null,
  ttsChunkFinish: null,
  voiceChat: null,
  tinyAvaCache: new Map(),
  sessionSummary: '',
  sessionSummaryCount: 0,
  summarizing: false,
  setupBannerClosed: false,
  setupBannerNever: false,
  onlineProvider: 'gemini',
  onlineBaseUrl: '',
  ollamaBaseUrl: '',
  ollamaModels: [],
  ollamaModel: '',
  detectingKeyTimer: null,
  detectingKey: false,
  interactiveMode: false,
  presentation: null,
  presentationSavedPath: '',
  gammaPollTimer: null,
  examPlans: [],
  currentExamPlan: null,
  selectedSourceIds: new Set(),
  ocrRuns: new Map(),
  ocrQueue: [],
  ocrActiveJob: null,
  ocrAttempted: new Set(),
  ocrQueuedIds: new Set(),
  previewSource: null,
  previewAfterOcr: 0,
  studioHistory: { summary: [], translation: [], study_guide: [], presentation: [], podcast: [] },
  studioHistoryCollapsed: { summary: true, translation: true, study_guide: true, presentation: true, podcast: true },
  updateInfo: null,
  updateStatus: null,
  updatePollTimer: null,
  updateAutoOpened: '',
  updateDismissed: '',
};

/* ===================== Utilities ===================== */
function faNum(value) {
  return String(value ?? '').replace(/\d/g, (d) => '۰۱۲۳۴۵۶۷۸۹'[Number(d)]);
}

/* ===================== Jalali (Shamsi) date helpers ===================== */
const JALALI_MONTHS = ['فروردین', 'اردیبهشت', 'خرداد', 'تیر', 'مرداد', 'شهریور', 'مهر', 'آبان', 'آذر', 'دی', 'بهمن', 'اسفند'];

function _jdiv(a, b) { return Math.trunc(a / b); }
function _jmod(a, b) { return a - Math.trunc(a / b) * b; }

function _g2d(gy, gm, gd) {
  let d = _jdiv((gy + _jdiv(gm - 8, 6) + 100100) * 1461, 4)
    + _jdiv(153 * _jmod(gm + 9, 12) + 2, 5) + gd - 34840408;
  d = d - _jdiv(_jdiv(gy + 100100 + _jdiv(gm - 8, 6), 100) * 3, 4) + 752;
  return d;
}

function _d2g(jdn) {
  let j = 4 * jdn + 139361631;
  j += _jdiv(_jdiv(4 * jdn + 183187720, 146097) * 3, 4) * 4 - 3908;
  const i = _jdiv(_jmod(j, 1461), 4) * 5 + 308;
  const gd = _jdiv(_jmod(i, 153), 5) + 1;
  const gm = _jmod(_jdiv(i, 153), 12) + 1;
  const gy = _jdiv(j, 1461) - 100100 + _jdiv(8 - gm, 6);
  return { gy, gm, gd };
}

function _jalCal(jy, withoutLeap = false) {
  const breaks = [-61, 9, 38, 199, 426, 686, 756, 818, 1111, 1181, 1210, 1635, 2060, 2097, 2192, 2262, 2324, 2394, 2456, 3178];
  const bl = breaks.length;
  const gy = jy + 621;
  let leapJ = -14;
  let jp = breaks[0];
  let jump = 0;
  if (jy < jp || jy >= breaks[bl - 1]) throw new Error('سال شمسی نامعتبر است.');
  let jm = 0;
  for (let i = 1; i < bl; i += 1) {
    jm = breaks[i];
    jump = jm - jp;
    if (jy < jm) break;
    leapJ += _jdiv(jump, 33) * 8 + _jdiv(_jmod(jump, 33), 4);
    jp = jm;
  }
  let n = jy - jp;
  leapJ += _jdiv(n, 33) * 8 + _jdiv(_jmod(n, 33) + 3, 4);
  if (_jmod(jump, 33) === 4 && jump - n === 4) leapJ += 1;
  const leapG = _jdiv(gy, 4) - _jdiv((_jdiv(gy, 100) + 1) * 3, 4) - 150;
  const march = 20 + leapJ - leapG;
  if (!withoutLeap && jump - n < 6) n = n - jump + _jdiv(jump + 4, 33) * 33;
  let leap = _jmod(_jmod(n + 1, 33) - 1, 4);
  if (leap === -1) leap = 4;
  return { leap, gy, march };
}

function _j2d(jy, jm, jd) {
  const r = _jalCal(jy, true);
  return _g2d(r.gy, 3, r.march) + (jm - 1) * 31 - _jdiv(jm, 7) * (jm - 7) + jd - 1;
}

function _d2j(jdn) {
  const gy = _d2g(jdn).gy;
  let jy = gy - 621;
  const r = _jalCal(jy, false);
  const jdn1f = _g2d(gy, 3, r.march);
  let k = jdn - jdn1f;
  if (k >= 0) {
    if (k <= 185) return { jy, jm: 1 + _jdiv(k, 31), jd: _jmod(k, 31) + 1 };
    k -= 186;
  } else {
    jy -= 1;
    k += 179;
    if (r.leap === 1) k += 1;
  }
  return { jy, jm: 7 + _jdiv(k, 30), jd: _jmod(k, 30) + 1 };
}

function gregorianToJalali(gy, gm, gd) {
  return _d2j(_g2d(gy, gm, gd));
}

function jalaliToGregorian(jy, jm, jd) {
  return _d2g(_j2d(jy, jm, jd));
}

function isJalaliLeapYear(jy) {
  try { return _jalCal(jy, false).leap === 0; } catch (e) { return false; }
}

function jalaliMonthDays(jy, jm) {
  if (jm <= 6) return 31;
  if (jm <= 11) return 30;
  return isJalaliLeapYear(jy) ? 30 : 29;
}

const IRAN_TIMEZONE = 'Asia/Tehran';

function iranDateParts(date = new Date()) {
  const source = date instanceof Date ? date : new Date(date);
  if (Number.isNaN(source.getTime())) return null;
  try {
    const fmt = new Intl.DateTimeFormat('en-US', {
      timeZone: IRAN_TIMEZONE,
      year: 'numeric', month: '2-digit', day: '2-digit',
      hour: '2-digit', minute: '2-digit', second: '2-digit',
      hourCycle: 'h23',
    });
    const parts = {};
    fmt.formatToParts(source).forEach((p) => { if (p.type !== 'literal') parts[p.type] = p.value; });
    return {
      year: Number(parts.year), month: Number(parts.month), day: Number(parts.day),
      hour: Number(parts.hour) % 24, minute: Number(parts.minute), second: Number(parts.second),
    };
  } catch (e) {
    return {
      year: source.getFullYear(), month: source.getMonth() + 1, day: source.getDate(),
      hour: source.getHours(), minute: source.getMinutes(), second: source.getSeconds(),
    };
  }
}

function iranTodayISO() {
  const p = iranDateParts();
  return `${p.year}-${String(p.month).padStart(2, '0')}-${String(p.day).padStart(2, '0')}`;
}

function jalaliTodayParts() {
  const p = iranDateParts();
  return gregorianToJalali(p.year, p.month, p.day);
}

function _pad2(n) { return String(n).padStart(2, '0'); }

function _toGregorianParts(value) {
  if (value instanceof Date) {
    const p = iranDateParts(value);
    if (!p) return null;
    return { gy: p.year, gm: p.month, gd: p.day };
  }
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(value || '').trim());
  if (!m) return null;
  return { gy: Number(m[1]), gm: Number(m[2]), gd: Number(m[3]) };
}

function formatJalaliDate(value, opts = {}) {
  const g = _toGregorianParts(value);
  if (!g) return '';
  let j;
  try {
    j = gregorianToJalali(g.gy, g.gm, g.gd);
  } catch (e) {
    return '';
  }
  const monthName = JALALI_MONTHS[j.jm - 1] || '';
  if (opts.short) return faNum(`${j.jd} ${monthName}`);
  if (opts.long) return faNum(`${j.jd} ${monthName} ${j.jy}`);
  return faNum(`${j.jy}/${_pad2(j.jm)}/${_pad2(j.jd)}`);
}

function initExamDateInputs() {
  const daySel = $('#exam-date-day');
  const monthSel = $('#exam-date-month');
  const yearSel = $('#exam-date-year');
  if (!daySel || !monthSel || !yearSel) return;
  const today = jalaliTodayParts();
  const years = [];
  for (let y = today.jy; y <= today.jy + 4; y += 1) years.push(y);
  yearSel.innerHTML = '<option value="">سال</option>'
    + years.map((y) => `<option value="${y}">${faNum(y)}</option>`).join('');
  monthSel.innerHTML = '<option value="">ماه</option>'
    + JALALI_MONTHS.map((name, idx) => `<option value="${idx + 1}">${name}</option>`).join('');
  const refreshDays = () => {
    const jy = Number(yearSel.value) || today.jy;
    const jm = Number(monthSel.value) || 1;
    const count = jalaliMonthDays(jy, jm);
    const prev = Number(daySel.value) || 0;
    daySel.innerHTML = '<option value="">روز</option>'
      + Array.from({ length: count }, (_, i) => i + 1)
        .map((d) => `<option value="${d}">${faNum(d)}</option>`).join('');
    if (prev && prev <= count) daySel.value = String(prev);
  };
  yearSel.addEventListener('change', refreshDays);
  monthSel.addEventListener('change', refreshDays);
  refreshDays();
}

function formatChars(n) {
  const num = Number(n) || 0;
  if (num >= 1000000) return `${faNum((num / 1000000).toFixed(1))} میلیون`;
  if (num >= 1000) return `${faNum((num / 1000).toFixed(1))} هزار`;
  return faNum(num);
}

function formatBytes(bytes) {
  const n = Number(bytes) || 0;
  if (n < 1024) return `${faNum(Math.round(n))} بایت`;
  if (n < 1024 * 1024) return `${faNum((n / 1024).toFixed(1))} کیلوبایت`;
  if (n < 1024 ** 3) return `${faNum((n / (1024 * 1024)).toFixed(1))} مگابایت`;
  return `${faNum((n / (1024 ** 3)).toFixed(2))} گیگابایت`;
}

function escapeHtml(text) {
  return String(text ?? '')
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#39;');
}

function getUserName(fallback = 'دوست من') {
  const raw = state && state.settings && state.settings.user_name ? String(state.settings.user_name) : '';
  const name = raw.replace(/\s+/g, ' ').trim();
  return name || fallback;
}

function toast(message, type = '', opts = {}) {
  if (type === 'ok') playSound('toast_ok');
  else if (type === 'err') playSound('toast_err');
  const box = $('#toast-container');
  const el = document.createElement('div');
  el.className = `toast ${type}`;
  el.textContent = message;
  box.appendChild(el);
  setTimeout(() => {
    el.style.opacity = '0';
    el.style.transition = 'opacity .25s';
    setTimeout(() => el.remove(), 260);
  }, 4200);
  if (!opts.silentRead && typeof autoReadEnabled === 'function' && autoReadEnabled()) {
    const spoken = String(message || '').replace(/[\u{1F300}-\u{1FAFF}\u2600-\u27BF\uFE0F]/gu, '').replace(/\s+/g, ' ').trim();
    if (spoken) autoSpeakText(spoken, { silent: true });
  }
}

/* ===================== Sound effects (Web Audio, offline) ===================== */
let soundAudioCtx = null;

const SOUND_PATTERNS = {
  click: [{ freq: 520, to: 640, duration: 0.045, type: 'triangle', volume: 0.04 }],
  nav: [
    { freq: 440, duration: 0.055, type: 'sine', volume: 0.045 },
    { freq: 660, duration: 0.075, type: 'sine', volume: 0.04, delay: 0.05 },
  ],
  tab: [
    { freq: 740, to: 900, duration: 0.045, type: 'triangle', volume: 0.04 },
    { freq: 1080, duration: 0.06, type: 'sine', volume: 0.025, delay: 0.04 },
  ],
  toggle: [
    { freq: 640, duration: 0.035, type: 'triangle', volume: 0.04 },
    { freq: 860, duration: 0.05, type: 'sine', volume: 0.03, delay: 0.035 },
  ],
  toggle_off: [{ freq: 700, to: 480, duration: 0.055, type: 'triangle', volume: 0.035 }],
  select: [
    { freq: 560, duration: 0.035, type: 'sine', volume: 0.035 },
    { freq: 720, duration: 0.05, type: 'sine', volume: 0.028, delay: 0.035 },
  ],
  open: [
    { freq: 430, to: 720, duration: 0.085, type: 'sine', volume: 0.04 },
    { freq: 900, duration: 0.075, type: 'sine', volume: 0.026, delay: 0.055 },
  ],
  close: [{ freq: 700, to: 380, duration: 0.085, type: 'sine', volume: 0.035 }],
  toast_ok: [{ freq: 660, duration: 0.08, type: 'sine', volume: 0.05 }],
  toast_err: [{ freq: 300, to: 220, duration: 0.14, type: 'sawtooth', volume: 0.04 }],
  send: [{ freq: 620, to: 780, duration: 0.07, type: 'triangle', volume: 0.05 }],
  receive: [
    { freq: 520, duration: 0.08, type: 'sine', volume: 0.05 },
    { freq: 760, duration: 0.12, type: 'sine', volume: 0.05, delay: 0.07 },
  ],
  correct: [
    { freq: 660, duration: 0.09, type: 'sine', volume: 0.07 },
    { freq: 880, duration: 0.15, type: 'sine', volume: 0.07, delay: 0.08 },
  ],
  wrong: [
    { freq: 220, to: 150, duration: 0.16, type: 'sawtooth', volume: 0.045 },
    { freq: 170, to: 120, duration: 0.18, type: 'sawtooth', volume: 0.04, delay: 0.12 },
  ],
  next: [{ freq: 560, duration: 0.06, type: 'triangle', volume: 0.05 }],
  click: [{ freq: 420, duration: 0.04, type: 'triangle', volume: 0.035 }],
  success: [
    { freq: 523.25, duration: 0.12, type: 'sine', volume: 0.06 },
    { freq: 659.25, duration: 0.12, type: 'sine', volume: 0.06, delay: 0.1 },
    { freq: 783.99, duration: 0.2, type: 'sine', volume: 0.07, delay: 0.2 },
  ],
  error: [{ freq: 320, to: 220, duration: 0.2, type: 'sawtooth', volume: 0.045 }],
  reminder: [
    { freq: 880, duration: 0.18, type: 'sine', volume: 0.07 },
    { freq: 1046.5, duration: 0.18, type: 'sine', volume: 0.07, delay: 0.18 },
    { freq: 880, duration: 0.32, type: 'sine', volume: 0.07, delay: 0.36 },
  ],
  pomodoro: [
    { freq: 880, duration: 0.2, type: 'sine', volume: 0.09 },
    { freq: 1046.5, duration: 0.2, type: 'sine', volume: 0.09, delay: 0.22 },
    { freq: 880, duration: 0.4, type: 'sine', volume: 0.09, delay: 0.44 },
  ],
};

function getSoundAudioCtx() {
  try {
    if (!soundAudioCtx) {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtx) return null;
      soundAudioCtx = new AudioCtx();
    }
    if (soundAudioCtx.state === 'suspended') {
      soundAudioCtx.resume().catch(() => {});
    }
    return soundAudioCtx;
  } catch (e) {
    return null;
  }
}

function playTone(ctx, note) {
  const start = ctx.currentTime + (note.delay || 0);
  const duration = note.duration || 0.1;
  const osc = ctx.createOscillator();
  const gain = ctx.createGain();
  osc.type = note.type || 'sine';
  osc.frequency.setValueAtTime(note.freq, start);
  if (note.to) osc.frequency.exponentialRampToValueAtTime(Math.max(30, note.to), start + duration);
  gain.gain.setValueAtTime(0.0001, start);
  gain.gain.exponentialRampToValueAtTime(note.volume || 0.06, start + Math.min(0.02, duration / 3));
  gain.gain.exponentialRampToValueAtTime(0.0001, start + duration);
  osc.connect(gain);
  gain.connect(ctx.destination);
  osc.start(start);
  osc.stop(start + duration + 0.03);
}

const soundLastPlayed = {};

function playSound(name, opts = {}) {
  if (!state.soundEnabled) return;
  const notes = SOUND_PATTERNS[name];
  if (!notes) return;
  const now = (typeof performance !== 'undefined' && performance.now) ? performance.now() : Date.now();
  if (!opts.force && soundLastPlayed[name] && now - soundLastPlayed[name] < 45) return;
  soundLastPlayed[name] = now;
  const ctx = getSoundAudioCtx();
  if (!ctx) return;
  try {
    notes.forEach((note) => playTone(ctx, note));
  } catch (e) { /* ignore */ }
}

function changeSoundEffects() {
  const cb = $('#sound-effects-enabled');
  state.soundEnabled = !!(cb && cb.checked);
  try { localStorage.setItem('lecat_sound_effects', state.soundEnabled ? '1' : '0'); } catch (e) { /* ignore */ }
  if (state.soundEnabled) playSound('correct');
  toast(state.soundEnabled ? 'افکت‌های صوتی فعال شد.' : 'افکت‌های صوتی خاموش شد.');
}

async function api(path, options = {}) {
  const opts = { ...options, headers: { ...(options.headers || {}) } };
  if (opts.body && typeof opts.body !== 'string') {
    opts.headers['Content-Type'] = 'application/json';
    opts.body = JSON.stringify(opts.body);
  }
  let res;
  try {
    res = await fetch(path, opts);
  } catch (err) {
    throw new Error('ارتباط با سرور LeCat برقرار نشد.');
  }
  let data = null;
  try {
    data = await res.json();
  } catch (err) {
    data = null;
  }
  if (!res.ok || (data && data.ok === false)) {
    const error = new Error((data && data.error) || `خطای سرور (${res.status})`);
    if (data && data.needs_key) error.needsKey = true;
    error.status = res.status;
    error.data = data;
    throw error;
  }
  return data || {};
}

/* ===================== Markdown Renderer ===================== */
function inlineMd(text) {
  const tokens = [];
  let out = String(text ?? '').replace(/`([^`]+)`/g, (_, code) => {
    tokens.push(code);
    return `\u0000CODE${tokens.length - 1}\u0000`;
  });
  out = escapeHtml(out);
  out = out.replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, (_, label, url) =>
    `<a href="${url.replaceAll('"', '%22')}" target="_blank" rel="noopener">${label}</a>`);
  out = out.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
  out = out.replace(/(^|[^*])\*(?!\*)(.+?)(?<!\*)\*(?!\*)/g, '$1<em>$2</em>');
  tokens.forEach((code, idx) => {
    out = out.replace(`\u0000CODE${idx}\u0000`, `<code>${escapeHtml(code)}</code>`);
  });
  return out;
}

function isTableSep(line) {
  return /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$/.test(line);
}

function splitTableRow(line) {
  let s = line.trim();
  if (s.startsWith('|')) s = s.slice(1);
  if (s.endsWith('|')) s = s.slice(0, -1);
  return s.split('|').map((c) => c.trim());
}

function renderMarkdown(md) {
  const lines = String(md ?? '').replace(/\r\n/g, '\n').split('\n');
  const out = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();
    if (!trimmed) { i += 1; continue; }
    if (trimmed.startsWith('```')) {
      i += 1;
      const code = [];
      while (i < lines.length && !lines[i].trim().startsWith('```')) {
        code.push(lines[i]);
        i += 1;
      }
      i += 1;
      out.push(`<pre><code>${escapeHtml(code.join('\n'))}</code></pre>`);
      continue;
    }
    let m = trimmed.match(/^(#{1,4})\s+(.*)$/);
    if (m) {
      const level = m[1].length;
      out.push(`<h${level}>${inlineMd(m[2].trim())}</h${level}>`);
      i += 1;
      continue;
    }
    if (/^([-*_])\s*\1\s*\1[\s\-*_]*$/.test(trimmed)) {
      out.push('<hr>');
      i += 1;
      continue;
    }
    if (trimmed.startsWith('>')) {
      const quote = [];
      while (i < lines.length && lines[i].trim().startsWith('>')) {
        quote.push(lines[i].replace(/^\s*>\s?/, ''));
        i += 1;
      }
      out.push(`<blockquote><p>${quote.map(inlineMd).join('<br>')}</p></blockquote>`);
      continue;
    }
    if (trimmed.includes('|') && i + 1 < lines.length && isTableSep(lines[i + 1])) {
      const headers = splitTableRow(line);
      i += 2;
      const rows = [];
      while (i < lines.length && lines[i].includes('|') && lines[i].trim()) {
        rows.push(splitTableRow(lines[i]));
        i += 1;
      }
      const thead = headers.map((h) => `<th>${inlineMd(h)}</th>`).join('');
      const tbody = rows.map((r) => `<tr>${r.map((c) => `<td>${inlineMd(c)}</td>`).join('')}</tr>`).join('');
      out.push(`<table><thead><tr>${thead}</tr></thead><tbody>${tbody}</tbody></table>`);
      continue;
    }
    if (/^\s*[-*+]\s+/.test(line)) {
      const items = [];
      while (i < lines.length && /^\s*[-*+]\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^\s*[-*+]\s+/, ''));
        i += 1;
      }
      out.push(`<ul>${items.map((it) => `<li>${inlineMd(it)}</li>`).join('')}</ul>`);
      continue;
    }
    if (/^\s*\d+[.)]\s+/.test(line)) {
      const items = [];
      while (i < lines.length && /^\s*\d+[.)]\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^\s*\d+[.)]\s+/, ''));
        i += 1;
      }
      out.push(`<ol>${items.map((it) => `<li>${inlineMd(it)}</li>`).join('')}</ol>`);
      continue;
    }
    const para = [trimmed];
    i += 1;
    while (i < lines.length) {
      const next = lines[i];
      const nt = next.trim();
      if (!nt || nt.startsWith('#') || nt.startsWith('>') || nt.startsWith('```')) break;
      if (/^\s*[-*+]\s+/.test(next) || /^\s*\d+[.)]\s+/.test(next)) break;
      if (nt.includes('|') && i + 1 < lines.length && isTableSep(lines[i + 1])) break;
      para.push(nt);
      i += 1;
    }
    out.push(`<p>${para.map(inlineMd).join('<br>')}</p>`);
  }
  return out.join('\n');
}

function dueLabel(dueIso) {
  const due = new Date(dueIso);
  if (Number.isNaN(due.getTime())) return '—';
  const diff = due.getTime() - Date.now();
  if (diff <= 0) return 'اکنون';
  const hours = diff / 3600000;
  if (hours < 1) return `${faNum(Math.max(1, Math.round(diff / 60000)))} دقیقه دیگر`;
  if (hours < 24) return `${faNum(Math.floor(hours))} ساعت دیگر`;
  const days = Math.round(hours / 24);
  if (days === 1) return 'فردا';
  if (days < 30) return `${faNum(days)} روز دیگر`;
  return `${faNum(Math.round(days / 30))} ماه دیگر`;
}

/* ===================== Modal ===================== */
let modalCloseHandler = null;
let modalAfterClose = null;

function openModal(title, bodyHtml, buttons = [], opts = {}) {
  const backdrop = $('#modal-backdrop');
  const modal = $('#modal');
  modal.className = 'modal' + (opts.wide ? ' wide' : '');
  $('#modal-title').textContent = title;
  const body = $('#modal-body');
  body.innerHTML = bodyHtml;
  const foot = $('#modal-foot');
  foot.innerHTML = '';
  buttons.forEach((btn) => {
    const el = document.createElement('button');
    el.className = `btn ${btn.cls || 'btn-soft'}`;
    el.textContent = btn.label;
    if (btn.id) el.id = btn.id;
    el.addEventListener('click', (ev) => {
      if (btn.onClick) btn.onClick(ev, el);
    });
    foot.appendChild(el);
  });
  modalAfterClose = typeof opts.onClose === 'function' ? opts.onClose : null;
  backdrop.hidden = false;
  playSound('open');
  if (opts.onOpen) opts.onOpen(body, foot);
  return { body, foot, close: closeModal };
}

function closeModal() {
  const wasOpen = !$('#modal-backdrop').hidden;
  resetSpeakButtons();
  $('#modal-backdrop').hidden = true;
  $('#modal-body').innerHTML = '';
  $('#modal-foot').innerHTML = '';
  if (wasOpen) playSound('close');
  const after = modalAfterClose;
  modalAfterClose = null;
  if (wasOpen && typeof after === 'function') {
    try { after(); } catch (e) { /* ignore */ }
  }
}

function confirmDialog(title, text, okLabel = 'تایید', danger = true) {
  return new Promise((resolve) => {
    let answered = false;
    const finish = (value) => {
      if (answered) return;
      answered = true;
      closeModal();
      resolve(value);
    };
    openModal(title, `<p style="margin:0;line-height:1.9">${escapeHtml(text)}</p>`, [
      { label: okLabel, cls: danger ? 'btn-danger-soft' : 'btn-primary', onClick: () => finish(true) },
      { label: 'انصراف', cls: 'btn-ghost', onClick: () => finish(false) },
    ]);
    modalCloseHandler = () => finish(false);
  });
}

/* ===================== Navigation ===================== */
function closeStudioPanelsOnLeave() {
  if (typeof setPodcastStageOpen === 'function') setPodcastStageOpen(false);
  if (state.stResult) {
    state.stResult = null;
    renderStudioResult('st', null);
  }
  if (state.sgResult) {
    state.sgResult = null;
    renderStudioResult('sg', null);
  }
  if (state.presentation) {
    state.presentation = null;
    state.presentationSavedPath = '';
    renderPresentation();
  }
  ['summary', 'translation', 'study_guide', 'presentation', 'podcast'].forEach((kind) => {
    state.studioHistoryCollapsed[kind] = true;
  });
  Object.keys(STUDIO_HISTORY_UI).forEach((kind) => updateStudioHistoryCollapse(kind));
  state.quizHistoryCollapsed = true;
  state.wrongBankCollapsed = true;
  updateQuizHistoryCollapse();
  updateWrongBankCollapse();
}

function switchView(view) {
  const viewChanged = !!state.currentView && state.currentView !== view;
  if (viewChanged) {
    resetSpeakButtons();
    if (typeof stopPodcast === 'function') stopPodcast();
    if (state.voiceChat && state.voiceChat.active && typeof closeVoiceChat === 'function') closeVoiceChat();
    closeStudioPanelsOnLeave();
    closeOutputGroupsOnLeave();
    if (state.currentView === 'settings') {
      $$('#view-settings details.advanced-box').forEach((el) => { el.open = false; })
    }
    if (state.currentView === 'library') state.selectedSourceIds.clear();
    if (state.currentView === 'cards') {
      state.selectedCardGroups.clear();
      state.expandedCardGroups.clear();
    }
    playSound('nav');
  }
  state.currentView = view;
  if (view !== 'cards') {
    state.expandedCardGroups.clear();
    state.selectedCardGroups.clear();
  }
  $$('.nav-item').forEach((item) => item.classList.toggle('active', item.dataset.view === view));
  $$('.view').forEach((sec) => sec.classList.toggle('active', sec.id === `view-${view}`));
  const activeView = $(`#view-${view}`);
  if (activeView) {
    activeView.scrollTop = 0;
    activeView.querySelectorAll('*').forEach((el) => { if (el.scrollTop) el.scrollTop = 0; });
  }
  const meta = PAGE_META[view] || PAGE_META.chat;
  $('#page-title').textContent = meta[0];
  $('#page-subtitle').textContent = meta[1];
  if (view === 'library') loadSources();
  if (view === 'cards') {
    loadCards();
    loadSources().then(() => renderCardsList());
  }
  if (view === 'quiz') {
    refreshQuizSources();
    loadWrongQuestions();
    loadQuizHistory();
  }
  if (view === 'summary-translate') {
    refreshContentStudioSources();
    loadStudioHistory(state.stTab === 'translate' ? 'translation' : 'summary');
  }
  if (view === 'study-guide') {
    refreshStudyGuideSources();
    loadStudioHistory('study_guide');
    loadStudioHistory('presentation');
    loadStudioHistory('podcast');
  }
  if (view === 'notebook') {
    refreshNotebookSources();
    loadNotes();
  }
  if (view === 'progress') {
    fillSourceSelect($('#exam-source'));
    loadDashboard();
    loadPlan();
    loadExamPlans();
  }
  if (view === 'settings') {
    loadSettings().then(() => {
      if (currentProviderTab() === 'ollama') fetchOllamaModels(true).catch(() => {});
    }).catch(() => {});
    loadTtsStatus(true);
    loadVoiceSttStatus(true);
    loadDataStats();
    loadOutputFiles();
  }
  if (view === 'chat') setTimeout(() => $('#chat-input')?.focus(), 80);
}

/* ===================== Theme ===================== */
function updateThemeButton() {
  const dark = document.documentElement.dataset.theme === 'dark';
  const btn = $('#theme-toggle-btn');
  if (btn) {
    btn.setAttribute('aria-pressed', dark ? 'true' : 'false');
    btn.title = dark ? 'رفتن به حالت روشن' : 'رفتن به حالت تاریک';
    btn.setAttribute('aria-label', btn.title);
  }
}

function snowController() {
  return window.__ARC_SNOW__ || window.LeCatSnow || null;
}

function updateSnowButton() {
  const snow = snowController();
  const on = !!(snow && snow.isEnabled());
  const btn = $('#snow-toggle-btn');
  if (!btn) return;
  btn.classList.toggle('active', on);
  btn.setAttribute('aria-pressed', on ? 'true' : 'false');
  btn.title = on ? 'خاموش کردن تم زمستانی (برف)' : 'روشن کردن تم زمستانی (برف)';
  btn.setAttribute('aria-label', btn.title);
}

async function toggleSnowTheme() {
  const snow = snowController();
  if (!snow) return;
  const on = !snow.isEnabled();
  snow.setEnabled(on, true);
  updateSnowButton();
  const btn = $('#snow-toggle-btn');
  if (btn) {
    btn.classList.remove('popping');
    void btn.offsetWidth;
    btn.classList.add('popping');
    setTimeout(() => btn.classList.remove('popping'), 520);
  }
  try {
    const data = await api('/api/settings', { method: 'POST', body: { snow_theme_enabled: on } });
    if (data && data.settings) state.settings = data.settings;
  } catch (err) {
    snow.setEnabled(!on, true);
    updateSnowButton();
    toast(err.message || 'ذخیره وضعیت تم زمستانی ناموفق بود.', 'err');
    return;
  }
  toast(on ? 'تم زمستانی روشن شد ❄️' : 'تم زمستانی خاموش شد.', on ? 'ok' : '');
}

function setTheme(theme, persist = true) {
  if (theme === 'dark') document.documentElement.dataset.theme = 'dark';
  else document.documentElement.removeAttribute('data-theme');
  if (persist) {
    try { localStorage.setItem('lecat_theme', theme); } catch (e) { /* ignore */ }
  }
  updateThemeButton();
}

function applyFontSize(size) {
  const allowed = ['small', 'medium', 'large'];
  const value = allowed.includes(size) ? size : 'medium';
  document.documentElement.dataset.fontSize = value;
}

async function changeFontSize() {
  const size = $('#font-size-select').value;
  applyFontSize(size);
  try {
    await api('/api/settings', { method: 'POST', body: { font_size: size } });
    if (state.settings) state.settings.font_size = size;
  } catch (err) {
    toast(err.message, 'err');
  }
}

function toggleTheme() {
  setTheme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark');
  const btn = $('#theme-toggle-btn');
  if (btn) {
    btn.classList.remove('popping');
    void btn.offsetWidth;
    btn.classList.add('popping');
    setTimeout(() => btn.classList.remove('popping'), 520);
  }
}

async function loadDataStats() {
  const box = $('#data-stats');
  if (!box) return;
  try {
    const data = await api('/api/data/stats');
    const s = data.stats || {};
    box.textContent = `${faNum(s.sources || 0)} منبع • ${faNum(s.cards || 0)} فلش‌کارت • ${faNum(s.sessions || 0)} گفتگو • ${faNum(s.notes || 0)} یادداشت`;
    renderStorageUsage(data.storage || {});
  } catch (err) {
    box.textContent = 'خواندن آمار ناموفق بود.';
  }
}

const OUTPUT_FILE_ICONS = {
  pdf: '📕', docx: '📘', pptx: '📙', xlsx: '📗', html: '🌐', htm: '🌐',
  apkg: '🃏', tsv: '📊', csv: '📊', json: '🧾', txt: '📝', md: '📝', zip: '🗜️',
  mp3: '🎵', wav: '🎵', png: '🖼️', jpg: '🖼️', jpeg: '🖼️',
};
const OUTPUT_CATEGORY_META = {
  summary: { label: 'خلاصه‌ها', icon: '📄', folder: 'خلاصه‌ها' },
  translation: { label: 'ترجمه', icon: '🌐', folder: 'ترجمه' },
  study_guide: { label: 'کمک‌آموزشی', icon: '📘', folder: 'کمک‌آموزشی' },
  presentation: { label: 'پاورپوینت‌ها', icon: '📊', folder: 'پاورپوینت‌ها' },
  podcast: { label: 'پادکست‌ها', icon: '🎧', folder: 'پادکست‌ها' },
  quiz: { label: 'آزمون‌ها', icon: '🧪', folder: 'آزمون‌ها' },
  flashcards: { label: 'فلش‌کارت‌ها', icon: '🃏', folder: 'فلش‌کارت‌ها' },
  plan: { label: 'برنامه مطالعه', icon: '🗓️', folder: 'برنامه مطالعه' },
  other: { label: 'سایر', icon: '📁', folder: 'سایر' },
};

async function loadOutputFiles() {
  const list = $('#output-files-list');
  const summary = $('#output-files-summary');
  if (!list) return;
  try {
    const data = await api('/api/output-files');
    const files = Array.isArray(data.files) ? data.files : [];
    state.outputFiles = files;
    state.outputFilesTotal = Number(data.total) || files.length;
    renderOutputFiles(files, state.outputFilesTotal);
  } catch (err) {
    if (summary) summary.textContent = '';
    list.innerHTML = `<p class="muted" style="margin:0">خواندن فایل‌های خروجی ناموفق بود: ${escapeHtml(err.message)}</p>`;
  }
}

function outputFileCategory(file) {
  if (file.category && OUTPUT_CATEGORY_META[file.category]) return file.category;
  const folder = String(file.folder || '').trim();
  const found = Object.entries(OUTPUT_CATEGORY_META).find(([, meta]) => meta.folder === folder);
  return found ? found[0] : 'other';
}

function renderOutputFiles(files, total = files.length) {
  const list = $('#output-files-list');
  const summary = $('#output-files-summary');
  if (!list) return;
  const totalSize = files.reduce((sum, f) => sum + (Number(f.size) || 0), 0);
  const groups = new Map();
  files.forEach((f) => {
    const cat = outputFileCategory(f);
    if (!groups.has(cat)) groups.set(cat, []);
    groups.get(cat).push(f);
  });
  if (summary) {
    summary.textContent = files.length
      ? `${faNum(total)} فایل خروجی در ${faNum(groups.size)} بخش • ${formatBytes(totalSize)}${total > files.length ? ' (نمایش جدیدترین‌ها)' : ''}`
      : 'هنوز فایل خروجی ذخیره نشده است.';
  }
  if (!files.length) {
    list.innerHTML = '<p class="muted" style="margin:0;line-height:1.9">با گرفتن خروجی از بخش‌های مختلف، فایل‌ها اینجا به تفکیک بخش نمایش داده می‌شوند تا بتوانی پوشه‌شان را باز کنی یا حذفشان کنی.</p>';
    return;
  }
  const order = ['summary', 'translation', 'study_guide', 'presentation', 'podcast', 'quiz', 'flashcards', 'plan', 'other'];
  list.innerHTML = order.filter((cat) => groups.has(cat)).map((cat) => {
    const meta = OUTPUT_CATEGORY_META[cat] || OUTPUT_CATEGORY_META.other;
    const items = groups.get(cat) || [];
    const groupSize = items.reduce((sum, f) => sum + (Number(f.size) || 0), 0);
    const rows = items.map((f) => {
      const ext = String(f.ext || '').toLowerCase();
      const icon = OUTPUT_FILE_ICONS[ext] || '📄';
      const dateTxt = formatJalaliDate(new Date(f.mtime));
      const subParts = String(f.rel_path || '').split('/');
      const place = subParts.length > 2 ? subParts.slice(1, -1).join(' / ') : (subParts.length === 2 ? '' : (f.folder || ''));
      return `<div class="output-file-row" data-output-row="${escapeHtml(f.path)}">
        <span class="output-file-icon">${icon}</span>
        <div class="output-file-main">
          <strong class="output-file-name">${escapeHtml(f.name)}</strong>
          ${place ? `<span class="output-file-path muted">${escapeHtml(place)}</span>` : ''}
        </div>
        <span class="output-file-meta muted">${formatBytes(f.size)}${dateTxt ? ` • ${escapeHtml(dateTxt)}` : ''}</span>
        <div class="output-file-actions">
          <button type="button" class="btn btn-ghost btn-sm" data-output-reveal>📂 پوشه</button>
          <button type="button" class="btn btn-danger-soft btn-sm" data-output-delete>حذف</button>
        </div>
      </div>`;
    }).join('');
    if (typeof state.outputGroupCollapsed[cat] !== 'boolean') state.outputGroupCollapsed[cat] = true;
    const collapsed = state.outputGroupCollapsed[cat];
    return `<section class="output-group${collapsed ? '' : ' open'}" data-output-group="${cat}">
      <div class="output-group-head">
        <span class="output-group-title"><span class="output-group-icon">${meta.icon}</span><strong>${meta.label}</strong></span>
        <div class="output-group-tools">
          <span class="muted">${faNum(items.length)} فایل • ${formatBytes(groupSize)}</span>
          <button type="button" class="btn btn-ghost btn-sm history-toggle output-group-toggle" data-output-toggle="${cat}">${collapsed ? 'نمایش لیست' : 'بستن لیست'}</button>
        </div>
      </div>
      <div class="output-group-list"${collapsed ? ' hidden' : ''}>${rows}</div>
    </section>`;
  }).join('');
}

function updateOutputGroupCollapse(cat) {
  const group = document.querySelector(`#output-files-list [data-output-group="${cat}"]`);
  if (!group) return;
  const collapsed = state.outputGroupCollapsed[cat] !== false;
  const listEl = group.querySelector('.output-group-list');
  const btn = group.querySelector('[data-output-toggle]');
  if (listEl) listEl.hidden = collapsed;
  if (btn) btn.textContent = collapsed ? 'نمایش لیست' : 'بستن لیست';
  group.classList.toggle('open', !collapsed);
}

function closeOutputGroupsOnLeave() {
  const groups = $$('#output-files-list [data-output-group]');
  let changed = false;
  groups.forEach((group) => {
    const cat = group.dataset.outputGroup || '';
    if (!cat) return;
    if (state.outputGroupCollapsed[cat] === false) changed = true;
    state.outputGroupCollapsed[cat] = true;
  });
  if (changed) groups.forEach((group) => updateOutputGroupCollapse(group.dataset.outputGroup || ''));
}

async function deleteOutputFile(fullPath, name) {
  const ok = await confirmDialog('حذف فایل خروجی', `فایل «${name}» از روی دیسک حذف شود؟`, 'حذف کن');
  if (!ok) return;
  try {
    await api('/api/output-files', { method: 'DELETE', body: { path: fullPath } });
    toast('فایل خروجی حذف شد.', 'ok');
    await loadOutputFiles();
  } catch (err) {
    toast(err.message, 'err');
    loadOutputFiles();
  }
}

function renderStorageUsage(st) {
  const totalEl = $('#storage-total');
  if (!totalEl) return;
  const total = Number(st.total) || 0;
  totalEl.textContent = formatBytes(total);
  const parts = [
    { cls: 'db', label: 'پایگاه‌داده', bytes: Number(st.database) || 0 },
    { cls: 'uploads', label: 'فایل‌های منابع', bytes: Number(st.uploads) || 0 },
    { cls: 'config', label: 'تنظیمات', bytes: Number(st.config) || 0 },
    { cls: 'other', label: 'سایر', bytes: Number(st.other) || 0 },
  ].filter((p) => p.bytes > 0);
  const bar = $('#storage-bar');
  if (bar) {
    bar.innerHTML = total > 0
      ? parts.map((p) => `<span class="storage-seg ${p.cls}" style="width:${((p.bytes / total) * 100).toFixed(2)}%"></span>`).join('')
      : '';
  }
  const legend = $('#storage-legend');
  if (legend) {
    legend.innerHTML = parts.length
      ? parts.map((p) => `<span class="storage-legend-item"><i class="storage-dot ${p.cls}"></i>${p.label}: ${formatBytes(p.bytes)}</span>`).join('')
      : '<span class="storage-legend-item">هنوز داده‌ای ذخیره نشده است.</span>';
  }
  const disk = $('#storage-disk');
  if (disk) {
    disk.textContent = st.disk_total
      ? `فضای آزاد دیسک: ${formatBytes(st.disk_free)} از ${formatBytes(st.disk_total)}`
      : '';
  }
}

async function resetSettings() {
  const ok = await confirmDialog(
    'بازنشانی تنظیمات',
    'کلید API، مدل، مسیر خروجی، پروکسی و همه تنظیمات به حالت پیش‌فرض برمی‌گردند. منابع، فلش‌کارت‌ها و گفتگوها حذف نمی‌شوند. ادامه می‌دهی؟',
    'بازنشانی کن'
  );
  if (!ok) return;
  try {
    const data = await api('/api/settings/reset', { method: 'POST', body: {} });
    state.settings = data.settings;
    try {
      localStorage.removeItem('lecat_theme');
      localStorage.removeItem('lecat_onboard_skipped');
      localStorage.removeItem('lecat_reminder_shown');
      localStorage.removeItem('lecat_setup_banner_never');
      localStorage.removeItem('lecat_sound_effects');
      localStorage.removeItem('lecat_daily_greeting');
      localStorage.removeItem('lecat_cursor_pack');
      localStorage.removeItem('lecat_snow_theme_v2');
    } catch (e) { /* ignore */ }
    state.reminderShownFor = null;
    state.dueBannerDismissed = false;
    state.setupBannerClosed = false;
    state.setupBannerNever = false;
    state.soundEnabled = true;
    applySettingsUI();
    const prefersDark = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches;
    setTheme(prefersDark ? 'dark' : 'light', false);
    applyFontSize('medium');
    toast('تنظیمات به حالت پیش‌فرض برگشت.', 'ok');
    loadDataStats();
    loadPlan();
    $('#test-result').hidden = true;
  } catch (err) {
    toast(err.message, 'err');
  }
}

async function clearData(kind) {
  const labels = {
    sources: 'همه منابع',
    cards: 'همه فلش‌کارت‌ها',
    sessions: 'همه گفتگوها',
    all: 'همه داده‌های مطالعه (منابع، فلش‌کارت‌ها و گفتگوها)',
  };
  const ok = await confirmDialog(
    'پاکسازی داده‌ها',
    `${labels[kind] || 'داده‌ها'} حذف شوند؟ این کار قابل بازگشت نیست. فایل‌های خروجی در پوشه خروجی حذف نمی‌شوند.`,
    'حذف کن'
  );
  if (!ok) return;
  const payload = kind === 'all'
    ? { sources: true, cards: true, sessions: true, all: true }
    : { [kind]: true };
  try {
    await api('/api/data/clear', { method: 'POST', body: payload });
    toast('پاکسازی انجام شد.', 'ok');
    if (payload.sources) {
      state.attachedSourceIds.clear();
      state.quizSelectedSources.clear();
      renderAttachedSources();
      await loadSources();
    }
    if (payload.cards) await loadCards();
    if (payload.sessions) {
      resetChat();
      await loadSessions();
    }
    loadDataStats();
    loadPlan();
  } catch (err) {
    toast(err.message, 'err');
  }
}

const PERSIAN_WEEKDAYS = ['یکشنبه', 'دوشنبه', 'سه‌شنبه', 'چهارشنبه', 'پنجشنبه', 'جمعه', 'شنبه'];

function localTodayISO() {
  return iranTodayISO();
}

function renderDashboard(d) {
  const stats = $('#dashboard-stats');
  const cardStats = d.cards || {};
  const quizzes = d.quizzes || {};
  stats.innerHTML = `
    <div class="dash-card gold">
      <span class="label">زنجیره روزانه</span>
      <div class="value">${faNum(d.streak || 0)} روز</div>
      <div class="sub">${d.reviewed_today ? 'امروز مرور کردی، ادامه بده!' : 'با یک مرور کوتاه شروع کن'}</div>
    </div>
    <div class="dash-card pink">
      <span class="label">مرور امروز</span>
      <div class="value">${faNum(d.reviewed_today || 0)}</div>
      <div class="sub">کارت مرورشده امروز</div>
    </div>
    <div class="dash-card">
      <span class="label">کل مرورها</span>
      <div class="value">${faNum(d.total_reviews || 0)}</div>
      <div class="sub">از ابتدا تا امروز</div>
    </div>
    <div class="dash-card green">
      <span class="label">کارت‌های مرورشده</span>
      <div class="value">${faNum(cardStats.learned || 0)}<span style="font-size: 0.8125rem;color:var(--muted)"> / ${faNum(cardStats.total || 0)}</span></div>
      <div class="sub">${faNum(cardStats.due || 0)} کارت سررسید</div>
    </div>
    <div class="dash-card">
      <span class="label">آزمون‌ها</span>
      <div class="value">${faNum(quizzes.count || 0)}</div>
      <div class="sub">میانگین ${faNum(Math.round(quizzes.avg_percent || 0))}٪ • ${faNum(d.wrong_questions || 0)} سوال غلط</div>
    </div>`;

  const chart = $('#week-chart');
  chart.innerHTML = '';
  const weekly = d.weekly || [];
  const max = Math.max(1, ...weekly.map((x) => x.count || 0));
  const todayISO = localTodayISO();
  weekly.forEach((day) => {
    const dObj = new Date(`${day.date}T00:00:00`);
    const label = PERSIAN_WEEKDAYS[dObj.getDay()] || day.date;
    const pct = day.count > 0 ? Math.max(8, Math.round((day.count / max) * 100)) : 4;
    const cell = document.createElement('div');
    cell.className = 'week-day';
    cell.innerHTML = `
      <span class="week-count">${faNum(day.count || 0)}</span>
      <div class="week-bar-wrap"><div class="week-bar ${day.date === todayISO ? 'today' : ''}" style="height:${pct}%"></div></div>
      <span class="week-label">${escapeHtml(label)}</span>`;
    chart.appendChild(cell);
  });
}

async function loadDashboard() {
  try {
    const data = await api('/api/dashboard');
    renderDashboard(data.dashboard);
  } catch (err) {
    toast(err.message, 'err');
  }
}

/* ===================== Study plan & reminders ===================== */
async function loadPlan() {
  try {
    const data = await api('/api/plan');
    state.plan = data.plan;
    renderPlan(data.plan);
    renderDueBanner(data.plan);
    maybeShowReminder(data.plan);
  } catch (err) {
    // Plan refresh is best-effort; keep the rest of the UI working.
  }
}

function renderPlan(plan) {
  const todayBox = $('#plan-today');
  const weekBox = $('#plan-week');
  if (!todayBox || !weekBox || !plan) return;
  const t = plan.today || {};
  const pct = Math.max(0, Math.min(100, Number(t.percent) || 0));
  const overdueTxt = t.overdue ? ` • ${faNum(t.overdue)} کارت عقب‌افتاده` : '';
  const hint = (t.due === 0 && (t.reviewed || 0) === 0)
    ? 'برای امروز کارت سررسیدی نداری؛ می‌توانی کارت جدید بسازی یا منبع جدیدی بخوانی.'
    : (pct >= 100 ? 'هدف امروز را کامل کردی! 🎉' : 'با مرور کارت‌های سررسید، هدف امروز را جلو ببر.');
  todayBox.innerHTML = `
    <div class="plan-today-head">
      <div>
        <strong>امروز: ${faNum(t.reviewed || 0)} از ${faNum(t.goal_cards || 0)} کارت</strong>
        <p class="muted">کارت سررسید امروز: ${faNum(t.due || 0)}${overdueTxt} • هدف زمانی: ${faNum(t.goal_minutes || 0)} دقیقه</p>
      </div>
      <button class="btn btn-primary btn-sm" id="plan-start-review-btn">${t.due > 0 ? 'شروع مرور امروز' : 'مرور کارت‌ها'}</button>
    </div>
    <div class="plan-progress"><span style="width:${pct}%"></span></div>
    <small class="muted">${hint}</small>`;
  const btn = $('#plan-start-review-btn');
  if (btn) btn.addEventListener('click', startDueReview);

  const days = plan.days || [];
  const todayDate = (plan.today && plan.today.date) || '';
  weekBox.innerHTML = days.map((day) => {
    const dt = new Date(`${day.date}T00:00:00`);
    const wd = PERSIAN_WEEKDAYS[dt.getDay()] || '';
    const dateTxt = formatJalaliDate(day.date, { short: true });
    const isToday = !!day.is_today || (!!todayDate && day.date === todayDate);
    const cls = `${isToday ? 'today' : ''} ${day.due > 0 ? 'has-due' : ''}`.trim();
    return `<div class="plan-day ${cls}">
      <span class="plan-day-name">${isToday ? 'امروز' : escapeHtml(wd)}</span>
      <span class="plan-day-date">${escapeHtml(dateTxt)}</span>
      <strong class="plan-day-count">${faNum(day.due || 0)}</strong>
      <span class="plan-day-label">کارت سررسید</span>
    </div>`;
  }).join('');
}

function renderDueBanner(plan) {
  const banner = $('#due-banner');
  if (!banner) return;
  const due = Number(plan?.today?.due) || 0;
  if (!due || state.dueBannerDismissed) {
    banner.hidden = true;
    return;
  }
  const overdue = Number(plan?.today?.overdue) || 0;
  $('#due-banner-text').textContent = `امروز ${faNum(due)} کارت برای مرور آماده است${overdue ? ` (${faNum(overdue)} کارت عقب‌افتاده)` : ''}.`;
  banner.hidden = false;
}

function showReminderNotification(plan) {
  const due = Number(plan?.today?.due) || 0;
  const body = `وقت مرور است! ${faNum(due)} کارت برای مرور آماده داری.`;
  playSound('reminder');
  toast(`⏰ ${body}`);
  state.dueBannerDismissed = false;
  renderDueBanner(plan);
  try {
    if (!('Notification' in window)) return;
    const fire = () => {
      try { new Notification('LeCat — یادآور مرور', { body }); } catch (e) { /* ignore */ }
    };
    if (Notification.permission === 'granted') {
      fire();
    } else if (Notification.permission !== 'denied') {
      Notification.requestPermission().then((perm) => {
        if (perm === 'granted') fire();
      }).catch(() => {});
    }
  } catch (e) { /* ignore */ }
}

function maybeShowReminder(plan) {
  const rem = plan?.reminder || {};
  if (!rem.enabled || !rem.time) return;
  const todayISO = plan?.today?.date || localTodayISO();
  const persistedShown = (state.settings && state.settings.reminder_shown_date) || '';
  if (state.reminderShownFor === todayISO || persistedShown === todayISO) return;
  const parts = String(rem.time).split(':').map(Number);
  if (parts.length < 2 || !Number.isFinite(parts[0]) || !Number.isFinite(parts[1])) return;
  const nowParts = iranDateParts();
  const nowMin = nowParts.hour * 60 + nowParts.minute;
  if (nowMin < parts[0] * 60 + parts[1]) return;
  if ((Number(plan?.today?.due) || 0) <= 0) return;
  state.reminderShownFor = todayISO;
  if (state.settings) state.settings.reminder_shown_date = todayISO;
  api('/api/settings', { method: 'POST', body: { reminder_shown_date: todayISO } })
    .then((data) => { if (data.settings) state.settings = data.settings; })
    .catch(() => {});
  showReminderNotification(plan);
}

function ensureNotificationPermission() {
  try {
    if ('Notification' in window && Notification.permission === 'default') {
      Notification.requestPermission().catch(() => {});
    }
  } catch (e) { /* ignore */ }
}

async function startDueReview() {
  switchView('cards');
  await loadCards();
  const hasDue = state.cards.some((c) => new Date(c.due_at).getTime() <= Date.now());
  if (!hasDue) {
    toast('الان کارت سررسیدی نداری.', 'ok');
    return;
  }
  startReview();
}

/* ===================== Global search ===================== */
let searchSeq = 0;
let searchDebounce = null;

function escapeRegExp(text) {
  return String(text).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

function highlightMatch(text, query) {
  const escaped = escapeHtml(text || '');
  const q = (query || '').trim();
  if (!q) return escaped;
  try {
    const re = new RegExp(`(${escapeRegExp(escapeHtml(q))})`, 'gi');
    return escaped.replace(re, '<mark>$1</mark>');
  } catch (e) {
    return escaped;
  }
}

function openSearchModal() {
  openModal('جستجوی سراسری', `
    <div class="search-box">
      <input id="global-search-input" class="input" placeholder="جستجو در منابع، فلش‌کارت‌ها و گفتگوها… (حداقل ۲ حرف)" autocomplete="off">
    </div>
    <div class="search-results" id="global-search-results">
      <div class="search-empty">عبارتی برای جستجو بنویس تا در همه بخش‌ها بگردم.</div>
    </div>`, [{ label: 'بستن', cls: 'btn-ghost', onClick: closeModal }], { wide: true });

  const input = $('#global-search-input');
  const results = $('#global-search-results');
  setTimeout(() => input.focus(), 80);

  const runSearch = async (query) => {
    const seq = ++searchSeq;
    results.innerHTML = '<div class="search-empty"><span class="spinner"></span> در حال جستجو…</div>';
    try {
      const data = await api(`/api/search?q=${encodeURIComponent(query)}`);
      if (seq !== searchSeq) return;
      renderSearchResults(data, query);
    } catch (err) {
      if (seq !== searchSeq) return;
      results.innerHTML = `<div class="search-empty">${escapeHtml(err.message)}</div>`;
    }
  };

  input.addEventListener('input', () => {
    clearTimeout(searchDebounce);
    const q = input.value.trim();
    if (q.length < 2) {
      searchSeq += 1;
      results.innerHTML = q.length === 0
        ? '<div class="search-empty">عبارتی برای جستجو بنویس تا در همه بخش‌ها بگردم.</div>'
        : '<div class="search-empty">حداقل ۲ حرف بنویس تا جستجو شروع شود.</div>';
      return;
    }
    searchDebounce = setTimeout(() => runSearch(q), 280);
  });

  results.addEventListener('click', (ev) => {
    const item = ev.target.closest('.search-item');
    if (!item) return;
    if (item.dataset.searchSource) {
      const id = Number(item.dataset.searchSource);
      closeModal();
      switchView('library');
      openSourcePreview(id);
    } else if (item.dataset.searchCard) {
      closeModal();
      switchView('cards');
    } else if (item.dataset.searchSession) {
      const id = Number(item.dataset.searchSession);
      closeModal();
      switchView('chat');
      openSession(id);
    }
  });
}

function renderSearchResults(data, query) {
  const box = $('#global-search-results');
  const res = data.results || {};
  const parts = [];
  if ((res.sources || []).length) {
    parts.push(`<div class="search-group"><h4>منابع</h4>${res.sources.map((s) => `
      <button type="button" class="search-item" data-search-source="${s.source_id}">
        <span class="title">${highlightMatch(s.title, query)} <span class="muted">• صفحه ${faNum(s.page)}</span></span>
        <span class="snippet">${highlightMatch(s.snippet, query)}</span>
      </button>`).join('')}</div>`);
  }
  if ((res.cards || []).length) {
    parts.push(`<div class="search-group"><h4>فلش‌کارت‌ها</h4>${res.cards.map((c) => `
      <button type="button" class="search-item" data-search-card="${c.id}">
        <span class="title">${highlightMatch(c.front, query)}</span>
        <span class="snippet">${highlightMatch(c.back, query)}${c.tags ? ` • ${escapeHtml(c.tags)}` : ''}</span>
      </button>`).join('')}</div>`);
  }
  if ((res.sessions || []).length) {
    parts.push(`<div class="search-group"><h4>گفتگوها</h4>${res.sessions.map((s) => `
      <button type="button" class="search-item" data-search-session="${s.session_id}">
        <span class="title">${highlightMatch(s.title, query)}</span>
        <span class="snippet">${highlightMatch(s.snippet, query)}</span>
      </button>`).join('')}</div>`);
  }
  box.innerHTML = parts.length
    ? parts.join('')
    : `<div class="search-empty">نتیجه‌ای برای «${escapeHtml(query)}» پیدا نشد.</div>`;
}

/* ===================== Pomodoro timer ===================== */
const pomodoro = {
  mode: 'focus',
  focusMin: 25,
  breakMin: 5,
  remaining: 25 * 60,
  running: false,
  timerId: null,
};

function formatClock(totalSeconds) {
  const seconds = Math.max(0, Math.floor(totalSeconds));
  const m = String(Math.floor(seconds / 60)).padStart(2, '0');
  const s = String(seconds % 60).padStart(2, '0');
  return `${faNum(m)}:${faNum(s)}`;
}

function pomodoroDuration(mode) {
  return (mode === 'focus' ? pomodoro.focusMin : pomodoro.breakMin) * 60;
}

const POMODORO_RING_R = 96;
const POMODORO_RING_C = 2 * Math.PI * POMODORO_RING_R;

function updatePomodoroUI() {
  const label = $('#pomodoro-label');
  if (label) label.textContent = formatClock(pomodoro.remaining);
  const timeEl = $('#pomodoro-time');
  if (timeEl) timeEl.textContent = formatClock(pomodoro.remaining);
  const modeEl = $('#pomodoro-mode-text');
  if (modeEl) modeEl.textContent = pomodoro.mode === 'focus' ? 'زمان تمرکز' : 'زمان استراحت';
  const toggleBtn = $('#pomodoro-toggle-btn');
  if (toggleBtn) toggleBtn.textContent = pomodoro.running ? 'توقف موقت' : 'شروع';
  const switchBtn = $('#pomodoro-switch-btn');
  if (switchBtn) switchBtn.textContent = pomodoro.mode === 'focus' ? 'رفتن به استراحت' : 'رفتن به تمرکز';
  const box = $('#pomodoro-box');
  if (box) {
    box.classList.toggle('running', pomodoro.running);
    box.dataset.mode = pomodoro.mode;
  }
  const total = Math.max(1, pomodoroDuration(pomodoro.mode));
  const frac = Math.max(0, Math.min(1, pomodoro.remaining / total));
  const ring = $('#pomodoro-ring-progress');
  if (ring) {
    ring.setAttribute('stroke-dasharray', POMODORO_RING_C.toFixed(2));
    ring.setAttribute('stroke-dashoffset', (POMODORO_RING_C * (1 - frac)).toFixed(2));
    ring.setAttribute('stroke', pomodoro.mode === 'focus' ? 'url(#pomodoro-grad-focus)' : 'url(#pomodoro-grad-break)');
  }
  const stateEl = $('#pomodoro-state-text');
  if (stateEl) {
    if (pomodoro.running) stateEl.textContent = pomodoro.mode === 'focus' ? 'در حال تمرکز…' : 'در حال استراحت…';
    else if (pomodoro.remaining < total) stateEl.textContent = 'متوقف شده';
    else stateEl.textContent = 'آماده شروع';
  }
  const chip = $('#pomodoro-btn');
  if (chip) {
    chip.classList.toggle('running', pomodoro.running);
    chip.classList.toggle('break', pomodoro.mode === 'break');
    chip.title = pomodoro.running
      ? `${pomodoro.mode === 'focus' ? 'در حال تمرکز' : 'در حال استراحت'} — ${formatClock(pomodoro.remaining)}`
      : 'تایمر پومودورو';
  }
}

function playPomodoroBeep() {
  playSound('pomodoro');
}

function stopPomodoroTimer() {
  if (pomodoro.timerId) {
    clearInterval(pomodoro.timerId);
    pomodoro.timerId = null;
  }
  pomodoro.running = false;
}

function pomodoroFinish() {
  stopPomodoroTimer();
  const finishedMode = pomodoro.mode;
  playPomodoroBeep();
  if (finishedMode === 'focus') {
    toast('زمان تمرکز تمام شد! چند دقیقه استراحت کن.', 'ok');
    pomodoro.mode = 'break';
  } else {
    toast('استراحت تمام شد! آماده ادامه مطالعه هستی.', 'ok');
    pomodoro.mode = 'focus';
  }
  pomodoro.remaining = pomodoroDuration(pomodoro.mode);
  updatePomodoroUI();
  try {
    if ('Notification' in window && Notification.permission === 'granted') {
      new Notification('LeCat', { body: finishedMode === 'focus' ? 'زمان استراحت است!' : 'برگرد به مطالعه!' });
    }
  } catch (e) { /* ignore */ }
}

function pomodoroToggle() {
  if (pomodoro.running) {
    stopPomodoroTimer();
    updatePomodoroUI();
    return;
  }
  if (pomodoro.remaining <= 0) pomodoro.remaining = pomodoroDuration(pomodoro.mode);
  pomodoro.running = true;
  pomodoro.timerId = setInterval(() => {
    pomodoro.remaining -= 1;
    if (pomodoro.remaining <= 0) {
      pomodoro.remaining = 0;
      updatePomodoroUI();
      pomodoroFinish();
    } else {
      updatePomodoroUI();
    }
  }, 1000);
  updatePomodoroUI();
}

function pomodoroReset() {
  stopPomodoroTimer();
  pomodoro.remaining = pomodoroDuration(pomodoro.mode);
  updatePomodoroUI();
}

function pomodoroSwitchMode() {
  stopPomodoroTimer();
  pomodoro.mode = pomodoro.mode === 'focus' ? 'break' : 'focus';
  pomodoro.remaining = pomodoroDuration(pomodoro.mode);
  updatePomodoroUI();
}

function openPomodoroModal() {
  openModal('🍅 تایمر پومودورو', `
    <div class="pomodoro-box" id="pomodoro-box" data-mode="focus">
      <div class="pomodoro-orb">
        <svg class="pomodoro-ring" viewBox="0 0 220 220" aria-hidden="true">
          <defs>
            <linearGradient id="pomodoro-grad-focus" x1="0%" y1="0%" x2="100%" y2="100%">
              <stop offset="0%" stop-color="#ffcf5c"/>
              <stop offset="55%" stop-color="#f5b82e"/>
              <stop offset="100%" stop-color="#ff7a59"/>
            </linearGradient>
            <linearGradient id="pomodoro-grad-break" x1="0%" y1="0%" x2="100%" y2="100%">
              <stop offset="0%" stop-color="#7ee0c0"/>
              <stop offset="55%" stop-color="#35a06b"/>
              <stop offset="100%" stop-color="#2b7bb9"/>
            </linearGradient>
          </defs>
          <circle class="pomodoro-ring-track" cx="110" cy="110" r="96"/>
          <circle class="pomodoro-ring-progress" id="pomodoro-ring-progress" cx="110" cy="110" r="96"/>
        </svg>
        <div class="pomodoro-center">
          <div class="pomodoro-mode" id="pomodoro-mode-text">زمان تمرکز</div>
          <div class="pomodoro-time" id="pomodoro-time">۲۵:۰۰</div>
          <div class="pomodoro-state" id="pomodoro-state-text">آماده شروع</div>
        </div>
      </div>
      <div class="pomodoro-actions">
        <button class="btn btn-primary" id="pomodoro-toggle-btn">شروع</button>
        <button class="btn btn-soft" id="pomodoro-reset-btn">ریست</button>
        <button class="btn btn-soft" id="pomodoro-switch-btn">رفتن به استراحت</button>
      </div>
      <p class="muted pomodoro-hint">۲۵ دقیقه تمرکز، ۵ دقیقه استراحت. تایمر در نوار بالا هم دیده می‌شود و در پس‌زمینه کار می‌کند.</p>
    </div>`, [{ label: 'بستن', cls: 'btn-ghost', onClick: closeModal }], {
    onOpen: () => {
      $('#pomodoro-toggle-btn').addEventListener('click', pomodoroToggle);
      $('#pomodoro-reset-btn').addEventListener('click', pomodoroReset);
      $('#pomodoro-switch-btn').addEventListener('click', pomodoroSwitchMode);
      updatePomodoroUI();
    },
  });
}

/* ===================== Backup & restore ===================== */
function downloadBackup() {
  toast('در حال آماده‌سازی فایل پشتیبان…');
  const a = document.createElement('a');
  a.href = '/api/backup';
  a.download = 'lecat-backup.zip';
  document.body.appendChild(a);
  a.click();
  a.remove();
}

async function restoreBackupFile(file) {
  const btn = $('#restore-backup-btn');
  const original = btn.textContent;
  btn.disabled = true;
  btn.innerHTML = '<span class="spinner"></span> بازیابی…';
  try {
    if (file.size > 150 * 1024 * 1024) throw new Error('حجم فایل پشتیبان بیشتر از ۱۵۰ مگابایت است.');
    const base64 = await fileToBase64(file);
    const data = await api('/api/backup/restore', {
      method: 'POST',
      body: { filename: file.name, content_base64: base64 },
    });
    state.attachedSourceIds.clear();
    state.quizSelectedSources.clear();
    await Promise.all([loadSettings(), loadSources(), loadCards(), loadSessions()]);
    resetChat();
    refreshQuizSources();
    loadWrongQuestions();
    loadDataStats();
    loadDashboard();
    loadPlan();
    if (data.settings) {
      state.settings = data.settings;
      applySettingsUI();
    }
    toast('بازیابی از پشتیبان با موفقیت انجام شد.', 'ok');
  } catch (err) {
    toast(err.message, 'err');
  } finally {
    btn.disabled = false;
    btn.textContent = original;
  }
}

/* ===================== Settings ===================== */
const PROVIDER_UI = {
  gemini: {
    label: 'Gemini',
    keyLabel: 'کلید API گوگل (Gemini)',
    placeholder: 'AIza…',
    hint: 'گفتگو، خلاصه، فلش‌کارت، آزمون و OCR با Gemini انجام می‌شود.',
    keyHelp: 'کلید را از <a href="https://aistudio.google.com/app/apikey" target="_blank" rel="noopener">Google AI Studio</a> به‌صورت رایگان دریافت کن.',
  },
  openai: {
    label: 'OpenAI',
    keyLabel: 'کلید API OpenAI',
    placeholder: 'sk-…',
    hint: 'گفتگو، خلاصه، فلش‌کارت و آزمون با مدل‌های OpenAI انجام می‌شود.',
    keyHelp: 'کلید را از <a href="https://platform.openai.com/api-keys" target="_blank" rel="noopener">platform.openai.com/api-keys</a> بساز.',
  },
  openrouter: {
    label: 'OpenRouter',
    keyLabel: 'کلید API OpenRouter',
    placeholder: 'sk-or-…',
    hint: 'دسترسی به مدل‌های مختلف از طریق OpenRouter؛ مدل‌های رایگان با پسوند free در لیست اول هستند.',
    keyHelp: 'کلید را از <a href="https://openrouter.ai/keys" target="_blank" rel="noopener">openrouter.ai/keys</a> بساز.',
  },
  anthropic: {
    label: 'Claude (Anthropic)',
    keyLabel: 'کلید API Claude (Anthropic)',
    placeholder: 'sk-ant-…',
    hint: 'گفتگو، خلاصه، فلش‌کارت و آزمون با مدل‌های Claude انجام می‌شود.',
    keyHelp: 'کلید را از <a href="https://console.anthropic.com/settings/keys" target="_blank" rel="noopener">console.anthropic.com/settings/keys</a> بساز.',
  },
  deepseek: {
    label: 'DeepSeek',
    keyLabel: 'کلید API DeepSeek',
    placeholder: 'sk-…',
    hint: 'گفتگو، خلاصه، فلش‌کارت و آزمون با مدل‌های DeepSeek انجام می‌شود.',
    keyHelp: 'کلید را از <a href="https://platform.deepseek.com/api_keys" target="_blank" rel="noopener">platform.deepseek.com/api_keys</a> بساز.',
  },
  groq: {
    label: 'Groq',
    keyLabel: 'کلید API Groq',
    placeholder: 'gsk_…',
    hint: 'گفتگو، خلاصه، فلش‌کارت و آزمون با مدل‌های Groq انجام می‌شود.',
    keyHelp: 'کلید را از <a href="https://console.groq.com/keys" target="_blank" rel="noopener">console.groq.com/keys</a> بساز.',
  },
  xai: {
    label: 'xAI (Grok)',
    keyLabel: 'کلید API xAI (Grok)',
    placeholder: 'xai-…',
    hint: 'گفتگو، خلاصه، فلش‌کارت و آزمون با مدل‌های Grok انجام می‌شود.',
    keyHelp: 'کلید را از <a href="https://console.x.ai/" target="_blank" rel="noopener">console.x.ai</a> بساز.',
  },
  mistral: {
    label: 'Mistral',
    keyLabel: 'کلید API Mistral',
    placeholder: 'کلید API Mistral',
    hint: 'گفتگو، خلاصه، فلش‌کارت و آزمون با مدل‌های Mistral انجام می‌شود.',
    keyHelp: 'کلید را از <a href="https://console.mistral.ai/api-keys/" target="_blank" rel="noopener">console.mistral.ai/api-keys</a> بساز.',
  },
  requesty: {
    label: 'Requesty',
    keyLabel: 'کلید API Requesty',
    placeholder: 'rqsty-sk-…',
    hint: 'درگاه سازگار با OpenAI؛ بدون نیاز به کارت بانکی.',
    keyHelp: 'در <a href="https://app.requesty.ai/sign-up" target="_blank" rel="noopener">app.requesty.ai</a> ثبت‌نام کن و کلید را از <a href="https://app.requesty.ai/api-keys" target="_blank" rel="noopener">صفحه API Keys</a> بساز.',
  },
  tokenrouter: {
    label: 'TokenRouter',
    keyLabel: 'کلید API TokenRouter',
    placeholder: 'کلید API TokenRouter',
    hint: 'درگاه سازگار با OpenAI؛ مدل رایگان DeepSeek دارد.',
    keyHelp: 'در <a href="https://www.tokenrouter.com/" target="_blank" rel="noopener">tokenrouter.com</a> ثبت‌نام کن و کلید را از <a href="https://www.tokenrouter.com/console/token" target="_blank" rel="noopener">صفحه API Keys</a> بساز.',
  },
  freepi: {
    label: 'Freepi',
    keyLabel: 'کلید API Freepi',
    placeholder: 'کلید API Freepi',
    hint: 'درگاه سازگار با OpenAI؛ مدل DeepSeek V4.1 Flash. بار اول در گفتگو ممکن است تایید رضایت (I agree) لازم باشد.',
    keyHelp: 'در <a href="https://freepi.ai/" target="_blank" rel="noopener">freepi.ai</a> وارد شو و کلید را از <a href="https://freepi.ai/dashboard/api" target="_blank" rel="noopener">صفحه API Keys</a> بگیر.',
  },
  megaseek: {
    label: 'MegaSeek',
    keyLabel: 'کلید API MegaSeek',
    placeholder: 'msk-…',
    hint: 'درگاه سازگار با OpenAI؛ ۱۰۰ میلیون توکن رایگان روزانه با مدل DeepSeek V4.1 Flash.',
    keyHelp: 'در <a href="https://megaseek.dev/" target="_blank" rel="noopener">megaseek.dev</a> ثبت‌نام کن و کلید رایگان را از <a href="https://megaseek.dev/dashboard#keys" target="_blank" rel="noopener">صفحه API Keys</a> بگیر.',
  },
  ollama: { label: 'Ollama (محلی و آفلاین)', hint: 'مدل‌های محلی Ollama روی همین سیستم اجرا می‌شوند.', keyHelp: '' },
};
const OLLAMA_DEFAULT_URL = 'http://127.0.0.1:11434/v1';

function currentProviderTab() {
  return state.settings && state.settings.provider === 'ollama' ? 'ollama' : 'online';
}

function setProviderTabUI(tab) {
  const isOllama = tab === 'ollama';
  const onlinePanel = $('#provider-online-panel');
  const ollamaPanel = $('#provider-ollama-panel');
  if (onlinePanel) onlinePanel.hidden = isOllama;
  if (ollamaPanel) ollamaPanel.hidden = !isOllama;
  $$('.provider-tab').forEach((btn) => btn.classList.toggle('active', btn.dataset.providerTab === tab));
}

function fillModelSelect(select, models, current, opts = {}) {
  if (!select) return;
  const emptyLabel = opts.emptyLabel || '— کلید API را وارد کن تا مدل‌ها خودکار دریافت شوند —';
  const keepMissingCurrent = opts.keepMissingCurrent !== false;
  const ids = Array.from(new Set((Array.isArray(models) ? models : []).map(String).filter(Boolean)));
  if (keepMissingCurrent && current && !ids.includes(current)) ids.unshift(current);
  if (!ids.length) {
    select.innerHTML = `<option value="">${escapeHtml(emptyLabel)}</option>`;
    select.disabled = true;
    select.value = '';
    return;
  }
  select.disabled = false;
  select.innerHTML = ids.map((id) => `<option value="${escapeHtml(id)}">${escapeHtml(id)}</option>`).join('');
  select.value = current && ids.includes(current) ? current : ids[0];
}

async function loadSettings() {
  const data = await api('/api/settings');
  state.settings = data.settings;
  applySettingsUI();
  return state.settings;
}

function applySettingsUI() {
  const s = state.settings;
  if (!s) return;
  const provider = s.provider || 'gemini';
  const isOllama = provider === 'ollama';
  if (!isOllama) {
    state.onlineProvider = provider;
    state.onlineBaseUrl = s.base_url || '';
  } else if (!state.onlineProvider) {
    state.onlineProvider = s.online_provider || 'gemini';
  }
  const onlineProvider = state.onlineProvider || s.online_provider || 'gemini';
  const meta = PROVIDER_UI[onlineProvider] || PROVIDER_UI.gemini;
  setProviderTabUI(isOllama ? 'ollama' : 'online');

  const providerSelect = $('#provider-select');
  if (providerSelect) {
    if (!Array.from(providerSelect.options).some((o) => o.value === onlineProvider)) {
      const opt = document.createElement('option');
      opt.value = onlineProvider;
      opt.textContent = meta.label || onlineProvider;
      providerSelect.appendChild(opt);
    }
    providerSelect.value = onlineProvider;
  }
  const providerHint = $('#provider-hint');
  if (providerHint) providerHint.textContent = isOllama ? '' : (meta.hint || '');
  const keyLabel = $('#api-key-label');
  if (keyLabel) keyLabel.textContent = meta.keyLabel || 'کلید API';
  const keyHelp = $('#key-help');
  if (keyHelp) keyHelp.innerHTML = meta.keyHelp || '';
  const chip = $('#status-chip');
  const chipText = $('#status-chip-text');
  if (chip && chipText) {
    if (!isOllama && s.has_key) {
      chip.classList.add('ok'); chip.classList.remove('warn');
      chipText.textContent = `متصل به ${s.provider_label || meta.label || onlineProvider}`;
    } else if (isOllama) {
      chip.classList.add('ok'); chip.classList.remove('warn');
      chipText.textContent = 'Ollama (محلی و آفلاین)';
    } else {
      chip.classList.add('warn'); chip.classList.remove('ok');
      chipText.textContent = 'کلید API لازم است';
    }
  }
  const keyInput = $('#api-key-input');
  if (keyInput) {
    keyInput.value = '';
    keyInput.type = 'password';
    delete keyInput.dataset.revealed;
    const toggleBtn = $('#toggle-key-btn');
    if (toggleBtn) toggleBtn.textContent = 'نمایش';
    keyInput.placeholder = (!isOllama && s.has_key) ? `ذخیره‌شده: ${s.key_masked}` : (meta.placeholder || 'کلید API را وارد کن…');
  }
  const keyStatus = $('#key-status-hint');
  if (keyStatus) {
    if (isOllama) keyStatus.textContent = 'در حالت Ollama محلی به کلید API نیازی نیست.';
    else if (s.has_key && !isOllama) keyStatus.textContent = `کلید ذخیره‌شده روی این دستگاه: ${s.key_masked}`;
    else keyStatus.textContent = meta.keyHelp ? '' : 'هنوز کلیدی ذخیره نشده است.';
  }
  const modelSelect = $('#model-input');
  if (modelSelect) {
    const models = s.available_models || [];
    fillModelSelect(modelSelect, (isOllama || !s.has_key) ? [] : models, (isOllama || !s.has_key) ? '' : (s.model || ''));
    const hint = $('#models-hint');
    if (hint) {
      if (isOllama) hint.textContent = '';
      else if (models.length) hint.textContent = `${faNum(models.length)} مدل از سرویس ${s.provider_label || meta.label || onlineProvider} دریافت شد؛ می‌توانی مدل دلخواهت را انتخاب کنی.`;
      else if (s.has_key) hint.textContent = `لیست مدل‌های ${s.provider_label || meta.label || onlineProvider} به‌صورت خودکار دریافت می‌شود…`;
      else hint.textContent = 'بعد از ذخیره کلید، لیست مدل‌های مجاز به‌صورت خودکار از سرویس‌دهنده دریافت می‌شود.';
    }
  }
  const ollamaBase = $('#ollama-base-url-input');
  if (ollamaBase) {
    if (isOllama) {
      const val = (s.base_url || '').trim() || OLLAMA_DEFAULT_URL;
      ollamaBase.value = val;
      state.ollamaBaseUrl = val;
    } else if (!ollamaBase.value.trim()) {
      ollamaBase.value = state.ollamaBaseUrl || OLLAMA_DEFAULT_URL;
    }
  }
  const ollamaModel = $('#ollama-model-input');
  if (ollamaModel) {
    fillModelSelect(
      ollamaModel,
      isOllama ? (s.available_models || []) : (state.ollamaModels || []),
      isOllama ? (s.model || '') : (state.ollamaModel || ''),
      { emptyLabel: '— مدل محلی نصب نشده —', keepMissingCurrent: false }
    );
    const ohint = $('#ollama-models-hint');
    if (ohint) {
      ohint.textContent = isOllama && (s.available_models || []).length
        ? `${faNum((s.available_models || []).length)} مدل محلی از Ollama دریافت شد.`
        : 'برای دریافت مدل‌های نصب‌شده، «بروزرسانی مدل‌ها» را بزن.';
    }
  }
  if (!isOllama && s.has_key && !(s.available_models || []).length && !state.modelsAutoFetch) {
    state.modelsAutoFetch = true;
    setTimeout(async () => {
      try {
        await fetchAvailableModels(true);
      } catch (e) { /* ignore */ }
      state.modelsAutoFetch = false;
    }, 250);
  }
  const outputInput = $('#output-dir-input');
  if (outputInput) {
    outputInput.value = s.output_dir || '';
    outputInput.placeholder = s.default_output_dir || 'پوشه پیش‌فرض برنامه';
  }
  const userNameInput = $('#user-name-input');
  if (userNameInput) userNameInput.value = s.user_name || '';
  const emptyChatTitle = document.querySelector('#empty-chat h2');
  if (emptyChatTitle) {
    const uname = getUserName('');
    emptyChatTitle.textContent = uname ? `سلام ${uname}! من LeCat هستم 🐱` : 'سلام! من LeCat هستم 🐱';
  }
  const proxyInput = $('#proxy-input');
  if (proxyInput) proxyInput.value = s.proxy || '';
  const baseInput = $('#base-url-input');
  if (baseInput) baseInput.value = isOllama ? (state.onlineBaseUrl || '') : (s.base_url || '');
  const fontSize = s.font_size || 'medium';
  const fontSelect = $('#font-size-select');
  if (fontSelect) fontSelect.value = fontSize;
  applyFontSize(fontSize);
  const serverCursorPack = ['kitty', 'klein', 'off'].includes(s.cursor_pack) ? s.cursor_pack : 'kitty';
  if (window.LeCatCursor && window.LeCatCursor.getPack() !== serverCursorPack) {
    window.LeCatCursor.setPack(serverCursorPack, false);
  }
  const cursorPackSelect = $('#cursor-pack-select');
  if (cursorPackSelect) cursorPackSelect.value = serverCursorPack;
  const snowCtl = snowController();
  if (snowCtl) snowCtl.setEnabled(s.snow_theme_enabled !== false, false);
  updateSnowButton();
  const reminderEnabled = $('#reminder-enabled');
  if (reminderEnabled) reminderEnabled.checked = !!s.reminder_enabled;
  state.reminderShownFor = s.reminder_shown_date || '';
  const reminderTime = $('#reminder-time');
  if (reminderTime) reminderTime.value = s.reminder_time || '20:00';
  const planCards = $('#plan-daily-cards');
  if (planCards) planCards.value = s.plan_daily_cards || 20;
  const planMinutes = $('#plan-daily-minutes');
  if (planMinutes) planMinutes.value = s.plan_daily_minutes || 30;
  const dailyGreeting = $('#daily-greeting-enabled');
  if (dailyGreeting) dailyGreeting.checked = s.daily_greeting_enabled !== false;
  const autoRead = $('#auto-read-enabled');
  if (autoRead) autoRead.checked = !!s.auto_read_enabled;
  const autoReadResults = $('#auto-read-results-enabled');
  if (autoReadResults) autoReadResults.checked = s.auto_read_results !== false;
  const autoReadQuizQa = $('#auto-read-quiz-qa-enabled');
  if (autoReadQuizQa) autoReadQuizQa.checked = !!s.auto_read_quiz_qa;
  const soundToggle = $('#sound-effects-enabled');
  if (soundToggle) soundToggle.checked = !!state.soundEnabled;
  const gammaInput = $('#gamma-settings-key-input');
  if (gammaInput) {
    gammaInput.value = '';
    gammaInput.type = 'password';
    delete gammaInput.dataset.revealed;
    gammaInput.placeholder = s.has_gamma_key ? `ذخیره‌شده: ${s.gamma_key_masked}` : 'sk-gamma-…';
    const gammaToggleBtn = $('#toggle-gamma-key-btn');
    if (gammaToggleBtn) gammaToggleBtn.textContent = 'نمایش';
  }
  const gammaHint = $('#gamma-key-hint');
  if (gammaHint) {
    gammaHint.textContent = s.has_gamma_key
      ? `کلید Gamma ذخیره‌شده روی این دستگاه: ${s.gamma_key_masked}`
      : 'هنوز کلید API گاما ذخیره نشده است.';
  }
  const clearGammaBtn = $('#clear-gamma-key-btn');
  if (clearGammaBtn) clearGammaBtn.hidden = !s.has_gamma_key;
  renderTtsControls();
  renderVoiceSttSettings();
  const dataDir = $('#about-data-dir');
  if (dataDir) dataDir.textContent = s.data_dir || '—';
  const outDir = $('#about-output-dir');
  if (outDir) outDir.textContent = s.output_dir || '—';
  const ver = $('#about-version');
  if (ver) ver.textContent = s.version || '1.3.2';
  const sidebarVer = $('#sidebar-version');
  if (sidebarVer && s.version) sidebarVer.textContent = `LeCat v${s.version}`;
  const testBadge = $('#test-build-badge');
  if (testBadge) testBadge.hidden = !s.test_build;
  if (s.test_build && s.version) {
    document.title = `LeCat ${s.version} — نسخه آزمایشی`;
  }
  renderSetupBanner();
  renderUpdateAll();
}

async function changeProvider() {
  const select = $('#provider-select');
  if (!select) return;
  const provider = select.value;
  const meta = PROVIDER_UI[provider] || PROVIDER_UI.gemini;
  state.modelsAutoFetch = false;
  try {
    await api('/api/settings', { method: 'POST', body: { provider } });
    state.onlineProvider = provider;
    await loadSettings();
    loadTtsStatus(true);
    toast(`سرویس‌دهنده به ${meta.label || provider} تغییر کرد.`, 'ok');
  } catch (err) {
    toast(err.message, 'err');
    await loadSettings();
  }
}

async function switchProviderTab(tab) {
  const current = currentProviderTab();
  if (tab === current) return;
  state.modelsAutoFetch = false;
  try {
    if (tab === 'ollama') {
      const base = (($('#ollama-base-url-input') && $('#ollama-base-url-input').value.trim()) || OLLAMA_DEFAULT_URL).replace(/\/+$/, '');
      await api('/api/settings', { method: 'POST', body: { provider: 'ollama', base_url: base } });
    } else {
      const target = state.onlineProvider || 'gemini';
      await api('/api/settings', { method: 'POST', body: { provider: target } });
    }
    await loadSettings();
    loadTtsStatus(true);
    if (tab === 'ollama') {
      await fetchOllamaModels(true).catch(() => {});
    }
  } catch (err) {
    toast(err.message, 'err');
    await loadSettings();
  }
}

function isProviderReady() {
  const s = state.settings;
  if (!s) return false;
  if (s.needs_key === false) return true;
  return !!s.has_key;
}

function autoReadEnabled() {
  return !!(state.settings && state.settings.auto_read_enabled);
}

function autoReadResultsEnabled() {
  return !(state.settings && state.settings.auto_read_results === false);
}

function autoReadQuizQaEnabled() {
  return !!(state.settings && state.settings.auto_read_quiz_qa);
}

function autoSpeakText(text, opts = {}) {
  if (opts.requireAutoRead && !autoReadEnabled()) return;
  const plain = String(text || '').trim();
  if (!plain) return;
  if (state.autoSpeakTimer) {
    clearTimeout(state.autoSpeakTimer);
    state.autoSpeakTimer = null;
  }
  const dummy = document.createElement('button');
  dummy.type = 'button';
  dummy.dataset.label = '🔊 خواندن پاسخ';
  state.autoSpeakTimer = setTimeout(() => {
    state.autoSpeakTimer = null;
    speakMessageText(plain, dummy, { silent: opts.silent !== false });
  }, opts.delay || 120);
}

function renderSetupBanner() {
  const banner = $('#setup-banner');
  if (!banner) return;
  if (!state.settings || isProviderReady() || state.setupBannerClosed || state.setupBannerNever) {
    banner.hidden = true;
    return;
  }
  banner.hidden = false;
}

function openProviderSettings() {
  switchView('settings');
  setTimeout(() => {
    const el = $('#api-key-input');
    if (el) {
      el.scrollIntoView({ behavior: 'smooth', block: 'center' });
      try { el.focus(); } catch (e) { /* ignore */ }
    }
  }, 150);
}

function collectSettingsPayload(includeModel = true) {
  const isOllama = currentProviderTab() === 'ollama';
  const payload = { proxy: ($('#proxy-input') && $('#proxy-input').value.trim()) || '' };
  if (isOllama) {
    payload.provider = 'ollama';
    payload.base_url = ((($('#ollama-base-url-input') && $('#ollama-base-url-input').value.trim()) || OLLAMA_DEFAULT_URL)).replace(/\/+$/, '');
    if (includeModel) payload.model = (($('#ollama-model-input') && $('#ollama-model-input').value) || '').trim();
  } else {
    payload.provider = ($('#provider-select') && $('#provider-select').value) || state.onlineProvider || 'gemini';
    payload.base_url = ($('#base-url-input') && $('#base-url-input').value.trim()) || '';
  }
  if (includeModel) {
    if (!isOllama) {
      const m = ($('#model-input') && $('#model-input').value) || '';
      if (m) payload.model = m;
    }
    payload.output_dir = $('#output-dir-input').value.trim();
    payload.font_size = $('#font-size-select') ? $('#font-size-select').value : 'medium';
    payload.reminder_enabled = !!($('#reminder-enabled') && $('#reminder-enabled').checked);
    payload.reminder_time = ($('#reminder-time') && $('#reminder-time').value) || '20:00';
    payload.plan_daily_cards = Number(($('#plan-daily-cards') && $('#plan-daily-cards').value) || 20);
    payload.plan_daily_minutes = Number(($('#plan-daily-minutes') && $('#plan-daily-minutes').value) || 30);
    payload.tts_engine = ($('#tts-engine-select') && $('#tts-engine-select').value) || 'edge';
    payload.user_name = ($('#user-name-input') && $('#user-name-input').value.trim()) || '';
    const gammaKeyEl = $('#gamma-settings-key-input');
    if (gammaKeyEl && gammaKeyEl.value.trim()) payload.gamma_api_key = gammaKeyEl.value.trim();
  }
  if (!isOllama) {
    const key = ($('#api-key-input') && $('#api-key-input').value.trim()) || '';
    if (key) payload.api_key = key;
  }
  return payload;
}

async function changeBooleanSetting(key, value, okMessage = '') {
  try {
    const data = await api('/api/settings', { method: 'POST', body: { [key]: value } });
    if (data.settings) state.settings = data.settings;
    else if (state.settings) state.settings[key] = value;
    if (okMessage) toast(okMessage, 'ok');
  } catch (err) {
    toast(err.message, 'err');
    applySettingsUI();
  }
}

async function changeOnlineModel() {
  const select = $('#model-input');
  const model = select ? select.value : '';
  if (!model) return;
  try {
    const data = await api('/api/settings', { method: 'POST', body: { provider: state.onlineProvider || 'gemini', model } });
    if (data.settings) state.settings = data.settings;
    else if (state.settings) state.settings.model = model;
  } catch (err) {
    toast(err.message, 'err');
    applySettingsUI();
  }
}

async function changeOllamaModel() {
  const select = $('#ollama-model-input');
  const model = select ? select.value : '';
  if (!model) return;
  state.ollamaModel = model;
  if (currentProviderTab() !== 'ollama') return;
  try {
    const data = await api('/api/settings', { method: 'POST', body: { provider: 'ollama', model } });
    if (data.settings) state.settings = data.settings;
    else if (state.settings) state.settings.model = model;
  } catch (err) {
    toast(err.message, 'err');
    applySettingsUI();
  }
}

async function saveUserName() {
  const input = $('#user-name-input');
  if (!input) return;
  const name = String(input.value || '').replace(/\s+/g, ' ').trim().slice(0, 40);
  const btn = $('#save-user-name-btn');
  const original = btn ? btn.textContent : '';
  if (btn) {
    btn.disabled = true;
    btn.textContent = 'در حال ذخیره…';
  }
  try {
    const data = await api('/api/settings', { method: 'POST', body: { user_name: name } });
    if (data.settings) state.settings = data.settings;
    if (state.messages && state.messages.length) renderMessages();
    applySettingsUI();
    toast(name ? `نام «${name}» ذخیره شد.` : 'نام پاک شد.', 'ok');
  } catch (err) {
    toast(err.message, 'err');
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = original;
    }
  }
}

async function saveSettings() {
  const btn = $('#save-settings-btn');
  const prevReminder = state.settings
    ? { enabled: !!state.settings.reminder_enabled, time: state.settings.reminder_time || '20:00' }
    : null;
  btn.disabled = true;
  try {
    if (currentProviderTab() === 'ollama') {
      const modelValue = ($('#ollama-model-input') && $('#ollama-model-input').value) || '';
      if (!modelValue) await fetchOllamaModels(true).catch(() => {});
    }
    const payload = collectSettingsPayload(true);
    await api('/api/settings', { method: 'POST', body: payload });
    await loadSettings();
    if (state.messages && state.messages.length) renderMessages();
    loadTtsStatus(true);
    if (state.settings && state.settings.reminder_enabled) {
      ensureNotificationPermission();
      const changed = !prevReminder || !prevReminder.enabled
        || prevReminder.time !== (state.settings.reminder_time || '20:00');
      if (changed) {
        state.reminderShownFor = '';
        if (state.settings) state.settings.reminder_shown_date = '';
        await api('/api/settings', { method: 'POST', body: { reminder_shown_date: '' } }).catch(() => {});
        try { localStorage.removeItem('lecat_reminder_shown'); } catch (e) { /* ignore */ }
      }
    }
    loadPlan();
    loadOutputFiles();
    toast('تنظیمات ذخیره شد.', 'ok');
  } catch (err) {
    toast(err.message, 'err');
  } finally {
    btn.disabled = false;
  }
}

async function savePlanSettings() {
  const btn = $('#save-plan-btn');
  if (!btn) return;
  const original = btn.textContent;
  btn.disabled = true;
  try {
    const prev = state.settings || {};
    const reminderEnabled = !!($('#reminder-enabled') && $('#reminder-enabled').checked);
    const reminderTime = ($('#reminder-time') && $('#reminder-time').value) || '20:00';
    const changed = (!!prev.reminder_enabled !== reminderEnabled)
      || ((prev.reminder_time || '20:00') !== reminderTime);
    const payload = {
      reminder_enabled: reminderEnabled,
      reminder_time: reminderTime,
      plan_daily_cards: Number(($('#plan-daily-cards') && $('#plan-daily-cards').value) || 20),
      plan_daily_minutes: Number(($('#plan-daily-minutes') && $('#plan-daily-minutes').value) || 30),
    };
    if (changed) payload.reminder_shown_date = '';
    const data = await api('/api/settings', { method: 'POST', body: payload });
    if (data.settings) state.settings = data.settings;
    state.reminderShownFor = (state.settings && state.settings.reminder_shown_date) || '';
    if (reminderEnabled) ensureNotificationPermission();
    applySettingsUI();
    loadPlan();
    toast('تنظیمات برنامه مطالعه ذخیره شد.', 'ok');
  } catch (err) {
    toast(err.message, 'err');
  } finally {
    btn.disabled = false;
    btn.textContent = original;
  }
}

async function fetchAvailableModels(silent = false) {
  const btn = $('#fetch-models-btn');
  if (!btn) return null;
  const original = btn.textContent;
  btn.disabled = true;
  if (!silent) btn.innerHTML = '<span class="spinner"></span> دریافت…';
  try {
    const payload = collectSettingsPayload(false);
    const data = await api('/api/settings/models', { method: 'POST', body: payload });
    const models = data.models || [];
    const ids = models.map((m) => m.id);
    const chosen = data.suggested_model || ids[0] || '';
    if (state.settings) {
      state.settings.available_models = ids;
      state.settings.model = chosen || state.settings.model;
    }
    fillModelSelect($('#model-input'), ids, chosen);
    const hint = $('#models-hint');
    if (hint) hint.textContent = `${faNum(models.length)} مدل مجاز دریافت شد.`;
    if (chosen) {
      await api('/api/settings', { method: 'POST', body: { provider: ($('#provider-select') && $('#provider-select').value) || state.onlineProvider || 'gemini', model: chosen } }).catch(() => {});
    }
    if (!silent) toast(`مدل «${chosen}» از لیست مجاز انتخاب شد.`, 'ok');
    return data;
  } catch (err) {
    if (!silent) toast(err.message, 'err');
    throw err;
  } finally {
    btn.disabled = false;
    btn.textContent = original;
  }
}

async function fetchOllamaModels(silent = false) {
  const btn = $('#fetch-ollama-models-btn');
  const box = $('#ollama-detecting');
  const hint = $('#ollama-models-hint');
  const base = ((($('#ollama-base-url-input') && $('#ollama-base-url-input').value.trim()) || OLLAMA_DEFAULT_URL)).replace(/\/+$/, '');
  if (btn) btn.disabled = true;
  if (box) box.hidden = false;
  try {
    const data = await api('/api/settings/models', { method: 'POST', body: { provider: 'ollama', base_url: base } });
    const models = data.models || [];
    const ids = models.map((m) => m.id);
    const chosen = data.suggested_model || ids[0] || '';
    state.ollamaModels = ids;
    state.ollamaModel = chosen;
    state.ollamaBaseUrl = base;
    fillModelSelect($('#ollama-model-input'), ids, chosen, { emptyLabel: '— مدل محلی نصب نشده —', keepMissingCurrent: false });
    if (hint) hint.textContent = `${faNum(models.length)} مدل محلی از Ollama دریافت شد.`;
    if (state.settings) {
      state.settings.available_models = ids;
      state.settings.model = chosen;
      state.settings.base_url = base;
    }
    if (chosen) {
      try {
        const saved = await api('/api/settings', { method: 'POST', body: { provider: 'ollama', base_url: base, model: chosen } });
        if (saved.settings) state.settings = saved.settings;
      } catch (e) { /* model is already saved by the models endpoint */ }
    }
    if (!silent) toast(`لیست مدل‌های Ollama دریافت شد${chosen ? `؛ مدل «${chosen}» انتخاب شد` : ''}.`, 'ok');
    return data;
  } catch (err) {
    const message = err.message || 'Ollama در حال اجرا نیست؛ برنامه Ollama را باز کن.';
    if (hint) hint.textContent = message;
    toast(message, 'err');
    throw err;
  } finally {
    if (btn) btn.disabled = false;
    if (box) box.hidden = true;
  }
}

async function pickOutputFolder() {
  // Custom in-app folder browser (no shell / PowerShell windows).
  let folderState = { path: '', parent: null, roots: [], home: '', entries: [] };
  const startPath = ($('#output-dir-input').value || '').trim();

  const bodyHtml = `
    <div class="folder-picker">
      <div class="folder-roots" id="folder-roots"></div>
      <div class="folder-current">
        <span>مسیر فعلی:</span>
        <input id="folder-path" class="input ltr" readonly placeholder="یک درایو یا پوشه انتخاب کن…">
      </div>
      <div class="folder-toolbar">
        <button class="btn btn-soft btn-sm" id="folder-up-btn" type="button">↑ پوشه بالاتر</button>
        <button class="btn btn-soft btn-sm" id="folder-new-btn" type="button">+ پوشه جدید</button>
        <span class="folder-new-wrap" id="folder-new-wrap" hidden>
          <input id="folder-new-name" class="input" placeholder="نام پوشه جدید">
          <button class="btn btn-primary btn-sm" id="folder-new-create" type="button">بساز</button>
          <button class="btn btn-ghost btn-sm" id="folder-new-cancel" type="button">لغو</button>
        </span>
      </div>
      <div class="folder-list" id="folder-list"></div>
      <div class="muted">روی هر پوشه بزن تا واردش شوی، یا با «انتخاب این پوشه» همین مسیر را انتخاب کن.</div>
    </div>`;

  const applyPath = async (path) => {
    if (!path) return;
    try {
      await api('/api/settings', { method: 'POST', body: { output_dir: path } });
      closeModal();
      $('#output-dir-input').value = path;
      await loadSettings();
      loadOutputFiles();
      toast(`مسیر ذخیره تنظیم شد: ${path}`, 'ok');
    } catch (err) {
      toast(err.message, 'err');
    }
  };

  const modal = openModal('انتخاب پوشه برای ذخیره خروجی‌ها', bodyHtml, [
    {
      label: 'انتخاب این پوشه',
      cls: 'btn-primary',
      onClick: () => {
        if (!folderState.path) {
          toast('اول یک درایو یا پوشه را باز کن.', 'err');
          return;
        }
        applyPath(folderState.path);
      },
    },
    { label: 'انصراف', cls: 'btn-ghost', onClick: closeModal },
  ], { wide: true });
  modal.body.style.paddingTop = '14px';

  const renderFolder = () => {
    const rootsBox = $('#folder-roots');
    rootsBox.innerHTML = '';
    (folderState.roots || []).forEach((root) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'folder-root-btn';
      const active = folderState.path && folderState.path.toLowerCase().startsWith(root.path.toLowerCase());
      if (active) btn.classList.add('active');
      btn.textContent = root.name;
      btn.addEventListener('click', () => loadFolder(root.path, true));
      rootsBox.appendChild(btn);
    });
    $('#folder-path').value = folderState.path || '';
    const upBtn = $('#folder-up-btn');
    upBtn.disabled = !folderState.parent;
    $('#folder-new-btn').disabled = !folderState.path;
    const list = $('#folder-list');
    list.innerHTML = '';
    if (!folderState.path) {
      list.innerHTML = '<div class="folder-empty">یک درایو یا پوشه را از بالا انتخاب کن.</div>';
      return;
    }
    if (!folderState.entries.length) {
      list.innerHTML = '<div class="folder-empty">این پوشه زیرپوشه‌ای ندارد. می‌توانی همین پوشه را انتخاب کنی یا پوشه جدید بسازی.</div>';
      return;
    }
    folderState.entries.forEach((entry) => {
      const row = document.createElement('div');
      row.className = 'folder-row';
      row.style.cursor = 'pointer';
      row.innerHTML = `<svg viewBox="0 0 24 24"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z"/></svg><span class="folder-row-name"></span>`;
      row.querySelector('.folder-row-name').textContent = entry.name;
      const pick = document.createElement('button');
      pick.type = 'button';
      pick.className = 'folder-row-pick';
      pick.textContent = 'انتخاب';
      pick.addEventListener('click', (ev) => {
        ev.stopPropagation();
        applyPath(entry.path);
      });
      row.appendChild(pick);
      row.addEventListener('click', () => loadFolder(entry.path, true));
      list.appendChild(row);
    });
  };

  const loadFolder = async (path = '', isFallback = false) => {
    const list = $('#folder-list');
    try {
      const data = await api(`/api/fs/list?path=${encodeURIComponent(path)}`);
      folderState = {
        path: data.path || '',
        parent: data.parent || null,
        roots: data.roots || [],
        home: data.home || '',
        entries: data.entries || [],
      };
      $('#folder-new-wrap').hidden = true;
      renderFolder();
    } catch (err) {
      if (path && !isFallback) {
        // Saved path may no longer exist; show drives instead.
        return loadFolder('', true);
      }
      if (list) list.innerHTML = `<div class="folder-error">${escapeHtml(err.message)}</div>`;
    }
  };

  $('#folder-up-btn').addEventListener('click', () => {
    if (folderState.parent) loadFolder(folderState.parent, true);
  });
  $('#folder-new-btn').addEventListener('click', () => {
    if (!folderState.path) return;
    $('#folder-new-wrap').hidden = false;
    const input = $('#folder-new-name');
    input.value = '';
    input.focus();
  });
  $('#folder-new-cancel').addEventListener('click', () => { $('#folder-new-wrap').hidden = true; });
  const createFolder = async () => {
    const name = $('#folder-new-name').value.trim();
    if (!name) { toast('نام پوشه را وارد کن.', 'err'); return; }
    try {
      const data = await api('/api/fs/mkdir', { method: 'POST', body: { parent: folderState.path, name } });
      $('#folder-new-wrap').hidden = true;
      toast('پوشه ساخته شد.', 'ok');
      await loadFolder(data.path, true);
    } catch (err) {
      toast(err.message, 'err');
    }
  };
  $('#folder-new-create').addEventListener('click', createFolder);
  $('#folder-new-name').addEventListener('keydown', (ev) => {
    if (ev.key === 'Enter') { ev.preventDefault(); createFolder(); }
  });

  loadFolder(startPath, false);
}

async function testConnection() {
  const out = $('#test-result');
  const btn = $('#test-connection-btn');
  out.hidden = true;
  btn.disabled = true;
  btn.innerHTML = '<span class="spinner"></span> در حال تست…';
  let succeeded = false;
  try {
    for (let attempt = 0; attempt < 2; attempt += 1) {
      const payload = collectSettingsPayload(true);
      const testPayload = {
        provider: payload.provider,
        proxy: payload.proxy,
        base_url: payload.base_url,
      };
      if (payload.api_key) testPayload.api_key = payload.api_key;
      if (payload.model) testPayload.model = payload.model;
      try {
        const data = await api('/api/settings/test', { method: 'POST', body: testPayload });
        out.className = 'test-result ok';
        out.textContent = `✓ ${data.message}${data.reply ? ` (پاسخ مدل: ${data.reply})` : ''}`;
        out.hidden = false;
        succeeded = true;
        break;
      } catch (err) {
        const looksLikeMissingModel = err.status === 404 || /پیدا نشد|not found/i.test(err.message || '');
        if (attempt === 0 && looksLikeMissingModel) {
          out.className = 'test-result err';
          out.textContent = 'مدل فعلی در دسترس نیست؛ در حال دریافت لیست مدل‌های مجاز کلید…';
          out.hidden = false;
          try {
            const discovered = await fetchAvailableModels(true);
            const suggested = discovered && discovered.suggested_model;
            if (suggested) {
              fillModelSelect($('#model-input'), (discovered.models || []).map((m) => m.id), suggested);
              const savePayload = collectSettingsPayload(true);
              await api('/api/settings', { method: 'POST', body: savePayload });
              await loadSettings();
              toast(`مدل «${suggested}» در دسترس بود و جایگزین شد؛ دوباره تست می‌کنیم…`, 'ok');
              continue;
            }
          } catch (discoverErr) {
            // Fall through to the original error message below.
          }
        }
        out.className = 'test-result err';
        out.textContent = `✕ ${err.message}`;
        out.hidden = false;
        break;
      }
    }
  } catch (err) {
    out.className = 'test-result err';
    out.textContent = `✕ ${err.message}`;
    out.hidden = false;
  } finally {
    btn.disabled = false;
    btn.textContent = 'تست اتصال';
    if (succeeded) toast('اتصال برقرار شد.', 'ok');
  }
}

async function clearKey() {
  const ok = await confirmDialog('پاک کردن کلید API', 'مطمئنی می‌خواهی کلید ذخیره‌شده روی این دستگاه پاک شود؟', 'پاک کن');
  if (!ok) return;
  try {
    await api('/api/settings', { method: 'POST', body: { clear_key: true } });
    await loadSettings();
    loadTtsStatus(true);
    $('#test-result').hidden = true;
    toast('کلید پاک شد.', 'ok');
  } catch (err) {
    toast(err.message, 'err');
  }
}

/* ===================== Sessions & Chat ===================== */
async function loadSessions() {
  try {
    const data = await api('/api/sessions');
    state.sessions = data.sessions || [];
  } catch (err) {
    state.sessions = [];
  }
  renderSessionSelect();
}

function renderSessionSelect() {
  const select = $('#session-select');
  const current = state.currentSessionId;
  select.innerHTML = '<option value="">گفتگوهای قبلی…</option>' +
    state.sessions.map((s) => {
      const title = (s.title || 'گفتگوی بدون عنوان').slice(0, 55);
      return `<option value="${s.id}">${escapeHtml(title)}</option>`;
    }).join('');
  select.value = current ? String(current) : '';
  ['#delete-chat-btn', '#rename-chat-btn', '#chat-search-btn', '#summarize-chat-btn'].forEach((sel) => {
    const el = $(sel);
    if (el) el.hidden = !current;
  });
}

async function openSession(id) {
  if (!id) {
    resetChat();
    return;
  }
  try {
    const data = await api(`/api/sessions/${id}`);
    state.currentSessionId = data.session.id;
    state.messages = data.messages || [];
    state.sessionSummary = data.session.summary || '';
    state.sessionSummaryCount = Number(data.session.summary_count) || 0;
    renderChatSummary();
    renderMessages();
    renderSessionSelect();
    maybeAutoSummarize();
  } catch (err) {
    toast(err.message, 'err');
  }
}

function renderChatSummary() {
  const card = $('#chat-summary');
  const body = $('#chat-summary-body');
  if (!card || !body) return;
  const summary = (state.sessionSummary || '').trim();
  if (!summary) {
    card.hidden = true;
    body.innerHTML = '';
    return;
  }
  body.innerHTML = renderMarkdown(summary);
  card.hidden = false;
}

function maybeAutoSummarize() {
  if (!state.currentSessionId || state.summarizing) return;
  const count = state.messages.length;
  if (count < 16) return;
  const covered = Number(state.sessionSummaryCount) || 0;
  if (state.sessionSummary && covered >= count - 4) return;
  if (!state.settings) return;
  const needsKey = state.settings.needs_key !== undefined ? state.settings.needs_key : state.settings.provider !== 'ollama';
  if (needsKey && !state.settings.has_key) return;
  summarizeSession(true);
}

async function summarizeSession(silent = false) {
  if (!state.currentSessionId || state.summarizing) return;
  const btn = $('#summarize-chat-btn');
  const original = btn ? btn.textContent : '';
  state.summarizing = true;
  if (btn && !silent) {
    btn.disabled = true;
    btn.innerHTML = '<span class="spinner"></span> خلاصه‌سازی…';
  }
  try {
    const data = await api(`/api/sessions/${state.currentSessionId}/summarize`, { method: 'POST', body: {} });
    state.sessionSummary = data.summary || '';
    state.sessionSummaryCount = Number(data.summary_count) || state.messages.length;
    renderChatSummary();
    if (!silent) toast('خلاصه گفتگو آماده شد.', 'ok');
  } catch (err) {
    if (!silent) toast(err.message, 'err');
  } finally {
    state.summarizing = false;
    if (btn) {
      btn.disabled = false;
      btn.textContent = original || 'خلاصه گفتگو';
    }
  }
}

function renameCurrentChat() {
  if (!state.currentSessionId) return;
  const session = (state.sessions || []).find((s) => s.id === state.currentSessionId) || {};
  const body = `
    <div class="field" style="margin-bottom:0">
      <label for="rename-chat-input">عنوان جدید گفتگو</label>
      <input id="rename-chat-input" class="input" maxlength="120" value="${escapeHtml(session.title || '')}" placeholder="مثلاً: مرور فصل سوم زیست">
    </div>`;
  openModal('تغییر نام گفتگو', body, [
    {
      label: 'ذخیره',
      cls: 'btn-primary',
      onClick: async () => {
        const title = $('#rename-chat-input').value.trim();
        if (!title) {
          toast('عنوان گفتگو را وارد کن.', 'err');
          return;
        }
        try {
          const data = await api(`/api/sessions/${state.currentSessionId}/rename`, { method: 'POST', body: { title } });
          const idx = state.sessions.findIndex((s) => s.id === state.currentSessionId);
          if (idx >= 0 && data.session) state.sessions[idx] = { ...state.sessions[idx], ...data.session };
          renderSessionSelect();
          closeModal();
          toast('نام گفتگو عوض شد.', 'ok');
        } catch (err) {
          toast(err.message, 'err');
        }
      },
    },
    { label: 'انصراف', cls: 'btn-ghost', onClick: closeModal },
  ], {
    onOpen: () => setTimeout(() => {
      const el = $('#rename-chat-input');
      if (el) { el.focus(); el.select(); }
    }, 80),
  });
}

function openChatSearchModal() {
  if (!state.currentSessionId || !state.messages.length) {
    toast('برای جستجو اول یک گفتگو با پیام انتخاب کن.', 'err');
    return;
  }
  openModal('جستجو در این گفتگو', `
    <div class="search-box">
      <input id="chat-search-input" class="input" placeholder="عبارتی در پیام‌های این گفتگو بنویس…" autocomplete="off">
    </div>
    <div class="search-results" id="chat-search-results">
      <div class="search-empty">عبارتی بنویس تا در پیام‌های این گفتگو بگردم.</div>
    </div>`, [{ label: 'بستن', cls: 'btn-ghost', onClick: closeModal }], {
    onOpen: () => setTimeout(() => $('#chat-search-input')?.focus(), 80),
  });
  const input = $('#chat-search-input');
  const results = $('#chat-search-results');
  input.addEventListener('input', () => {
    const q = input.value.trim();
    if (q.length < 2) {
      results.innerHTML = '<div class="search-empty">حداقل ۲ حرف بنویس تا جستجو شروع شود.</div>';
      return;
    }
    const low = q.toLowerCase();
    const matches = [];
    state.messages.forEach((msg, index) => {
      const content = String(msg.content || '');
      if (content.toLowerCase().includes(low)) matches.push({ msg, index });
    });
    if (!matches.length) {
      results.innerHTML = '<div class="search-empty">در این گفتگو نتیجه‌ای پیدا نشد.</div>';
      return;
    }
    results.innerHTML = matches.map(({ msg, index }) => {
      const snippet = msg.content.length > 180 ? `${msg.content.slice(0, 180)}…` : msg.content;
      return `<button class="search-item" data-msg-index="${index}">
        <span class="snippet"><strong>${msg.role === 'user' ? escapeHtml(getUserName('تو')) : 'LeCat'}:</strong> ${highlightMatch(snippet, q)}</span>
      </button>`;
    }).join('');
    results.querySelectorAll('.search-item').forEach((btn) => {
      btn.addEventListener('click', () => {
        closeModal();
        focusMessage(Number(btn.dataset.msgIndex));
      });
    });
  });
}

function focusMessage(index) {
  const box = $('#messages');
  const target = box.children[index];
  if (!target) return;
  target.scrollIntoView({ behavior: 'smooth', block: 'center' });
  target.classList.add('msg-highlight');
  setTimeout(() => target.classList.remove('msg-highlight'), 2200);
}

function resetChat() {
  resetSpeakButtons();
  if (state.voiceChat && state.voiceChat.active && typeof closeVoiceChat === 'function') closeVoiceChat();
  state.currentSessionId = null;
  state.messages = [];
  state.sessionSummary = '';
  state.sessionSummaryCount = 0;
  renderChatSummary();
  renderMessages();
  renderSessionSelect();
  $('#session-select').value = '';
  $('#chat-input')?.focus();
}

function renderMessages() {
  const box = $('#messages');
  const empty = $('#empty-chat');
  const has = state.messages.length > 0;
  empty.hidden = has;
  box.innerHTML = '';
  state.messages.forEach((msg) => {
    box.appendChild(buildMessageEl(msg.role, msg.content, msg.citations || []));
  });
  if (has) scrollChat();
}

function createCitationList(citations) {
  const list = Array.isArray(citations) ? citations.filter((c) => c && c.source_title) : [];
  if (!list.length) return null;
  const wrap = document.createElement('div');
  wrap.className = 'msg-citations';
  wrap.innerHTML = '<span class="msg-citations-label">منابع این پاسخ:</span>';
  list.forEach((c, idx) => {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'citation-chip';
    const pageLabel = c.page ? ` • بخش ${faNum(c.page)}` : '';
    btn.textContent = `📄 ${c.source_title}${pageLabel}`;
    btn.title = c.snippet || 'مشاهده متن منبع';
    btn.addEventListener('click', () => openCitationModal(c));
    wrap.appendChild(btn);
  });
  return wrap;
}

async function openCitationModal(citation) {
  if (!citation) return;
  const title = `${citation.source_title || 'منبع'}${citation.page ? ` — بخش ${faNum(citation.page)}` : ''}`;
  let bodyHtml = citation.snippet
    ? `<div class="citation-text">${escapeHtml(citation.snippet)}</div>`
    : '<p class="muted">متنی برای نمایش ذخیره نشده است.</p>';
  openModal(`📄 ${title}`, `<div class="loading-line"><span class="spinner"></span> خواندن متن منبع…</div>`, [
    { label: 'بستن', cls: 'btn-ghost', onClick: closeModal },
  ], { wide: true });
  if (citation.source_id) {
    try {
      const data = await api(`/api/sources/${citation.source_id}`);
      const src = data.source || {};
      const pages = Array.isArray(src.pages) ? src.pages : [];
      const page = pages.find((p) => Number(p.page) === Number(citation.page));
      if (page && page.text) {
        bodyHtml = `<div class="citation-meta muted">منبع: <strong>${escapeHtml(src.title || citation.source_title)}</strong>${citation.page ? ` • بخش ${faNum(citation.page)}` : ''}</div>
          <div class="citation-text">${escapeHtml(page.text.trim())}</div>`;
      }
    } catch (err) { /* fall back to snippet */ }
  }
  const modalBody = $('#modal-body');
  if (modalBody) modalBody.innerHTML = bodyHtml;
}

function buildMessageEl(role, content, citations = []) {
  const row = document.createElement('div');
  row.className = `msg msg-${role === 'user' ? 'user' : 'assistant'}`;
  const avatar = document.createElement('div');
  avatar.className = 'msg-avatar';
  const senderName = role === 'user' ? getUserName('تو') : 'LeCat';
  if (role === 'user') {
    avatar.textContent = senderName === 'تو' ? 'تو' : Array.from(senderName)[0];
    avatar.title = senderName;
  } else {
    avatar.innerHTML = '<img src="/assets/logo-128.png" alt="LeCat">';
  }
  const wrap = document.createElement('div');
  wrap.className = 'msg-content';
  const sender = document.createElement('div');
  sender.className = 'msg-sender';
  sender.textContent = senderName;
  const bubble = document.createElement('div');
  bubble.className = 'msg-bubble';
  if (role === 'user') {
    bubble.textContent = content;
  } else {
    bubble.innerHTML = content ? renderMarkdown(content) : '';
    if (content && content.trim()) {
      bubble.appendChild(createSpeakButton(() => content));
    }
    const citationEl = createCitationList(citations);
    if (citationEl) bubble.appendChild(citationEl);
  }
  wrap.appendChild(sender);
  wrap.appendChild(bubble);
  row.appendChild(avatar);
  row.appendChild(wrap);
  return row;
}

/* ===================== Text-to-speech ===================== */
const TTS_PREVIEW_TEXT = 'سلام! من LeCat هستم';
const TTS_ENGINE_LABELS = { edge: 'Edge-TTS', tinyava: 'tiny-ava', ai: 'هوش مصنوعی' };
const TTS_FALLBACK_VOICES = {
  edge: [
    { id: 'fa-IR-DilaraNeural', label: 'دلارا (زن، فارسی)' },
    { id: 'fa-IR-FaridNeural', label: 'فرید (مرد، فارسی)' },
  ],
  tinyava: [
    { id: 'parisa', label: 'پریسا (زن، فارسی)' },
    { id: 'mana', label: 'مانا (زن، فارسی — صدای استودیویی)' },
    { id: 'en_f2', label: 'مایا (زن، انگلیسی)' },
  ],
  ai: [],
};
const TINYAVA_VOICE_IDS = ['parisa', 'mana', 'en_f2'];

function sanitizeSpeechText(text) {
  let out = String(text || '');
  const blankRe = /[_＿]{2,}|(^|\s)[_＿](?=\s|$)/g;
  if (!blankRe.test(out)) return out;
  out = out.replace(/[_＿]{2,}|(^|\s)[_＿](?=\s|$)/g, (match, lead) => `${lead || ''}, `);
  out = out
    .replace(/\s+([,.;:!?…])/g, '$1')
    .replace(/,\s*([.!?…])/g, '$1')
    .replace(/(?:,\s*){2,}/g, ', ')
    .replace(/^[\s,;:]+/, '')
    .replace(/[\s,;:]+$/, '')
    .replace(/\s+/g, ' ')
    .trim();
  return out;
}

function markdownToPlainText(md) {
  const tmp = document.createElement('div');
  tmp.innerHTML = renderMarkdown(md || '');
  return sanitizeSpeechText((tmp.textContent || '').replace(/\s+/g, ' ').trim());
}

function base64ToBlob(b64, mime) {
  const binary = atob(b64 || '');
  const len = binary.length;
  const bytes = new Uint8Array(len);
  for (let i = 0; i < len; i += 1) bytes[i] = binary.charCodeAt(i);
  return new Blob([bytes], { type: mime || 'application/octet-stream' });
}

function ttsEnginesInfo() {
  return (state.ttsStatus && state.ttsStatus.engines) || {};
}

function isTtsEngineAvailable(engine) {
  if (engine === 'edge') return true;
  const info = ttsEnginesInfo()[engine];
  if (engine === 'tinyava') return !!(info && info.available);
  if (engine === 'ai') return !!(info && info.available && (info.voices || []).length);
  return false;
}

function getEffectiveTtsEngine() {
  const saved = (state.settings && state.settings.tts_engine) || 'edge';
  return isTtsEngineAvailable(saved) ? saved : 'edge';
}

function getTtsVoices(engine) {
  const info = ttsEnginesInfo()[engine];
  const voices = info && Array.isArray(info.voices) ? info.voices : [];
  if (voices.length) return voices;
  return TTS_FALLBACK_VOICES[engine] || [];
}

function getSelectedVoice(engine) {
  const voices = getTtsVoices(engine);
  if (!voices.length) return '';
  const saved = state.settings && state.settings.tts_voices ? state.settings.tts_voices[engine] : '';
  if (saved && voices.some((v) => v.id === saved)) return saved;
  return voices[0].id;
}

async function loadTtsStatus(force = false) {
  if (state.ttsStatusLoading && !force) return;
  state.ttsStatusLoading = true;
  try {
    const data = await api('/api/tts/status');
    state.ttsStatus = {
      engines: data.engines || {},
      tinyava: data.tinyava || {},
    };
  } catch (err) {
    if (!state.ttsStatus) state.ttsStatus = { engines: {}, tinyava: {} };
  } finally {
    state.ttsStatusLoading = false;
  }
  renderTtsControls();
  if (state.ttsStatus && state.ttsStatus.tinyava && state.ttsStatus.tinyava.state === 'downloading') {
    startTinyAvaPolling();
  }
}

function renderTtsControls() {
  const engineSelect = $('#tts-engine-select');
  const voiceSelect = $('#tts-voice-select');
  if (!engineSelect || !voiceSelect) return;
  const engines = ttsEnginesInfo();
  const aiInfo = engines.ai || { available: false };
  const aiAvailable = isTtsEngineAvailable('ai');
  const options = [
    { value: 'edge', label: 'Edge-TTS (آنلاین و رایگان — پیش‌فرض)' },
    isTtsEngineAvailable('tinyava')
      ? { value: 'tinyava', label: 'tiny-ava (آفلاین و بدون اینترنت)' }
      : { value: 'tinyava', label: 'tiny-ava (آفلاین — نیاز به دانلود مدل)', disabled: true },
  ];
  const providerLabel = aiInfo.provider_label || aiInfo.label || '';
  const aiLabel = aiAvailable
    ? `خواندن با مدل هوش مصنوعی${providerLabel ? ` — ${providerLabel}` : ''}`
    : 'خواندن با مدل هوش مصنوعی (در دسترس نیست)';
  options.push({ value: 'ai', label: aiLabel, disabled: !aiAvailable });
  engineSelect.innerHTML = options
    .map((opt) => `<option value="${escapeHtml(opt.value)}"${opt.disabled ? ' disabled' : ''}>${escapeHtml(opt.label)}</option>`)
    .join('');
  const engine = getEffectiveTtsEngine();
  engineSelect.value = engine;

  const voices = getTtsVoices(engine);
  voiceSelect.innerHTML = voices
    .map((v) => `<option value="${escapeHtml(v.id)}">${escapeHtml(v.label)}</option>`)
    .join('');
  voiceSelect.value = getSelectedVoice(engine);
  voiceSelect.disabled = !voices.length;

  const hint = $('#tts-engine-hint');
  if (hint) {
    if (engine === 'edge') {
      hint.textContent = 'صدای طبیعی فارسی Edge؛ رایگان و آنلاین. کلمات انگلیسی خودکار با صدای انگلیسی هم‌جنس خوانده می‌شوند.';
    } else if (engine === 'tinyava') {
      hint.textContent = 'صدای کاملاً آفلاین روی همین دستگاه؛ بدون نیاز به اینترنت و بدون مصرف توکن.';
    } else {
      const label = aiInfo.provider_label || aiInfo.label || 'سرویس فعال';
      if (aiAvailable) {
        hint.textContent = `صدای هوش مصنوعی بر اساس کلید API سرویس فعال (${label}) آماده است؛ ممکن است مصرف توکن داشته باشد.`;
      } else {
        hint.textContent = aiInfo.reason
          ? `خواندن با مدل هوش مصنوعی برای سرویس فعال در دسترس نیست: ${aiInfo.reason}`
          : 'خواندن با مدل هوش مصنوعی برای سرویس فعال هنوز در دسترس نیست؛ کلید API و پشتیبانی مدل صوتی را در تنظیمات بررسی کن.';
      }
    }
  }
  renderTinyAvaBox();
}

function formatTtsSpeed(bps) {
  const n = Number(bps) || 0;
  if (!n) return '';
  return `${formatBytes(n)}/ثانیه`;
}

function renderTinyAvaBox() {
  const box = $('#tinyava-box');
  if (!box) return;
  const tiny = (state.ttsStatus && state.ttsStatus.tinyava) || {};
  const installed = !!tiny.installed;
  const downloading = tiny.state === 'downloading';
  const error = tiny.error || '';
  const statusEl = $('#tinyava-status-text');
  const dlBtn = $('#tinyava-download-btn');
  const cancelBtn = $('#tinyava-cancel-btn');
  const deleteBtn = $('#tinyava-delete-btn');
  const progress = $('#tinyava-progress');
  const progressBar = $('#tinyava-progress-bar');
  const progressText = $('#tinyava-progress-text');
  const errorEl = $('#tinyava-error');
  if (statusEl) {
    statusEl.textContent = installed
      ? 'نصب شده و آماده'
      : (downloading ? 'در حال دانلود…' : 'نصب نشده — حدود ۴۶ مگابایت');
    statusEl.classList.toggle('ready', installed);
  }
  if (dlBtn) {
    dlBtn.hidden = installed || downloading;
    dlBtn.disabled = false;
    dlBtn.textContent = error
      ? 'تلاش دوباره برای دانلود (۴۶ مگابایت)'
      : 'دانلود مدل آفلاین (۴۶ مگابایت)';
  }
  if (cancelBtn) cancelBtn.hidden = !downloading;
  if (deleteBtn) deleteBtn.hidden = !installed;
  if (progress) progress.hidden = !downloading;
  if (progressBar && downloading) {
    progressBar.style.width = `${Math.max(0, Math.min(100, Number(tiny.percent) || 0))}%`;
  }
  if (progressText) {
    progressText.hidden = !downloading;
    if (downloading) {
      const pct = Math.round(Number(tiny.percent) || 0);
      const done = formatBytes(Number(tiny.downloaded_bytes) || 0);
      const total = formatBytes(Number(tiny.total_bytes) || 0);
      const speed = formatTtsSpeed(tiny.speed_bps);
      const file = tiny.current_file ? ` • ${tiny.current_file}` : '';
      progressText.textContent = `${faNum(pct)}٪ — ${done} از ${total}${speed ? ` • ${speed}` : ''}${file}`;
    }
  }
  if (errorEl) {
    errorEl.hidden = !error || downloading;
    errorEl.textContent = error ? `دانلود ناموفق بود: ${error}` : '';
  }
}

function stopTinyAvaPolling() {
  if (state.ttsDownloadTimer) {
    clearInterval(state.ttsDownloadTimer);
    state.ttsDownloadTimer = null;
  }
}

function startTinyAvaPolling() {
  if (state.ttsDownloadTimer) return;
  state.ttsDownloadTimer = setInterval(async () => {
    try {
      const data = await api('/api/tts/tinyava/status');
      if (!state.ttsStatus) state.ttsStatus = { engines: {}, tinyava: {} };
      const wasInstalled = !!(state.ttsStatus.tinyava && state.ttsStatus.tinyava.installed);
      const tiny = data.tinyava || {};
      state.ttsStatus.tinyava = tiny;
      if (state.ttsStatus.engines && state.ttsStatus.engines.tinyava) {
        state.ttsStatus.engines.tinyava.available = !!tiny.installed;
      }
      if (tiny.installed && !wasInstalled) {
        stopTinyAvaPolling();
        await loadTtsStatus(true);
        toast('مدل صدای آفلاین tiny-ava نصب شد. حالا می‌توانی آن را به‌عنوان موتور خواندن انتخاب کنی.', 'ok');
        return;
      }
      renderTtsControls();
      if (tiny.state !== 'downloading') {
        stopTinyAvaPolling();
        if (tiny.state === 'error') {
          toast(`دانلود مدل آفلاین ناموفق بود: ${tiny.error || 'خطای نامشخص'}`, 'err');
        } else {
          await loadTtsStatus(true);
        }
      }
    } catch (err) { /* keep polling */ }
  }, 600);
}

async function startTinyAvaDownload() {
  const btn = $('#tinyava-download-btn');
  if (btn) btn.disabled = true;
  try {
    const data = await api('/api/tts/tinyava/download', { method: 'POST', body: {} });
    if (!state.ttsStatus) state.ttsStatus = { engines: {}, tinyava: {} };
    state.ttsStatus.tinyava = data.tinyava || {};
    renderTtsControls();
    startTinyAvaPolling();
    toast('دانلود مدل صدای آفلاین شروع شد.');
  } catch (err) {
    toast(err.message, 'err');
    renderTinyAvaBox();
  }
}

async function cancelTinyAvaDownload() {
  try {
    const data = await api('/api/tts/tinyava/cancel', { method: 'POST', body: {} });
    stopTinyAvaPolling();
    if (!state.ttsStatus) state.ttsStatus = { engines: {}, tinyava: {} };
    state.ttsStatus.tinyava = data.tinyava || {};
    renderTtsControls();
    toast('دانلود مدل آفلاین لغو شد. برای ادامه دوباره دکمه دانلود را بزن.');
  } catch (err) {
    toast(err.message, 'err');
  }
}

async function deleteTinyAvaModel() {
  const ok = await confirmDialog(
    'حذف مدل آفلاین',
    'مدل صدای آفلاین tiny-ava (حدود ۴۶ مگابایت) از این دستگاه حذف شود؟',
    'حذف کن'
  );
  if (!ok) return;
  try {
    await api('/api/tts/tinyava/delete', { method: 'POST', body: {} });
    if (state.settings && state.settings.tts_engine === 'tinyava') {
      const data = await api('/api/settings', { method: 'POST', body: { tts_engine: 'edge' } });
      if (data.settings) state.settings = data.settings;
      else state.settings.tts_engine = 'edge';
    }
    await loadTtsStatus(true);
    toast('مدل صدای آفلاین حذف شد.', 'ok');
  } catch (err) {
    toast(err.message, 'err');
  }
}

/* ---------- voice chat STT (offline TinyASR Persian) ---------- */
async function loadVoiceSttStatus(force = false) {
  try {
    const data = await api('/api/voice/stt/status');
    state.voiceSttStatus = {
      engine: data.engine || 'browser',
      local: data.local || {},
    };
  } catch (err) {
    if (!state.voiceSttStatus) {
      state.voiceSttStatus = {
        engine: (state.settings && state.settings.voice_stt_engine) || 'browser',
        local: { state: 'not_downloaded', installed: false },
      };
    }
  }
  renderVoiceSttSettings();
  const local = (state.voiceSttStatus && state.voiceSttStatus.local) || {};
  if (local.state === 'downloading') startVoiceSttPolling();
}

function renderVoiceSttSettings() {
  const box = $('#voice-stt-box');
  if (!box) return;
  const local = (state.voiceSttStatus && state.voiceSttStatus.local) || {};
  const installed = !!local.installed;
  const downloading = local.state === 'downloading';
  const error = local.error || '';
  const statusEl = $('#voice-stt-status-text');
  const dlBtn = $('#voice-stt-download-btn');
  const cancelBtn = $('#voice-stt-cancel-btn');
  const deleteBtn = $('#voice-stt-delete-btn');
  const progress = $('#voice-stt-progress');
  const progressBar = $('#voice-stt-progress-bar');
  const progressText = $('#voice-stt-progress-text');
  const errorEl = $('#voice-stt-error');
  if (statusEl) {
    statusEl.textContent = installed
      ? 'نصب شده و آماده'
      : (downloading ? 'در حال دانلود مدل…' : 'نصب نشده — حدود ۳۶ مگابایت');
    statusEl.classList.toggle('ready', installed);
  }
  if (dlBtn) {
    dlBtn.hidden = installed || downloading;
    dlBtn.disabled = false;
    dlBtn.textContent = error
      ? 'تلاش دوباره برای دانلود (حدود ۳۶ مگابایت)'
      : 'دانلود مدل آفلاین (حدود ۳۶ مگابایت)';
  }
  if (cancelBtn) cancelBtn.hidden = !downloading;
  if (deleteBtn) deleteBtn.hidden = !installed;
  if (progress) progress.hidden = !downloading;
  if (progressBar && downloading) {
    progressBar.style.width = `${Math.max(0, Math.min(100, Number(local.percent) || 0))}%`;
  }
  if (progressText) {
    progressText.hidden = !downloading;
    if (downloading) {
      const pct = Math.round(Number(local.percent) || 0);
      const done = formatBytes(Number(local.downloaded_bytes) || 0);
      const total = formatBytes(Number(local.total_bytes) || 0);
      const speed = formatTtsSpeed(local.speed_bps);
      const file = local.current_file ? ` • ${local.current_file}` : '';
      progressText.textContent = `${faNum(pct)}٪ — ${done} از ${total}${speed ? ` • ${speed}` : ''}${file}`;
    }
  }
  if (errorEl) {
    errorEl.hidden = !error || downloading;
    errorEl.textContent = error ? `دانلود ناموفق بود: ${error}` : '';
  }
}

function stopVoiceSttPolling() {
  if (state.voiceSttTimer) {
    clearInterval(state.voiceSttTimer);
    state.voiceSttTimer = null;
  }
}

function startVoiceSttPolling() {
  if (state.voiceSttTimer) return;
  state.voiceSttTimer = setInterval(async () => {
    try {
      const data = await api('/api/voice/stt/status');
      if (!state.voiceSttStatus) state.voiceSttStatus = { engine: 'browser', local: {} };
      const wasInstalled = !!(state.voiceSttStatus.local && state.voiceSttStatus.local.installed);
      const local = data.local || {};
      state.voiceSttStatus.local = local;
      state.voiceSttStatus.engine = data.engine || state.voiceSttStatus.engine;
      renderVoiceSttSettings();
      if (local.installed && !wasInstalled) {
        stopVoiceSttPolling();
        await loadVoiceSttStatus(true);
        toast('مدل تشخیص گفتار آفلاین (TinyASR) نصب شد. حالا حالت آفلاین آماده است.', 'ok');
        return;
      }
      if (local.state !== 'downloading') {
        stopVoiceSttPolling();
        if (local.state === 'error') {
          toast(`دانلود مدل آفلاین ناموفق بود: ${local.error || 'خطای نامشخص'}`, 'err');
        }
        renderVoiceSttSettings();
      }
    } catch (err) { /* keep polling */ }
  }, 600);
}

async function startVoiceSttDownload() {
  const btn = $('#voice-stt-download-btn');
  if (btn) btn.disabled = true;
  try {
    const data = await api('/api/voice/stt/download', { method: 'POST', body: {} });
    if (!state.voiceSttStatus) state.voiceSttStatus = { engine: 'browser', local: {} };
    state.voiceSttStatus.local = data.local || {};
    renderVoiceSttSettings();
    startVoiceSttPolling();
    toast('دانلود مدل تشخیص گفتار آفلاین شروع شد.');
  } catch (err) {
    toast(err.message, 'err');
    renderVoiceSttSettings();
  }
}

async function cancelVoiceSttDownload() {
  try {
    const data = await api('/api/voice/stt/cancel', { method: 'POST', body: {} });
    stopVoiceSttPolling();
    if (!state.voiceSttStatus) state.voiceSttStatus = { engine: 'browser', local: {} };
    state.voiceSttStatus.local = data.local || {};
    renderVoiceSttSettings();
    toast('دانلود مدل آفلاین لغو شد. برای ادامه دوباره دکمه دانلود را بزن.');
  } catch (err) {
    toast(err.message, 'err');
  }
}

async function deleteVoiceSttModel() {
  const ok = await confirmDialog(
    'حذف مدل تشخیص گفتار آفلاین',
    'مدل آفلاین TinyASR (حدود ۴۰ مگابایت روی دیسک) از این دستگاه حذف شود؟',
    'حذف کن'
  );
  if (!ok) return;
  try {
    const data = await api('/api/voice/stt/delete', { method: 'POST', body: {} });
    stopVoiceSttPolling();
    if (!state.voiceSttStatus) state.voiceSttStatus = { engine: 'browser', local: {} };
    state.voiceSttStatus.local = data.local || {};
    try { await loadSettings(); } catch (e) { /* ignore */ }
    renderVoiceSttSettings();
    toast('مدل تشخیص گفتار آفلاین حذف شد.', 'ok');
  } catch (err) {
    toast(err.message, 'err');
  }
}

/* ---------- tiny-ava offline worker ---------- */
function normalizeTinyAvaVoice(voice) {
  return TINYAVA_VOICE_IDS.includes(voice) ? voice : 'parisa';
}

function getTinyAvaWorker() {
  if (state.tinyAvaWorker) return state.tinyAvaWorker;
  const worker = new Worker('/tinyava/worker.js');
  state.tinyAvaWorker = worker;
  state.tinyAvaReady = false;
  worker.onmessage = (ev) => {
    const m = ev.data || {};
    if (m.type === 'ready') {
      state.tinyAvaReady = true;
      return;
    }
    if (m.type === 'status') return;
    if (m.type === 'done' || m.type === 'error') {
      const pending = state.tinyAvaPending.get(m.id);
      state.tinyAvaPending.delete(m.id);
      if (state.tinyAvaCurrent && state.tinyAvaCurrent.id === m.id) state.tinyAvaCurrent = null;
      if (!pending) return;
      if (m.type === 'error') pending.reject(new Error(m.message || 'خطا در تولید صدای آفلاین'));
      else pending.resolve({ audio: m.audio, sampleRate: m.sampleRate || 24000, stats: m.stats || {} });
    }
  };
  worker.onerror = () => {
    const pending = Array.from(state.tinyAvaPending.values());
    state.tinyAvaPending.clear();
    state.tinyAvaCurrent = null;
    state.tinyAvaWorker = null;
    state.tinyAvaReady = false;
    try { worker.terminate(); } catch (e) { /* ignore */ }
    pending.forEach((p) => p.reject(new Error('موتور صدای آفلاین بارگذاری نشد.')));
  };
  return worker;
}

function cancelTinyAvaSpeech() {
  const active = state.tinyAvaCurrent;
  state.tinyAvaCurrent = null;
  if (!active) return;
  state.tinyAvaPending.delete(active.id);
  try {
    if (state.tinyAvaWorker) state.tinyAvaWorker.postMessage({ type: 'cancel', id: active.id });
  } catch (e) { /* ignore */ }
  try { active.reject(new Error('cancelled')); } catch (e) { /* ignore */ }
}

function tinyAvaRequest(text, voice, seq) {
  const run = async () => {
    if (seq !== state.ttsRequestSeq) throw new Error('cancelled');
    const worker = getTinyAvaWorker();
    const id = ++state.tinyAvaSeq;
    return new Promise((resolve, reject) => {
      const entry = { id, resolve, reject };
      state.tinyAvaCurrent = entry;
      state.tinyAvaPending.set(id, entry);
      try {
        worker.postMessage({ type: 'speak', id, text, voice: normalizeTinyAvaVoice(voice), speed: 1.0 });
      } catch (err) {
        state.tinyAvaPending.delete(id);
        if (state.tinyAvaCurrent === entry) state.tinyAvaCurrent = null;
        reject(err);
      }
    });
  };
  const next = state.tinyAvaChain.then(run, run);
  state.tinyAvaChain = next.catch(() => {});
  return next;
}

function float32ToWavBlob(samples, sampleRate = 24000) {
  const numSamples = samples.length;
  const buffer = new ArrayBuffer(44 + numSamples * 2);
  const view = new DataView(buffer);
  const writeStr = (offset, str) => {
    for (let i = 0; i < str.length; i += 1) view.setUint8(offset + i, str.charCodeAt(i));
  };
  writeStr(0, 'RIFF');
  view.setUint32(4, 36 + numSamples * 2, true);
  writeStr(8, 'WAVE');
  writeStr(12, 'fmt ');
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeStr(36, 'data');
  view.setUint32(40, numSamples * 2, true);
  let offset = 44;
  for (let i = 0; i < numSamples; i += 1) {
    const s = Math.max(-1, Math.min(1, samples[i] || 0));
    view.setInt16(offset, s < 0 ? s * 0x8000 : s * 0x7fff, true);
    offset += 2;
  }
  return new Blob([view], { type: 'audio/wav' });
}

async function getTinyAvaWavBlob(text, voice, seq) {
  const safeVoice = normalizeTinyAvaVoice(voice);
  const cacheKey = `${safeVoice}|${text}`;
  if (state.tinyAvaCache.has(cacheKey)) {
    const cached = state.tinyAvaCache.get(cacheKey);
    state.tinyAvaCache.delete(cacheKey);
    state.tinyAvaCache.set(cacheKey, cached);
    return cached;
  }
  const result = await tinyAvaRequest(text, safeVoice, seq);
  const blob = float32ToWavBlob(result.audio, result.sampleRate || 24000);
  state.tinyAvaCache.set(cacheKey, blob);
  while (state.tinyAvaCache.size > 24) {
    const first = state.tinyAvaCache.keys().next().value;
    state.tinyAvaCache.delete(first);
  }
  return blob;
}

/* ---------- audio playback ---------- */
function stopAudioElement(audio) {
  if (!audio) return;
  audio.lecatSilentStop = true;
  try { audio.pause(); audio.currentTime = 0; audio.src = ''; } catch (e) { /* ignore */ }
}

function resetSpeakButtons() {
  state.ttsRequestSeq += 1;
  if (state.autoSpeakTimer) {
    clearTimeout(state.autoSpeakTimer);
    state.autoSpeakTimer = null;
  }
  if (state.ttsChunkFinish) {
    const finish = state.ttsChunkFinish;
    state.ttsChunkFinish = null;
    try { finish(); } catch (e) { /* ignore */ }
  }
  cancelTinyAvaSpeech();
  if (state.ttsAudio) { stopAudioElement(state.ttsAudio); state.ttsAudio = null; }
  if (state.ttsAudioUrl) {
    try { URL.revokeObjectURL(state.ttsAudioUrl); } catch (e) { /* ignore */ }
    state.ttsAudioUrl = '';
  }
  if (state.ttsPreviewAudio) { stopAudioElement(state.ttsPreviewAudio); state.ttsPreviewAudio = null; }
  if (state.ttsPreviewUrl) {
    try { URL.revokeObjectURL(state.ttsPreviewUrl); } catch (e) { /* ignore */ }
    state.ttsPreviewUrl = '';
  }
  $$('.speak-btn').forEach((b) => {
    b.classList.remove('speaking');
    b.textContent = b.dataset.label || '🔊 خواندن پاسخ';
  });
}

async function buildSpeechBlob(text, engine, voice, seq) {
  if (engine === 'tinyava') {
    const blob = await getTinyAvaWavBlob(text, voice, seq);
    return { blob, truncated: false };
  }
  const data = await api('/api/tts', { method: 'POST', body: { text, engine, voice } });
  if (seq !== state.ttsRequestSeq) throw new Error('cancelled');
  return {
    blob: base64ToBlob(data.audio_base64, data.mime || 'audio/mpeg'),
    truncated: !!data.truncated,
  };
}

function playSpeechBlob(blob, { preview = false, onEnded = null, silent = false } = {}) {
  const url = URL.createObjectURL(blob);
  const audio = new Audio(url);
  if (preview) {
    if (state.ttsPreviewAudio) stopAudioElement(state.ttsPreviewAudio);
    if (state.ttsPreviewUrl) { try { URL.revokeObjectURL(state.ttsPreviewUrl); } catch (e) { /* ignore */ } }
    state.ttsPreviewAudio = audio;
    state.ttsPreviewUrl = url;
  } else {
    if (state.ttsAudio) stopAudioElement(state.ttsAudio);
    if (state.ttsAudioUrl) { try { URL.revokeObjectURL(state.ttsAudioUrl); } catch (e) { /* ignore */ } }
    state.ttsAudio = audio;
    state.ttsAudioUrl = url;
  }
  let cleaned = false;
  const cleanup = () => {
    if (cleaned) return;
    cleaned = true;
    if (preview) {
      if (state.ttsPreviewAudio === audio) state.ttsPreviewAudio = null;
      if (state.ttsPreviewUrl === url) state.ttsPreviewUrl = '';
    } else {
      if (state.ttsAudio === audio) state.ttsAudio = null;
      if (state.ttsAudioUrl === url) state.ttsAudioUrl = '';
    }
    try { URL.revokeObjectURL(url); } catch (e) { /* ignore */ }
    if (onEnded) onEnded();
  };
  audio.onended = cleanup;
  audio.onerror = cleanup;
  const played = audio.play();
  if (played && played.catch) {
    played.catch(() => {
      if (audio.lecatSilentStop) return;
      cleanup();
      if (!silent) toast('پخش فایل صوتی ناموفق بود.', 'err');
    });
  }
  return audio;
}

async function playTtsPreview() {
  resetSpeakButtons();
  const seq = state.ttsRequestSeq;
  const engine = getEffectiveTtsEngine();
  const voice = getSelectedVoice(engine);
  try {
    const { blob } = await buildSpeechBlob(TTS_PREVIEW_TEXT, engine, voice, seq);
    if (seq !== state.ttsRequestSeq) return;
    playSpeechBlob(blob, { preview: true });
  } catch (err) {
    if (seq !== state.ttsRequestSeq || (err && err.message === 'cancelled')) return;
    const label = TTS_ENGINE_LABELS[engine] || 'موتور خواندن';
    toast(`پخش نمونه صدا با ${label} ناموفق بود: ${err.message || 'خطای نامشخص'}`, 'err');
  }
}

/* ---------- speech chunking for long texts (faster Edge/AI TTS start) ---------- */
function splitSpeechChunks(text, maxLen = 300, maxTotal = 2500) {
  let src = String(text || '').replace(/\s+/g, ' ').trim();
  let truncated = false;
  if (src.length > maxTotal) {
    src = src.slice(0, maxTotal);
    const sp = src.lastIndexOf(' ');
    if (sp > maxTotal * 0.7) src = src.slice(0, sp);
    src = src.trim();
    truncated = true;
  }
  const sentences = src.split(/(?<=[.!؟?…؛;])\s+/).map((s) => s.trim()).filter(Boolean);
  const pieces = [];
  sentences.forEach((sent) => {
    let rest = sent;
    while (rest.length > maxLen) {
      const windowText = rest.slice(0, maxLen + 1);
      let cut = Math.max(
        windowText.lastIndexOf(' '),
        windowText.lastIndexOf('،'),
        windowText.lastIndexOf(','),
        windowText.lastIndexOf('؛'),
        windowText.lastIndexOf(';'),
      );
      if (cut < Math.floor(maxLen * 0.4)) cut = maxLen;
      const piece = rest.slice(0, cut).trim();
      if (piece) pieces.push(piece);
      rest = rest.slice(cut).trim();
    }
    if (rest) pieces.push(rest);
  });
  const chunks = [];
  let cur = '';
  pieces.forEach((piece) => {
    if (!piece) return;
    if (!cur) { cur = piece; return; }
    if ((cur + ' ' + piece).length <= maxLen) cur += ' ' + piece;
    else { chunks.push(cur); cur = piece; }
  });
  if (cur) chunks.push(cur);
  return { chunks, truncated };
}

function tinyAvaSpeechText(text) {
  const digitWords = ['صفر', 'یک', 'دو', 'سه', 'چهار', 'پنج', 'شش', 'هفت', 'هشت', 'نه'];
  const persianDigits = '۰۱۲۳۴۵۶۷۸۹';
  const arabicDigits = '٠١٢٣٤٥٦٧٨٩';
  let s = String(text || '');
  s = s.replace(/[۰-۹٠-٩0-9]/g, (ch) => {
    let idx = persianDigits.indexOf(ch);
    if (idx < 0) idx = arabicDigits.indexOf(ch);
    if (idx < 0) idx = Number(ch);
    return ` ${digitWords[Number.isFinite(idx) ? idx : 0]} `;
  });
  s = s
    .replace(/\s*\+\s*/g, ' به علاوه ')
    .replace(/\s*[×*]\s*/g, ' ضربدر ')
    .replace(/\s*÷\s*/g, ' تقسیم بر ')
    .replace(/\s*=\s*/g, ' مساوی ')
    .replace(/\s+([.!؟?،,؛;:])/g, '$1')
    .replace(/\s+/g, ' ')
    .trim();
  return s;
}

async function speakChunkedText(plain, btn, engine, voice, seq, opts) {
  const { chunks, truncated } = splitSpeechChunks(plain, 220, 2500);
  if (!chunks.length) return { truncated };
  let nextPromise = buildSpeechBlob(chunks[0], engine, voice, seq);
  nextPromise.catch(() => {});
  for (let i = 0; i < chunks.length; i += 1) {
    if (seq !== state.ttsRequestSeq) return { truncated };
    if (i === 0) btn.textContent = `⏳ آماده‌سازی صدا (بخش ۱ از ${faNum(chunks.length)})…`;
    const { blob } = await nextPromise;
    if (seq !== state.ttsRequestSeq) return { truncated };
    if (i + 1 < chunks.length) {
      nextPromise = buildSpeechBlob(chunks[i + 1], engine, voice, seq);
      nextPromise.catch(() => {});
    }
    btn.textContent = chunks.length > 1
      ? `⏹ توقف صدا (بخش ${faNum(i + 1)} از ${faNum(chunks.length)})`
      : '⏹ توقف صدا';
    await new Promise((resolve) => {
      let done = false;
      const finish = () => {
        if (done) return;
        done = true;
        if (state.ttsChunkFinish === finish) state.ttsChunkFinish = null;
        resolve();
      };
      state.ttsChunkFinish = finish;
      playSpeechBlob(blob, { silent: !!(opts && opts.silent), onEnded: finish });
    });
    if (seq !== state.ttsRequestSeq) return { truncated };
  }
  return { truncated };
}

async function speakMessageText(markdown, btn, opts = {}) {
  if (!btn) return;
  if (btn.classList.contains('speaking')) {
    resetSpeakButtons();
    return;
  }
  resetSpeakButtons();
  let plain = markdownToPlainText(markdown);
  if (!plain) return;
  const seq = state.ttsRequestSeq;
  const engine = getEffectiveTtsEngine();
  const voice = getSelectedVoice(engine);
  if (engine === 'tinyava') plain = tinyAvaSpeechText(plain);
  btn.classList.add('speaking');
  btn.textContent = engine === 'tinyava' && !state.tinyAvaReady
    ? '⏳ بارگذاری صدای آفلاین…'
    : '⏳ در حال آماده‌سازی صدا…';
  try {
    if (engine !== 'tinyava' && plain.length > 380) {
      const { truncated } = await speakChunkedText(plain, btn, engine, voice, seq, opts);
      if (seq !== state.ttsRequestSeq) return;
      if (truncated && !(opts && opts.silent)) toast('پاسخ طولانی بود؛ بخش اول آن خوانده می‌شود.');
      btn.classList.remove('speaking');
      btn.textContent = btn.dataset.label || '🔊 خواندن پاسخ';
      return;
    }
    const { blob, truncated } = await buildSpeechBlob(plain, engine, voice, seq);
    if (seq !== state.ttsRequestSeq) return;
    if (truncated && !(opts && opts.silent)) toast('پاسخ طولانی بود؛ بخش اول آن خوانده می‌شود.');
    btn.textContent = '⏹ توقف صدا';
    playSpeechBlob(blob, {
      silent: !!(opts && opts.silent),
      onEnded: () => {
        if (seq !== state.ttsRequestSeq) return;
        btn.classList.remove('speaking');
        btn.textContent = btn.dataset.label || '🔊 خواندن پاسخ';
      },
    });
  } catch (err) {
    if (seq !== state.ttsRequestSeq) return;
    resetSpeakButtons();
    if (err && err.message === 'cancelled') return;
    if (opts && opts.silent) return;
    const label = TTS_ENGINE_LABELS[engine] || 'موتور خواندن';
    toast(`خواندن با ${label} ناموفق بود: ${err.message || 'خطای نامشخص'}`, 'err');
  }
}

async function changeTtsEngine() {
  const select = $('#tts-engine-select');
  if (!select) return;
  const engine = select.value;
  if (!isTtsEngineAvailable(engine)) {
    renderTtsControls();
    if (engine === 'tinyava') toast('اول مدل آفلاین tiny-ava را از همین بخش دانلود کن.', 'err');
    else if (engine === 'ai') {
      const info = ttsEnginesInfo().ai || {};
      toast(info.reason || 'خواندن با مدل هوش مصنوعی برای سرویس فعال در دسترس نیست.', 'err');
    }
    return;
  }
  try {
    const data = await api('/api/settings', { method: 'POST', body: { tts_engine: engine } });
    if (data.settings) state.settings = data.settings;
    renderTtsControls();
    playTtsPreview();
  } catch (err) {
    toast(err.message, 'err');
    renderTtsControls();
  }
}

async function changeTtsVoice() {
  const select = $('#tts-voice-select');
  if (!select) return;
  const engine = getEffectiveTtsEngine();
  const voice = select.value;
  if (!voice) return;
  try {
    const data = await api('/api/settings', { method: 'POST', body: { tts_voices: { [engine]: voice } } });
    if (data.settings) state.settings = data.settings;
    else if (state.settings) {
      state.settings.tts_voices = state.settings.tts_voices || {};
      state.settings.tts_voices[engine] = voice;
    }
    renderTtsControls();
    playTtsPreview();
  } catch (err) {
    toast(err.message, 'err');
    renderTtsControls();
  }
}

function createSpeakButton(getText, label = '🔊 خواندن پاسخ') {
  const btn = document.createElement('button');
  btn.type = 'button';
  btn.className = 'speak-btn';
  btn.dataset.label = label;
  btn.textContent = label;
  btn.addEventListener('click', (ev) => {
    ev.stopPropagation();
    speakMessageText(getText(), btn);
  });
  return btn;
}

function scrollChat() {
  const box = $('#messages');
  box.scrollTop = box.scrollHeight;
}

function renderAttachedSources() {
  const box = $('#attached-sources');
  const ids = Array.from(state.attachedSourceIds);
  box.innerHTML = '';
  ids.forEach((id) => {
    const src = state.sources.find((s) => s.id === id);
    if (!src) return;
    const chip = document.createElement('span');
    chip.className = 'attached-chip';
    chip.innerHTML = `<span>${escapeHtml(src.title)}</span>`;
    const x = document.createElement('button');
    x.textContent = '✕';
    x.title = 'حذف از گفتگو';
    x.addEventListener('click', () => {
      state.attachedSourceIds.delete(id);
      renderAttachedSources();
    });
    chip.appendChild(x);
    box.appendChild(chip);
  });
}

async function sendMessage(textFromInput, opts = {}) {
  if (state.sending) return false;
  const input = $('#chat-input');
  const text = (textFromInput ?? input.value).trim();
  if (!text) return false;
  const needsKey = state.settings
    ? (state.settings.needs_key !== undefined ? state.settings.needs_key : state.settings.provider !== 'ollama')
    : true;
  if (!state.settings || (needsKey && !state.settings.has_key)) {
    toast('برای گفتگو ابتدا کلید API را در تنظیمات وارد کن.', 'err');
    openProviderSettings();
    return false;
  }
  state.sending = true;
  playSound('send');
  $('#send-btn').disabled = true;
  input.value = '';
  autoResizeTextarea();
  $('#empty-chat').hidden = true;

  const userMsg = { role: 'user', content: text };
  const assistantMsg = { role: 'assistant', content: '', citations: [] };
  state.messages.push(userMsg, assistantMsg);
  const box = $('#messages');
  box.appendChild(buildMessageEl('user', text));
  const assistantRow = buildMessageEl('assistant', '');
  box.appendChild(assistantRow);
  const bubble = $('.msg-bubble', assistantRow);
  let streamText = '';
  let statusActive = false;
  let thinkingTimer = null;
  const showThinking = () => {
    if (streamText || statusActive) return;
    const phrase = THINKING_PHRASES[Math.floor(Math.random() * THINKING_PHRASES.length)];
    bubble.innerHTML = `<span class="loading-line"><span class="spinner"></span> ${escapeHtml(phrase)}</span>`;
  };
  showThinking();
  thinkingTimer = setInterval(showThinking, 3600);
  scrollChat();

  const sourceIds = Array.from(state.attachedSourceIds);
  let finished = false;
  try {
    const res = await fetch('/api/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        session_id: state.currentSessionId,
        message: text,
        source_ids: sourceIds,
        interactive: !!state.interactiveMode,
        voice: !!opts.voice,
      }),
    });
    if (!res.ok) {
      let errData = null;
      try { errData = await res.json(); } catch (e) { /* ignore */ }
      throw new Error((errData && errData.error) || `خطای سرور (${res.status})`);
    }
    const reader = res.body.getReader();
    const decoder = new TextDecoder('utf-8');
    let buffer = '';
    let streamError = '';
    let receivedSound = false;
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let idx;
      while ((idx = buffer.indexOf('\n\n')) !== -1) {
        const rawEvent = buffer.slice(0, idx);
        buffer = buffer.slice(idx + 2);
        const dataLine = rawEvent.split('\n').find((l) => l.startsWith('data:'));
        if (!dataLine) continue;
        let evt;
        try {
          evt = JSON.parse(dataLine.slice(5).trim());
        } catch (e) {
          continue;
        }
        if (evt.type === 'start') {
          if (evt.session_id) {
            state.currentSessionId = evt.session_id;
            renderSessionSelect();
          }
        } else if (evt.type === 'citations') {
          assistantMsg.citations = Array.isArray(evt.citations) ? evt.citations : [];
        } else if (evt.type === 'delta') {
          if (thinkingTimer) { clearInterval(thinkingTimer); thinkingTimer = null; }
          if (!receivedSound) {
            receivedSound = true;
            playSound('receive');
          }
          streamText += evt.text || '';
          assistantMsg.content = streamText;
          bubble.innerHTML = renderMarkdown(streamText) + '<span class="typing-cursor"></span>';
          scrollChat();
          if (typeof opts.onDelta === 'function') {
            try { opts.onDelta(streamText); } catch (e) { /* ignore */ }
          }
        } else if (evt.type === 'status') {
          if (!streamText) {
            statusActive = true;
            bubble.innerHTML = `<span class="loading-line"><span class="spinner"></span> ${escapeHtml(evt.text || '')}</span>`;
          }
        } else if (evt.type === 'error') {
          streamError = evt.error || 'خطا در دریافت پاسخ';
        } else if (evt.type === 'done') {
          finished = true;
        }
      }
    }
    if (streamError) throw new Error(streamError);
    if (!streamText.trim()) throw new Error('پاسخ خالی از مدل دریافت شد.');
    assistantMsg.content = streamText.trim();
    bubble.innerHTML = renderMarkdown(assistantMsg.content);
    bubble.appendChild(createSpeakButton(() => assistantMsg.content));
    const citationEl = createCitationList(assistantMsg.citations || []);
    if (citationEl) bubble.appendChild(citationEl);
    if (!opts.voice && autoReadEnabled()) autoSpeakText(assistantMsg.content, { requireAutoRead: true });
    finished = true;
    if (typeof opts.onDone === 'function') {
      try { opts.onDone(assistantMsg.content, assistantMsg.citations || []); } catch (e) { /* ignore */ }
    }
    return true;
  } catch (err) {
    finished = false; // stream ended abruptly or silently; no 'done' event received
    // Remove the empty assistant placeholder if nothing was received.
    if (!assistantMsg.content) {
      state.messages = state.messages.filter((m) => m !== assistantMsg);
      assistantRow.remove();
    }
    toast(err.message || 'خطا در ارتباط با سرور', 'err');
    if (err.needsKey || (err.message && (err.message.includes('کلید API') || err.message.includes('کلید تنظیم نشده')))) {
      openProviderSettings();
    }
    if (typeof opts.onError === 'function') {
      try { opts.onError(err); } catch (e) { /* ignore */ }
    }
    return false;
  } finally {
    if (thinkingTimer) { clearInterval(thinkingTimer); thinkingTimer = null; }
    state.sending = false;
    $('#send-btn').disabled = false;
    if (finished) {
      await loadSessions();
      renderSessionSelect();
      maybeAutoSummarize();
    }
    scrollChat();
    if (!(state.voiceChat && state.voiceChat.active)) input.focus();
  }
}

/* ===================== Voice Chat (1.2.0 experimental) ===================== */
const VOICE_VAD = {
  silenceMs: 1800,
  minVoiceMs: 220,
  maxUtterMs: 30000,
  prerollSec: 0.32,
  minThreshold: 0.010,
  maxThreshold: 0.035,
};

function hideVoicePermission() {
  const box = $('#voice-permission');
  if (box) box.hidden = true;
  const stage = $('#voice-stage');
  if (stage) stage.classList.remove('permission-open');
}

function showVoicePermission(message) {
  const box = $('#voice-permission');
  if (!box) return;
  const text = $('#voice-permission-text');
  if (text) {
    text.textContent = message || 'برای صحبت با LeCat، اجازه دسترسی به میکروفون لازم است. اگر قبلاً اجازه ندادی، از اینجا دوباره درخواست کن یا در تنظیمات ویندوز، دسترسی میکروفون را برای LeCat فعال کن.';
  }
  box.hidden = false;
  const stage = $('#voice-stage');
  if (stage) stage.classList.add('permission-open');
  const vc = ensureVoiceChat();
  vc.permissionDenied = true;
}

function retryVoiceMic() {
  const vc = ensureVoiceChat();
  if (!vc.active) return;
  hideVoicePermission();
  vc.permissionDenied = false;
  vc.muted = false;
  vc.starting = false;
  vc.turnActive = false;
  vc.turnDone = true;
  vc.turnSeq += 1;
  cancelVoiceRestart();
  stopVoiceCapture();
  stopVoiceSpeech();
  updateVoiceHeard('', false);
  updateVoiceReply('', false);
  cancelVoiceRestart();
  setVoiceStatus('idle', 'آماده…', 'در حال درخواست دسترسی میکروفون…');
  vc.restartTimer = setTimeout(() => {
    vc.restartTimer = null;
    if (!vc.active || vc.muted || vc.turnActive) return;
    setVoiceStatus('listening', 'گوش می‌دهم…', 'هر وقت حرفت تمام شد، خودم جواب می‌دم.');
    startVoiceListening();
  }, 200);
}

async function openMicSettings() {
  try {
    await api('/api/system/open-mic-settings', { method: 'POST', body: {} });
    toast('تنظیمات میکروفون ویندوز باز شد؛ دسترسی میکروفون را روشن کن و بعد «درخواست دوباره دسترسی» را بزن.', 'ok');
  } catch (err) {
    toast(err.message, 'err');
  }
}

function ensureVoiceChat() {
  if (!state.voiceChat) {
    state.voiceChat = {
      active: false,
      permissionDenied: false,
      muted: false,
      status: 'idle',
      starting: false,
      capture: null,
      captureSeq: 0,
      turnActive: false,
      turnDone: true,
      turnSeq: 0,
      interruptedTurn: null,
      pendingTurn: null,
      replyRaw: '',
      speechCursor: 0,
      speechQueue: [],
      speechGeneration: 0,
      speechPumpGen: 0,
      audio: null,
      audioUrl: '',
      audioFinish: null,
      restartTimer: null,
      ttsErrorShown: false,
      showText: false,
      mascot: null,
      mascotTimer: null,
    };
  }
  return state.voiceChat;
}

function voiceBlobToBase64(blob) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const value = String(reader.result || '');
      const idx = value.indexOf(',');
      resolve(idx >= 0 ? value.slice(idx + 1) : value);
    };
    reader.onerror = () => reject(new Error('خواندن صدای ضبط‌شده ناموفق بود.'));
    reader.readAsDataURL(blob);
  });
}

function updateVoiceLiveVisibility() {
  const vc = ensureVoiceChat();
  const box = $('#voice-live');
  if (!box) return;
  const anyVisible = ['#voice-heard', '#voice-reply', '#voice-citations'].some((sel) => {
    const el = $(sel);
    return el && !el.hidden;
  });
  const show = !!(vc.showText && anyVisible);
  box.hidden = !show;
  const stage = $('#voice-stage');
  if (stage) stage.classList.toggle('has-live', show);
}

function toggleVoiceText() {
  const vc = ensureVoiceChat();
  vc.showText = !vc.showText;
  const btn = $('#voice-text-toggle');
  if (btn) btn.setAttribute('aria-pressed', vc.showText ? 'true' : 'false');
  updateVoiceLiveVisibility();
  const box = $('#voice-live');
  if (box && vc.showText) box.scrollTop = box.scrollHeight;
}

function updateVoiceHeard(text, interim = false) {
  const el = $('#voice-heard');
  if (!el) return;
  const value = String(text || '').trim();
  if (!value) {
    el.hidden = true;
    el.textContent = '';
    el.classList.remove('voice-interim');
  } else {
    el.hidden = false;
    el.textContent = value;
    el.classList.toggle('voice-interim', !!interim);
  }
  const box = $('#voice-live');
  if (box) box.scrollTop = box.scrollHeight;
  updateVoiceLiveVisibility();
}

function updateVoiceReply(text, visible = true) {
  const el = $('#voice-reply');
  if (!el) return;
  const value = String(text || '').trim();
  if (!value || !visible) {
    el.hidden = true;
    el.textContent = '';
  } else {
    el.hidden = false;
    el.textContent = value;
  }
  const box = $('#voice-live');
  if (box) box.scrollTop = box.scrollHeight;
  updateVoiceLiveVisibility();
}

function updateVoiceCitations(citations) {
  const el = $('#voice-citations');
  if (!el) return;
  const list = Array.isArray(citations) ? citations : [];
  if (!list.length) {
    el.hidden = true;
    el.textContent = '';
  } else {
    el.hidden = false;
    el.textContent = `📚 ${faNum(list.length)} مورد از منابع منبع‌محور استناد شد`;
  }
  updateVoiceLiveVisibility();
}

function ensureVoiceMascot() {
  const vc = ensureVoiceChat();
  if (vc.mascot) return vc.mascot;
  const el = $('#voice-mascot');
  if (!el || !window.LeCatVoice || typeof window.LeCatVoice.create !== 'function') return null;
  try {
    vc.mascot = window.LeCatVoice.create(el);
  } catch (err) {
    vc.mascot = null;
  }
  return vc.mascot;
}

function stopVoiceMascotPulse() {
  const vc = ensureVoiceChat();
  if (vc.mascotTimer) {
    clearInterval(vc.mascotTimer);
    vc.mascotTimer = null;
  }
}

function syncVoiceMascot(statusName) {
  const vc = ensureVoiceChat();
  const mascot = ensureVoiceMascot();
  if (!mascot) return;
  const stage = $('#voice-stage');
  const applyLevel = (value) => {
    const v = Math.max(0, Math.min(1, Number(value) || 0));
    try { mascot.setLevel(v); } catch (err) { /* ignore */ }
    if (stage) stage.style.setProperty('--v-level', v.toFixed(2));
  };
  const map = {
    listening: 'listening',
    hearing: 'listening',
    thinking: 'thinking',
    speaking: 'speaking',
    error: 'idle',
    muted: 'idle',
    idle: 'idle',
  };
  const stateName = map[statusName] || 'idle';
  try { mascot.setState(stateName); } catch (err) { /* ignore */ }
  if (statusName !== 'listening' && statusName !== 'hearing' && statusName !== 'speaking') {
    stopVoiceMascotPulse();
    applyLevel(0);
    return;
  }
  if (vc.mascotTimer) return;
  let tick = 0;
  vc.mascotTimer = setInterval(() => {
    if (!vc.active || !vc.mascot) return;
    let level = 0;
    if (vc.status === 'hearing') {
      tick += 0.11;
      level = 0.32 + Math.abs(Math.sin(tick * 2.6)) * 0.55;
    } else if (vc.status === 'speaking') {
      tick += 0.16;
      level = 0.34 + Math.abs(Math.sin(tick * 2.9)) * 0.58;
    } else if (vc.status === 'listening') {
      tick += 0.05;
      level = 0.06 + Math.abs(Math.sin(tick * 1.3)) * 0.08;
    }
    applyLevel(level);
  }, 70);
}

function setVoiceStatus(name, title, sub) {
  const vc = ensureVoiceChat();
  vc.status = name;
  if (name !== 'error') hideVoicePermission();
  const orb = $('#voice-orb');
  const stateName = {
    listening: 'listening',
    hearing: 'listening',
    thinking: 'thinking',
    speaking: 'speaking',
    error: 'error',
    muted: 'muted',
    idle: 'idle',
  }[name] || 'idle';
  if (orb) orb.dataset.state = stateName;
  const stage = $('#voice-stage');
  if (stage) {
    stage.dataset.state = name || stateName;
    if (name !== 'speaking' && name !== 'hearing') stage.style.setProperty('--v-level', '0');
  }
  const titleEl = $('#voice-status');
  if (titleEl && title !== undefined) titleEl.textContent = title;
  const subEl = $('#voice-substatus');
  if (subEl && sub !== undefined) subEl.textContent = sub;
  const interrupt = $('#voice-interrupt-btn');
  if (interrupt) interrupt.hidden = name !== 'speaking';
  const muteBtn = $('#voice-mute-btn');
  if (muteBtn) {
    muteBtn.hidden = name === 'speaking';
    muteBtn.textContent = name === 'error'
      ? '🔄 تلاش دوباره'
      : (vc.muted ? '🎙️ روشن‌کردن میکروفون' : '🎙️ قطع میکروفون');
  }
  const sttSettingsBtn = $('#voice-stt-settings-btn');
  if (sttSettingsBtn) sttSettingsBtn.hidden = name !== 'error';
  syncVoiceMascot(name);
}

function cancelVoiceRestart() {
  const vc = ensureVoiceChat();
  if (vc.restartTimer) {
    clearTimeout(vc.restartTimer);
    vc.restartTimer = null;
  }
}

function stopVoiceAudio() {
  const vc = ensureVoiceChat();
  const audio = vc.audio;
  vc.audio = null;
  if (audio) {
    audio.lecatSilentStop = true;
    try { audio.onended = null; audio.onerror = null; audio.pause(); audio.currentTime = 0; audio.src = ''; } catch (e) { /* ignore */ }
  }
  if (vc.audioUrl) {
    try { URL.revokeObjectURL(vc.audioUrl); } catch (e) { /* ignore */ }
    vc.audioUrl = '';
  }
  if (vc.audioFinish) {
    const finish = vc.audioFinish;
    vc.audioFinish = null;
    try { finish(); } catch (e) { /* ignore */ }
  }
}

function stopVoiceSpeech() {
  const vc = ensureVoiceChat();
  vc.speechGeneration += 1;
  vc.speechPumpGen = 0;
  vc.speechQueue = [];
  stopVoiceAudio();
}

function stopVoiceCapture() {
  const vc = ensureVoiceChat();
  vc.captureSeq += 1;
  const cap = vc.capture;
  vc.capture = null;
  if (!cap) return;
  try { cap.processor.onaudioprocess = null; } catch (e) { /* ignore */ }
  try { cap.source.disconnect(); } catch (e) { /* ignore */ }
  try { cap.processor.disconnect(); } catch (e) { /* ignore */ }
  try { cap.silentGain.disconnect(); } catch (e) { /* ignore */ }
  try { cap.stream.getTracks().forEach((track) => { try { track.stop(); } catch (e) { /* ignore */ } }); } catch (e) { /* ignore */ }
  try { const closed = cap.ctx.close(); if (closed && closed.catch) closed.catch(() => {}); } catch (e) { /* ignore */ }
}

function synthVoiceAudioBlob(text, gen) {
  const vc = ensureVoiceChat();
  const engine = getEffectiveTtsEngine();
  const voice = getSelectedVoice(engine);
  const run = async () => {
    if (gen !== vc.speechGeneration) throw new Error('cancelled');
    if (engine === 'tinyava') {
      return getTinyAvaWavBlob(text, voice, state.ttsRequestSeq);
    }
    const data = await api('/api/tts', { method: 'POST', body: { text, engine, voice } });
    if (gen !== vc.speechGeneration) throw new Error('cancelled');
    return base64ToBlob(data.audio_base64, data.mime || 'audio/mpeg');
  };
  return run();
}

function playVoiceAudioBlob(blob, gen) {
  const vc = ensureVoiceChat();
  return new Promise((resolve, reject) => {
    if (gen !== vc.speechGeneration || !vc.active) { resolve(); return; }
    stopVoiceAudio();
    const url = URL.createObjectURL(blob);
    const audio = new Audio(url);
    vc.audio = audio;
    vc.audioUrl = url;
    let done = false;
    const finish = (err) => {
      if (done) return;
      done = true;
      if (vc.audio === audio) vc.audio = null;
      if (vc.audioUrl === url) vc.audioUrl = '';
      if (vc.audioFinish === finishRef) vc.audioFinish = null;
      try { URL.revokeObjectURL(url); } catch (e) { /* ignore */ }
      if (err) reject(err); else resolve();
    };
    const finishRef = () => finish(null);
    vc.audioFinish = finishRef;
    audio.onended = () => finish(null);
    audio.onerror = () => finish(new Error('پخش صدای پاسخ ناموفق بود.'));
    const played = audio.play();
    if (played && played.catch) {
      played.catch((err) => {
        if (audio.lecatSilentStop || gen !== vc.speechGeneration) { finish(null); return; }
        finish(err || new Error('پخش صدا ناموفق بود.'));
      });
    }
  });
}

function ensureVoiceSpeechPump() {
  const vc = ensureVoiceChat();
  if (vc.speechPumpGen) return;
  const gen = vc.speechGeneration;
  vc.speechPumpGen = gen;
  let prefetched = null; // {promise}
  const startSynth = (text) => {
    const p = synthVoiceAudioBlob(text, gen);
    p.catch(() => {});
    return p;
  };
  (async () => {
    try {
      while (gen === vc.speechGeneration && vc.speechPumpGen === gen && (vc.speechQueue.length || prefetched)) {
        let current;
        if (prefetched) {
          current = prefetched;
          prefetched = null;
        } else {
          const text = vc.speechQueue.shift();
          if (!text) break;
          current = { promise: startSynth(text) };
        }
        if (vc.speechQueue.length && !prefetched) {
          const nextText = vc.speechQueue.shift();
          prefetched = { promise: startSynth(nextText) };
        }
        let blob;
        try {
          blob = await current.promise;
        } catch (err) {
          if (gen !== vc.speechGeneration) break;
          if (err && err.message === 'cancelled') break;
          if (!vc.ttsErrorShown) {
            vc.ttsErrorShown = true;
            toast(`پخش صدای پاسخ ناموفق بود: ${(err && err.message) || 'خطای نامشخص'}`, 'err');
          }
          continue;
        }
        if (gen !== vc.speechGeneration || vc.speechPumpGen !== gen || !vc.active) break;
        setVoiceStatus('speaking', 'دارم جواب می‌دم…', 'برای قطع، «✋ قطع و صحبت» یا دکمه قطع میکروفون را بزن.');
        try {
          await playVoiceAudioBlob(blob, gen);
        } catch (err) {
          if (gen !== vc.speechGeneration) break;
          if (!vc.ttsErrorShown) {
            vc.ttsErrorShown = true;
            toast(`پخش صدای پاسخ ناموفق بود: ${(err && err.message) || 'خطای نامشخص'}`, 'err');
          }
        }
        if (gen !== vc.speechGeneration || vc.speechPumpGen !== gen || !vc.active) break;
        if (vc.speechQueue.length && !prefetched) {
          const nextText = vc.speechQueue.shift();
          prefetched = { promise: startSynth(nextText) };
        }
      }
    } finally {
      if (vc.speechPumpGen === gen) {
        vc.speechPumpGen = 0;
        if (vc.speechQueue.length && vc.speechGeneration === gen && vc.active) {
          ensureVoiceSpeechPump();
        } else {
          maybeVoiceTurnComplete();
        }
      }
    }
  })();
}

function enqueueVoiceSentence(segment) {
  const vc = ensureVoiceChat();
  let plain = '';
  try { plain = markdownToPlainText(String(segment || '')); } catch (e) { plain = String(segment || ''); }
  plain = plain.replace(/\s+/g, ' ').trim();
  if (!plain || plain.length < 2) return;
  if (!/[A-Za-z0-9\u0600-\u06FF]/.test(plain)) return;
  vc.speechQueue.push(plain);
  ensureVoiceSpeechPump();
}

function feedVoiceSpeech(fullText) {
  const vc = ensureVoiceChat();
  const raw = String(fullText || '');
  let cursor = vc.speechCursor || 0;
  if (cursor > raw.length) cursor = 0;
  const endChars = '.!?؟…؛;';
  for (let i = cursor; i < raw.length; i += 1) {
    const ch = raw[i];
    if (ch === '\n') {
      enqueueVoiceSentence(raw.slice(cursor, i));
      cursor = i + 1;
      continue;
    }
    if (endChars.includes(ch)) {
      let j = i + 1;
      while (j < raw.length && /[»”"')\]]/.test(raw[j])) j += 1;
      if (j < raw.length && /\s/.test(raw[j])) {
        enqueueVoiceSentence(raw.slice(cursor, j));
        cursor = j;
        i = j - 1;
      }
    }
  }
  vc.speechCursor = cursor;
}

function flushVoiceSpeech(fullText) {
  const vc = ensureVoiceChat();
  const raw = String(fullText || '');
  const cursor = Math.min(vc.speechCursor || 0, raw.length);
  const rest = raw.slice(cursor).trim();
  vc.speechCursor = raw.length;
  if (rest) enqueueVoiceSentence(rest);
}

function maybeVoiceTurnComplete() {
  const vc = ensureVoiceChat();
  if (!vc.active) return;
  if (!vc.turnDone) return;
  if (vc.speechPumpGen || vc.speechQueue.length) return;
  if (vc.pendingTurn) {
    const pending = vc.pendingTurn;
    vc.pendingTurn = null;
    submitVoiceTurn(pending);
    return;
  }
  if (vc.muted) {
    setVoiceStatus('muted', 'میکروفون قطع است', 'برای ادامه دکمه «روشن‌کردن میکروفون» را بزن.');
    return;
  }
  if (vc.status === 'error') return;
  vc.turnActive = false;
  if (vc.capture || vc.starting) return;
  if (vc.restartTimer) return;
  cancelVoiceRestart();
  setVoiceStatus('listening', 'گوش می‌دهم…', 'هر وقت حرفت تمام شد، خودم جواب می‌دم.');
  vc.restartTimer = setTimeout(() => {
    vc.restartTimer = null;
    if (!vc.active || vc.muted) return;
    if (vc.turnActive || vc.capture || vc.starting) return;
    if (vc.speechPumpGen || vc.speechQueue.length) return;
    if (vc.status === 'error') return;
    startVoiceListening();
  }, 280);
}

async function startVoiceListening() {
  return startBackendVoiceListening();
}

async function startBackendVoiceListening() {
  const vc = ensureVoiceChat();
  if (!vc.active || vc.muted || vc.turnActive || vc.capture || vc.starting) return;
  if (vc.speechPumpGen || vc.speechQueue.length) return;
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    setVoiceStatus('error', 'میکروفون در دسترس نیست', 'این محیط از ضبط صدا پشتیبانی نمی‌کند؛ LeCat را در مرورگر Edge یا Chrome باز کن.');
    return;
  }
  cancelVoiceRestart();
  try {
    const st = await api('/api/voice/stt/status');
    if (!vc.active || vc.muted || vc.turnActive) return;
    const local = st.local || {};
    if (!local.installed) {
      if (local.state === 'downloading') {
        setVoiceStatus('error', 'مدل آفلاین در حال دانلود است', 'در تنظیمات، بخش «مدیریت صداها»، پیشرفت دانلود را ببین و بعد از پایان دوباره تلاش کن.');
      } else {
        setVoiceStatus('error', 'مدل آفلاین آماده نیست', 'در تنظیمات، بخش «مدیریت صداها»، مدل تشخیص گفتار آفلاین (TinyASR) را دانلود کن.');
      }
      return;
    }
  } catch (err) {
    if (!vc.active) return;
    setVoiceStatus('error', 'بررسی مدل آفلاین ناموفق بود', 'ارتباط با سرور LeCat برقرار نشد؛ دوباره تلاش کن.');
    return;
  }
  vc.starting = true;
  if (window.LeCatTinyASR) window.LeCatTinyASR.prepare();
  const token = ++vc.captureSeq;
  setVoiceStatus('listening', 'گوش می‌دهم…', 'هر وقت حرفت تمام شد، خودم جواب می‌دم.');
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
  } catch (err) {
    vc.starting = false;
    if (token !== vc.captureSeq || !vc.active) return;
    const name = err && err.name;
    if (name === 'NotAllowedError' || name === 'SecurityError' || name === 'PermissionDeniedError') {
      const isSecurity = name === 'SecurityError';
      const msg = isSecurity
        ? 'این محیط اجازه دسترسی به میکروفون را نمی‌دهد. اگر در مرورگر باز کرده‌ای، از آیکون میکروفون کنار آدرس صفحه اجازه بده یا LeCat را با پنجره دسکتاپ اجرا کن.'
        : 'اجازه میکروفون داده نشد. روی «درخواست دوباره دسترسی» بزن؛ اگر پنجره اجازه ظاهر شد آن را تایید کن. اگر قبلاً رد کرده‌ای یا در ویندوز بسته است، از «تنظیمات میکروفون ویندوز» دسترسی میکروفون را برای برنامه‌های دسکتاپ و LeCat روشن کن.';
      setVoiceStatus('error', 'دسترسی میکروفون فعال نیست', 'برای صحبت با LeCat اجازه میکروفون لازم است.');
      showVoicePermission(msg);
      return;
    }
    let msg = 'میکروفون در دسترس نیست؛ اتصال میکروفون و دسترسی برنامه را بررسی کن.';
    let title = 'میکروفون باز نشد';
    if (name === 'NotFoundError' || name === 'DevicesNotFoundError') {
      msg = 'میکروفونی پیدا نشد؛ یک میکروفون وصل کن و دوباره تلاش کن.';
      title = 'میکروفونی پیدا نشد';
    } else if (name === 'NotReadableError') {
      msg = 'میکروفون توسط برنامه دیگری در حال استفاده است.';
      title = 'میکروفون در دسترس نیست';
    }
    hideVoicePermission();
    setVoiceStatus('error', title, msg);
    return;
  }
  hideVoicePermission();
  if (!vc.active || vc.muted || vc.turnActive || token !== vc.captureSeq) {
    vc.starting = false;
    try { stream.getTracks().forEach((t) => t.stop()); } catch (e) { /* ignore */ }
    return;
  }
  let ctx;
  try {
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    try { ctx = new AudioCtx({ sampleRate: 16000 }); } catch (e) { ctx = new AudioCtx(); }
  } catch (err) {
    vc.starting = false;
    try { stream.getTracks().forEach((t) => t.stop()); } catch (e) { /* ignore */ }
    setVoiceStatus('error', 'پردازش صدا پشتیبانی نمی‌شود', 'مرورگر یا WebView فعلی اجازه پردازش صدای میکروفون را نمی‌دهد.');
    return;
  }
  try { if (ctx.state === 'suspended') await ctx.resume(); } catch (e) { /* ignore */ }
  vc.starting = false;
  if (!vc.active || vc.muted || vc.turnActive || token !== vc.captureSeq) {
    try { stream.getTracks().forEach((t) => t.stop()); } catch (e) { /* ignore */ }
    try { ctx.close(); } catch (e) { /* ignore */ }
    return;
  }
  const source = ctx.createMediaStreamSource(stream);
  const processor = ctx.createScriptProcessor(2048, 1, 1);
  const silentGain = ctx.createGain();
  silentGain.gain.value = 0;
  source.connect(processor);
  processor.connect(silentGain);
  silentGain.connect(ctx.destination);
  const cap = { stream, ctx, source, processor, silentGain };
  vc.capture = cap;

  const frameDurMs = (2048 / ctx.sampleRate) * 1000;
  const ringMax = Math.max(3, Math.ceil((VOICE_VAD.prerollSec * 1000) / frameDurMs));
  let ring = [];
  let started = false;
  let frames = [];
  let voicedMs = 0;
  let quietMs = 0;
  let noiseFloor = 0.01;
  let calibrating = 0;
  let finalized = false;

  processor.onaudioprocess = (ev) => {
    if (finalized || vc.capture !== cap || !vc.active || vc.muted || vc.turnActive) return;
    if (vc.status !== 'listening' && vc.status !== 'hearing') return;
    const input = ev.inputBuffer.getChannelData(0);
    const frame = new Float32Array(input.length);
    frame.set(input);
    let sum = 0;
    for (let i = 0; i < frame.length; i += 1) sum += frame[i] * frame[i];
    const rms = Math.sqrt(sum / frame.length);
    if (calibrating < 8) {
      if (rms < 0.04) noiseFloor = Math.min(0.03, noiseFloor * 0.7 + rms * 0.3);
      calibrating += 1;
    }
    const threshold = Math.min(VOICE_VAD.maxThreshold, Math.max(VOICE_VAD.minThreshold, noiseFloor * 2.5 + 0.004));
    const isVoice = rms > threshold;
    if (!started) {
      ring.push(frame);
      if (ring.length > ringMax) ring.shift();
      if (isVoice) {
        started = true;
        quietMs = 0;
        voicedMs = frameDurMs;
        frames = ring.slice();
        ring = [];
        updateVoiceHeard('🎙️ دارم به حرفت گوش می‌دم…', true);
        setVoiceStatus('hearing', 'دارم گوش می‌دم…', 'حرفت را که تمام کردی، خودم می‌فهمم.');
      }
      return;
    }
    frames.push(frame);
    if (isVoice) {
      voicedMs += frameDurMs;
      quietMs = 0;
    } else {
      quietMs += frameDurMs;
    }
    const totalMs = frames.length * frameDurMs;
    if ((quietMs >= VOICE_VAD.silenceMs && voicedMs >= VOICE_VAD.minVoiceMs) || totalMs >= VOICE_VAD.maxUtterMs) {
      finalized = true;
      finishVoiceUtterance(cap, frames, ctx.sampleRate);
    }
  };
}

async function finishVoiceUtterance(cap, frames, sampleRate) {
  const vc = ensureVoiceChat();
  if (vc.capture !== cap) return;
  stopVoiceCapture();
  if (!frames || !frames.length) {
    if (vc.active && !vc.muted && !vc.turnActive) startVoiceListening();
    return;
  }
  let total = 0;
  frames.forEach((f) => { total += f.length; });
  const samples = new Float32Array(total);
  let offset = 0;
  frames.forEach((f) => { samples.set(f, offset); offset += f.length; });
  const durationSec = total / sampleRate;
  if (durationSec < 0.18) {
    updateVoiceHeard('', false);
    if (vc.active && !vc.muted && !vc.turnActive) startVoiceListening();
    return;
  }
  updateVoiceHeard('🎙️ دارم حرفت را به متن تبدیل می‌کنم…', true);
  setVoiceStatus('thinking', 'دارم حرفت را می‌فهمم…', 'چند لحظه صبر کن.');
  try {
    if (!window.LeCatTinyASR) throw new Error('موتور تشخیص گفتار آفلاین در دسترس نیست؛ صفحه را دوباره باز کن.');
    const text = String(await window.LeCatTinyASR.transcribe(samples, sampleRate) || '').trim();
    if (!vc.active) return;
    if (!text) {
      updateVoiceHeard('', false);
      setVoiceStatus('listening', 'گوش می‌دهم…', 'چیزی نشنیدم؛ دوباره و واضح‌تر بگو.');
      startVoiceListening();
      return;
    }
    updateVoiceHeard(text, false);
    await submitVoiceTurn(text);
  } catch (err) {
    if (!vc.active) return;
    updateVoiceHeard('', false);
    const message = (err && err.message) || 'تشخیص گفتار ناموفق بود.';
    setVoiceStatus('error', 'متوجه نشدم', message);
  }
}

async function submitVoiceTurn(text) {
  const vc = ensureVoiceChat();
  if (!vc.active) return;
  const clean = String(text || '').trim();
  if (!clean) return;
  if (state.sending) {
    vc.pendingTurn = clean;
    return;
  }
  cancelVoiceRestart();
  stopVoiceCapture();
  stopVoiceSpeech();
  const turnSeq = ++vc.turnSeq;
  vc.turnActive = true;
  vc.turnDone = false;
  vc.replyRaw = '';
  vc.speechCursor = 0;
  vc.ttsErrorShown = false;
  vc.interruptedTurn = null;
  updateVoiceHeard(clean, false);
  updateVoiceReply('', false);
  updateVoiceCitations([]);
  setVoiceStatus('thinking', 'یه لحظه…', 'دارم جواب را از منبعت آماده می‌کنم.');
  let ok = false;
  try {
    ok = await sendMessage(clean, {
      voice: true,
      onDelta: (full) => {
        if (!vc.active || turnSeq !== vc.turnSeq) return;
        vc.replyRaw = full;
        updateVoiceReply(markdownToPlainText(full), true);
        if (vc.interruptedTurn !== turnSeq) feedVoiceSpeech(full);
      },
      onDone: (full, citations) => {
        if (!vc.active || turnSeq !== vc.turnSeq) return;
        vc.replyRaw = full;
        updateVoiceReply(markdownToPlainText(full), true);
        updateVoiceCitations(citations);
        vc.turnDone = true;
        if (vc.interruptedTurn === turnSeq) { maybeVoiceTurnComplete(); return; }
        flushVoiceSpeech(full);
        maybeVoiceTurnComplete();
      },
      onError: (err) => {
        if (!vc.active || turnSeq !== vc.turnSeq) return;
        vc.turnDone = true;
        vc.turnActive = false;
        stopVoiceSpeech();
        setVoiceStatus('error', 'مشکلی پیش آمد', (err && err.message) || 'خطا در دریافت پاسخ');
      },
    });
  } catch (err) {
    if (turnSeq === vc.turnSeq) {
      vc.turnDone = true;
      vc.turnActive = false;
      stopVoiceSpeech();
      setVoiceStatus('error', 'مشکلی پیش آمد', (err && err.message) || 'خطا در دریافت پاسخ');
    }
  }
  if (!vc.active || turnSeq !== vc.turnSeq) return;
  if (vc.pendingTurn) {
    const pending = vc.pendingTurn;
    vc.pendingTurn = null;
    submitVoiceTurn(pending);
    return;
  }
  if (ok && vc.turnDone && vc.interruptedTurn !== turnSeq) {
    maybeVoiceTurnComplete();
  }
}

function interruptVoiceSpeech() {
  const vc = ensureVoiceChat();
  if (!vc.active) return;
  if (vc.turnActive || vc.status === 'speaking' || vc.speechPumpGen) {
    if (vc.turnActive) {
      vc.interruptedTurn = vc.turnSeq;
      vc.turnActive = false;
      vc.turnDone = true;
    }
    stopVoiceSpeech();
    cancelVoiceRestart();
    setVoiceStatus('listening', 'گوش می‌دهم…', 'بگو، حرف جدیدت را می‌شنوم.');
    startVoiceListening();
  }
}

async function toggleVoiceMute() {
  const vc = ensureVoiceChat();
  if (!vc.active) return;
  if (vc.status === 'error') {
    vc.muted = false;
    updateVoiceHeard('', false);
    startVoiceListening();
    return;
  }
  if (vc.muted) {
    vc.muted = false;
    cancelVoiceRestart();
    setVoiceStatus('listening', 'گوش می‌دهم…', 'هر وقت حرفت تمام شد، خودم جواب می‌دم.');
    startVoiceListening();
    return;
  }
  vc.muted = true;
  cancelVoiceRestart();
  stopVoiceCapture();
  setVoiceStatus('muted', 'میکروفون قطع است', 'برای ادامه دکمه «روشن‌کردن میکروفون» را بزن.');
}

function closeVoiceChat() {
  const vc = ensureVoiceChat();
  vc.active = false;
  vc.permissionDenied = false;
  vc.muted = false;
  vc.turnActive = false;
  vc.turnDone = true;
  vc.turnSeq += 1;
  vc.interruptedTurn = null;
  vc.pendingTurn = null;
  vc.replyRaw = '';
  vc.speechCursor = 0;
  cancelVoiceRestart();
  stopVoiceCapture();
  stopVoiceSpeech();
  hideVoicePermission();
  updateVoiceHeard('', false);
  updateVoiceReply('', false);
  updateVoiceCitations([]);
  stopVoiceMascotPulse();
  if (vc.mascot) {
    try { vc.mascot.destroy(); } catch (e) { /* ignore */ }
    vc.mascot = null;
  }
  // Free the offline speech engine from RAM when leaving voice chat.
  try {
    if (window.LeCatTinyASR) window.LeCatTinyASR.release();
    api('/api/voice/stt/release', { method: 'POST', body: {} }).catch(() => {});
  } catch (e) { /* ignore */ }
  const stage = $('#voice-stage');
  if (stage) {
    stage.hidden = true;
    stage.classList.remove('has-live');
    stage.dataset.state = 'idle';
    stage.style.setProperty('--v-level', '0');
  }
  const chatView = $('#view-chat');
  if (chatView) chatView.classList.remove('voice-chat-active');
  const input = $('#chat-input');
  if (input) input.focus();
}

async function openVoiceChat() {
  const vc = ensureVoiceChat();
  if (vc.active) return;
  const needsKey = state.settings
    ? (state.settings.needs_key !== undefined ? state.settings.needs_key : state.settings.provider !== 'ollama')
    : true;
  if (!state.settings || (needsKey && !state.settings.has_key)) {
    toast('برای ویس چت ابتدا کلید API را در تنظیمات وارد کن.', 'err');
    openProviderSettings();
    return;
  }
  // Stop any normal chat/TTS reading when entering voice chat.
  resetSpeakButtons();
  vc.active = true;
  vc.permissionDenied = false;
  hideVoicePermission();
  const chatView = $('#view-chat');
  if (chatView) chatView.classList.add('voice-chat-active');
  vc.muted = false;
  vc.turnActive = false;
  vc.turnDone = true;
  vc.turnSeq += 1;
  vc.interruptedTurn = null;
  vc.pendingTurn = null;
  vc.replyRaw = '';
  vc.speechCursor = 0;
  vc.speechQueue = [];
  vc.ttsErrorShown = false;
  vc.showText = false;
  const textToggle = $('#voice-text-toggle');
  if (textToggle) textToggle.setAttribute('aria-pressed', 'false');
  cancelVoiceRestart();
  stopVoiceCapture();
  stopVoiceSpeech();
  updateVoiceHeard('', false);
  updateVoiceReply('', false);
  updateVoiceCitations([]);
  const stage = $('#voice-stage');
  if (stage) stage.hidden = false;
  const chatArea = $('.chat-area');
  if (chatArea) {
    if (document.activeElement && chatArea.contains(document.activeElement)) {
      try { document.activeElement.blur(); } catch (e) { /* ignore */ }
    }
    chatArea.scrollTop = 0;
  }
  const typeInput = $('#voice-type-input');
  if (typeInput) typeInput.value = '';
  ensureVoiceMascot();
  cancelVoiceRestart();
  setVoiceStatus('idle', 'آماده…', 'یک لحظه…');
  vc.restartTimer = setTimeout(() => {
    vc.restartTimer = null;
    if (!vc.active || vc.muted || vc.turnActive) return;
    setVoiceStatus('listening', 'گوش می‌دهم…', 'هر وقت حرفت تمام شد، خودم جواب می‌دم.');
    startVoiceListening();
  }, 300);
}

function toggleInteractiveMode() {
  state.interactiveMode = !state.interactiveMode;
  const btn = $('#interactive-mode-btn');
  if (btn) {
    btn.classList.toggle('interactive-active', state.interactiveMode);
    btn.textContent = state.interactiveMode ? '🎓 یادگیری تعاملی: روشن' : '🎓 یادگیری تعاملی';
  }
  const input = $('#chat-input');
  if (input) {
    input.placeholder = state.interactiveMode
      ? 'موضوعی که می‌خواهی قدم‌به‌قدم یاد بگیری را بنویس…'
      : 'پیامت را بنویس…';
  }
  toast(state.interactiveMode
    ? 'حالت یادگیری تعاملی روشن شد؛ موضوع را بگو تا قدم‌به‌قدم با هم یاد بگیریم.'
    : 'حالت یادگیری تعاملی خاموش شد.', 'ok');
}

function autoResizeTextarea() {
  const input = $('#chat-input');
  input.style.height = 'auto';
  input.style.height = `${Math.min(150, input.scrollHeight)}px`;
}

function openAttachModal() {
  if (!state.sources.length) {
    openModal('افزودن منبع به گفتگو', '<p style="margin:0;line-height:1.9">هنوز منبعی در کتابخانه نداری. اول از بخش «کتابخانه و منابع» یک فایل اضافه کن.</p>', [
      { label: 'رفتن به کتابخانه', cls: 'btn-primary', onClick: () => { closeModal(); switchView('library'); } },
      { label: 'بستن', cls: 'btn-ghost', onClick: closeModal },
    ]);
    return;
  }
  const rows = state.sources.map((s) => {
    const checked = state.attachedSourceIds.has(s.id) ? 'checked' : '';
    return `<label class="check-row">
      <input type="checkbox" value="${s.id}" ${checked}>
      <span>${escapeHtml(s.title)}</span>
      <small>${faNum(s.pages_count)} صفحه</small>
    </label>`;
  }).join('');
  const modal = openModal('افزودن منبع به گفتگو', `<div class="checkbox-list" id="attach-list">${rows}</div>`, [
    {
      label: 'تایید',
      cls: 'btn-primary',
      onClick: () => {
        const ids = $$('#attach-list input:checked').map((i) => Number(i.value));
        state.attachedSourceIds = new Set(ids);
        renderAttachedSources();
        closeModal();
      },
    },
    { label: 'انصراف', cls: 'btn-ghost', onClick: closeModal },
  ]);
  modal.body.style.paddingTop = '14px';
}

/* ===================== Library ===================== */
async function loadSources() {
  try {
    const data = await api('/api/sources');
    state.sources = data.sources || [];
  } catch (err) {
    toast(err.message, 'err');
  }
  // Drop attached ids that no longer exist.
  const validIds = new Set(state.sources.map((s) => s.id));
  state.attachedSourceIds.forEach((id) => { if (!validIds.has(id)) state.attachedSourceIds.delete(id); });
  renderAttachedSources();
  renderSources();
  refreshQuizSources();
  refreshContentStudioSources();
  refreshStudyGuideSources();
  refreshNotebookSources();
  resumeAutoOcr();
}

/* ===================== Automatic local OCR (Ketab OCR in WebView2) ===================== */
function sourceNeedsOcrPages(src) {
  return (src && src.unreadable_pages ? src.unreadable_pages : []).filter((p) => p && p.status === 'needs_ocr' && p.page);
}

function sourceUnclearPages(src) {
  return (src && src.unreadable_pages ? src.unreadable_pages : []).filter((p) => p && p.status === 'unclear' && p.page);
}

function resumeAutoOcr() {
  if (!window.LeCatOCR) return;
  (state.sources || []).forEach((src) => enqueueAutoOcr(src));
}

function enqueueAutoOcr(src) {
  if (!src || !window.LeCatOCR || src.kind !== 'pdf') return;
  if (!sourceNeedsOcrPages(src).length) return;
  if (state.ocrAttempted.has(src.id) || state.ocrQueuedIds.has(src.id)) return;
  state.ocrQueuedIds.add(src.id);
  state.ocrQueue.push({
    sourceId: src.id,
    title: src.title || 'منبع',
    pages: sourceNeedsOcrPages(src).map((p) => p.page),
  });
  pumpOcrQueue();
}

async function pumpOcrQueue() {
  if (state.ocrActiveJob) return;
  const job = state.ocrQueue.shift();
  if (!job) return;
  state.ocrQueuedIds.delete(job.sourceId);
  state.ocrActiveJob = job;
  try {
    await runAutoOcrJob(job);
  } catch (err) {
    console.warn('auto OCR queue error', err);
  } finally {
    state.ocrActiveJob = null;
    if (state.ocrQueue.length) pumpOcrQueue();
  }
}

async function runAutoOcrJob(job) {
  state.ocrAttempted.add(job.sourceId);
  const run = { running: true, total: job.pages.length, index: 0, page: job.pages[0], statusText: 'آماده‌سازی موتور OCR…', lastError: '' };
  state.ocrRuns.set(job.sourceId, run);
  window.LeCatOCR.onStatus = (text) => {
    if (!run.running) return;
    run.statusText = text || 'در حال OCR…';
    renderSources();
  };
  renderSources();
  let okCount = 0, unclearCount = 0;
  for (let i = 0; i < job.pages.length; i += 1) {
    if (!(state.sources || []).some((s) => s.id === job.sourceId)) break;
    run.index = i;
    run.page = job.pages[i];
    run.statusText = 'در حال OCR…';
    renderSources();
    try {
      const res = await fetch(`/api/sources/${job.sourceId}/ocr/pages/${run.page}/image`, { cache: 'no-store' });
      if (!res.ok) throw new Error(`دریافت تصویر صفحه ناموفق بود (${res.status})`);
      const blob = await res.blob();
      const result = await window.LeCatOCR.recognize(blob);
      const save = await api(`/api/sources/${job.sourceId}/pages/${run.page}/ocr`, {
        method: 'POST',
        body: { text: result.text, confidence: result.confidence, engine: 'ketab' },
      });
      if (save.source) {
        const idx = state.sources.findIndex((s) => s.id === job.sourceId);
        if (idx >= 0) state.sources[idx] = save.source;
      }
      const pageStatus = save.page && save.page.status;
      if (pageStatus === 'ok') okCount += 1;
      else if (pageStatus === 'unclear') unclearCount += 1;
    } catch (err) {
      run.lastError = (err && err.message) || 'خطای OCR محلی';
      console.warn('auto OCR page failed', job.sourceId, run.page, err);
    }
  }
  run.running = false;
  state.ocrRuns.delete(job.sourceId);
  window.LeCatOCR.onStatus = null;
  renderSources();
  await loadSources();
  if (okCount || unclearCount) {
    const extra = unclearCount ? `، ${faNum(unclearCount)} صفحه مشکوک یا ناخوانا` : '';
    toast(`OCR خودکار «${job.title}»: ${faNum(okCount)} صفحه خوانده شد${extra}.`, unclearCount ? '' : 'ok');
  } else if (run.lastError) {
    toast(`OCR خودکار «${job.title}» ناموفق بود: ${run.lastError}`, 'err');
  }
}

function updateSourceSelection() {
  const info = $('#sources-selected-info');
  const btn = $('#delete-selected-sources-btn');
  const allBtn = $('#select-all-sources-btn');
  const ids = (state.sources || []).map((s) => s.id);
  const selected = ids.filter((id) => state.selectedSourceIds.has(id));
  if (info) {
    info.textContent = selected.length ? `${faNum(selected.length)} منبع انتخاب شده` : '';
    info.hidden = selected.length === 0;
  }
  if (btn) btn.disabled = selected.length === 0;
  if (allBtn) allBtn.textContent = (selected.length > 0 && selected.length === ids.length) ? 'لغو انتخاب همه' : 'انتخاب همه';
}

function renderSources() {
  const list = $('#source-list');
  const empty = $('#empty-sources');
  const validIds = new Set((state.sources || []).map((s) => s.id));
  state.selectedSourceIds = new Set(Array.from(state.selectedSourceIds).filter((id) => validIds.has(id)));
  $('#sources-count').textContent = state.sources.length
    ? `${faNum(state.sources.length)} منبع در کتابخانه`
    : '';
  empty.hidden = state.sources.length > 0;
  list.innerHTML = '';
  state.sources.forEach((src) => {
    const kind = src.kind || 'text';
    const card = document.createElement('div');
    const picked = state.selectedSourceIds.has(src.id);
    card.className = `source-card${picked ? ' selected' : ''}`;
    card.dataset.id = src.id;
    const unreadable = (src.unreadable_pages || []).length;
    const unclearCount = (src.unreadable_pages || []).filter((p) => p.status === 'unclear').length;
    const ocrRun = state.ocrRuns.get(src.id);
    const extLabel = ((src.filename || '').split('.').pop() || '').trim().toUpperCase().slice(0, 5);
    const badgeLabel = extLabel || KIND_LABELS[kind] || kind.toUpperCase();
    const warning = unreadable && !(ocrRun && ocrRun.running)
      ? `<span class="source-warning" title="صفحه/بخش‌های ${src.unreadable_pages.map((p) => p.page).join('، ')}">⚠ ${faNum(unreadable)} بخش ناخوانا${unclearCount ? ' یا مشکوک' : ''}</span>`
      : '';
    const ocrProgress = ocrRun && ocrRun.running
      ? `<span class="source-ocr-status"><span class="spinner"></span> ${escapeHtml(ocrRun.statusText || 'در حال OCR…')}${ocrRun.total ? ` — صفحه ${faNum(ocrRun.index + 1)} از ${faNum(ocrRun.total)}` : ''}</span>`
      : '';
    const chips = `${ocrProgress}${warning}`;
    card.innerHTML = `
      <div class="source-main">
        <input type="checkbox" class="source-check" data-source-select="${src.id}" ${picked ? 'checked' : ''} title="انتخاب منبع برای حذف دسته‌جمعی">
        <div class="kind-badge ${escapeHtml(kind)}">${escapeHtml(badgeLabel)}</div>
        <div class="source-info">
          <div class="source-title" title="${escapeHtml(src.title)}">${escapeHtml(src.title)}</div>
          <div class="source-meta">${faNum(src.pages_count)} صفحه/بخش • ${faNum(src.ok_pages)} قابل خواندن • ${formatChars(src.chars)} کاراکتر</div>
        </div>
      </div>
      <div class="source-foot">
        <div class="source-chips">${chips}</div>
        <div class="source-actions">
          <button class="btn btn-soft btn-sm source-preview-btn" data-src-action="preview" type="button">مشاهده متن</button>
          <button class="source-del-btn" data-src-action="delete" type="button" title="حذف منبع" aria-label="حذف منبع"><svg viewBox="0 0 24 24"><path d="M3 6h18M8 6V4h8v2M19 6l-1 14H6L5 6M10 11v6M14 11v6"/></svg></button>
        </div>
      </div>`;
    list.appendChild(card);
  });
  updateSourceSelection();
}

async function handleSourceAction(action, id) {
  const src = state.sources.find((s) => s.id === id);
  if (!src) return;
  if (action === 'delete') {
    const ok = await confirmDialog('حذف منبع', `منبع «${src.title}» حذف شود؟ کارت‌های ساخته‌شده از آن باقی می‌مانند.`, 'حذف کن');
    if (!ok) return;
    try {
      await api(`/api/sources/${id}`, { method: 'DELETE' });
      toast('منبع حذف شد.', 'ok');
      await loadSources();
    } catch (err) {
      toast(err.message, 'err');
    }
    return;
  }
  if (action === 'note') {
    createNoteFromSource(src);
    return;
  }
  if (action === 'preview') {
    openSourcePreview(id);
    return;
  }
  openGenerateModal(action, src);
}

async function startGeminiOcr(src, mode = 'suspect') {
  if (!src) return;
  if (!state.settings || !state.settings.has_gemini_key) {
    toast('برای OCR با Gemini ابتدا کلید Gemini را در تنظیمات وارد کن.', 'err');
    openProviderSettings();
    return;
  }
  if (src.kind !== 'pdf') {
    toast('OCR دوباره با Gemini فقط برای منابع PDF در دسترس است.', 'err');
    return;
  }
  const suspect = (src.unreadable_pages || []).filter((p) => p.status === 'needs_ocr' || p.status === 'unclear');
  state.previewAfterOcr = src.id;
  if (mode === 'all') {
    const total = Number(src.pages_count) || 0;
    const ok = await confirmDialog(
      'OCR همه صفحه‌ها با Gemini',
      `تصویر ${faNum(total)} صفحه از «${src.title}» برای OCR دوباره به Gemini فرستاده می‌شود و متن فعلی همه صفحه‌ها جایگزین می‌شود. ادامه می‌دهی؟`,
      'شروع OCR'
    );
    if (!ok) { state.previewAfterOcr = 0; return; }
    runOcr(src, { scope: 'all' });
    return;
  }
  if (!suspect.length) {
    state.previewAfterOcr = 0;
    toast('صفحه ناخوانا یا مشکوکی برای OCR با Gemini پیدا نشد.', 'ok');
    return;
  }
  const ok = await confirmDialog(
    'OCR صفحه‌های مشکوک با Gemini',
    `تصویر ${faNum(suspect.length)} صفحه مشکوک یا ناخوانا از «${src.title}» به Gemini فرستاده می‌شود تا متنشان دقیق‌تر استخراج شود. ادامه می‌دهی؟`,
    'شروع OCR'
  );
  if (!ok) { state.previewAfterOcr = 0; return; }
  runOcr(src, { pages: suspect.map((p) => p.page) });
}

async function runOcr(src, opts = {}) {
  const bodyHtml = `
    <div class="ocr-box">
      <p class="muted" style="margin:0 0 10px">در حال رونویسی صفحه‌های انتخاب‌شده «${escapeHtml(src.title)}» با Gemini…</p>
      <div class="ocr-status" id="ocr-status"><span class="loading-line"><span class="spinner"></span> در حال آماده‌سازی…</span></div>
      <div class="ocr-log" id="ocr-log"></div>
    </div>`;
  const modal = openModal('OCR دوباره با Gemini', bodyHtml, [], { wide: false });
  const log = $('#ocr-log');
  const status = $('#ocr-status');
  const appendLog = (text, kind) => {
    const div = document.createElement('div');
    div.className = `ocr-line ${kind === true || kind === 'ok' ? 'ok' : (kind === 'warn' ? 'warn' : 'err')}`;
    div.textContent = text;
    log.appendChild(div);
    log.scrollTop = log.scrollHeight;
  };
  const addCloseButton = () => {
    const btn = document.createElement('button');
    btn.className = 'btn btn-ghost';
    btn.textContent = 'بستن';
    btn.addEventListener('click', () => { closeModal(); state.previewAfterOcr = 0; });
    modal.foot.appendChild(btn);
  };
  try {
    const payload = {};
    if (Array.isArray(opts.pages) && opts.pages.length) payload.pages = opts.pages;
    if (opts.scope) payload.scope = opts.scope;
    const res = await fetch(`/api/sources/${src.id}/ocr`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    if (!res.ok) {
      let errData = null;
      try { errData = await res.json(); } catch (e) { /* ignore */ }
      throw new Error((errData && errData.error) || `خطای سرور (${res.status})`);
    }
    const reader = res.body.getReader();
    const decoder = new TextDecoder('utf-8');
    let buffer = '';
    let doneEvent = null;
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let idx;
      while ((idx = buffer.indexOf('\n\n')) !== -1) {
        const rawEvent = buffer.slice(0, idx);
        buffer = buffer.slice(idx + 2);
        const dataLine = rawEvent.split('\n').find((l) => l.startsWith('data:'));
        if (!dataLine) continue;
        let evt;
        try { evt = JSON.parse(dataLine.slice(5).trim()); } catch (e) { continue; }
        if (evt.type === 'start') {
          status.innerHTML = `<span class="loading-line"><span class="spinner"></span> ${faNum(evt.total)} صفحه برای رونویسی پیدا شد…</span>`;
        } else if (evt.type === 'progress') {
          status.innerHTML = `<span class="loading-line"><span class="spinner"></span> صفحه ${faNum(evt.index)} از ${faNum(evt.total)} — در حال رونویسی صفحه ${faNum(evt.page)}…</span>`;
        } else if (evt.type === 'page_done') {
          if (evt.status === 'ok') {
            const unclear = evt.page_status === 'unclear' || (evt.quality && evt.quality.ok === false);
            appendLog(`✓ صفحه ${faNum(evt.page)} خوانده شد (${formatChars(evt.chars)} کاراکتر)${unclear ? ' — متن مشکوک یا ناخوانا به نظر می‌رسد' : ''}`, unclear ? 'warn' : 'ok');
          } else {
            appendLog(`✕ صفحه ${faNum(evt.page)}: ${evt.error || 'خطا'}`, 'err');
          }
        } else if (evt.type === 'done') {
          doneEvent = evt;
        } else if (evt.type === 'error') {
          throw new Error(evt.error || 'خطا در OCR');
        }
      }
    }
    if (!doneEvent) throw new Error('پردازش OCR ناتمام ماند.');
    status.innerHTML = doneEvent.succeeded > 0
      ? `<strong style="color:var(--green)">✓ ${faNum(doneEvent.succeeded)} صفحه با Gemini رونویسی شد${doneEvent.unclear ? ` (${faNum(doneEvent.unclear)} صفحه مشکوک)` : ''}.</strong>`
      : '<strong style="color:var(--red)">هیچ صفحه‌ای رونویسی نشد.</strong>';
    if (doneEvent.failed) {
      appendLog(`${faNum(doneEvent.failed)} صفحه ناموفق بود.`, 'err');
    }
    addCloseButton();
    await loadSources();
    if (doneEvent.succeeded > 0) {
      toast(`${faNum(doneEvent.succeeded)} صفحه با Gemini رونویسی شد${doneEvent.unclear ? `؛ ${faNum(doneEvent.unclear)} صفحه هنوز مشکوک است` : ''}.`, doneEvent.unclear ? '' : 'ok');
    }
    const reopenId = state.previewAfterOcr;
    state.previewAfterOcr = 0;
    if (reopenId) setTimeout(() => openSourcePreview(reopenId), 50);
  } catch (err) {
    status.innerHTML = `<strong style="color:var(--red)">✕ ${escapeHtml(err.message)}</strong>`;
    addCloseButton();
    state.previewAfterOcr = 0;
    if (err.message && err.message.includes('کلید')) openProviderSettings();
  }
}

async function openSourcePreview(id) {
  openModal('در حال بارگذاری منبع…', '<div class="loading-line"><span class="spinner"></span> خواندن متن…</div>', [
    { label: 'بستن', cls: 'btn-ghost', onClick: closeModal },
  ], { wide: true });
  try {
    const data = await api(`/api/sources/${id}`);
    const src = data.source;
    state.previewSource = src;
    const statusMap = { ok: 'قابل خواندن', needs_ocr: 'اسکن — OCR نشده', unclear: 'مشکوک / ناخوانا', empty: 'خالی', error: 'خطا' };
    const pages = (src.pages || []).map((p) => {
      const statusLabel = statusMap[p.status] || 'خطا';
      const rawText = p.text ? escapeHtml(p.text) : 'متنی از این بخش استخراج نشد.';
      const unclearNote = p.status === 'unclear'
        ? '<div class="page-quality-warn">⚠ متن استخراج‌شده این بخش نامعلوم، ناخوانا یا مشکوک به نظر می‌رسد؛ ممکن است درست خوانده نشده باشد.</div>'
        : '';
      const text = p.text ? `${unclearNote}${rawText}` : rawText;
      return `<details class="page-block">
        <summary><span>صفحه/بخش ${faNum(p.page)}</span><span class="page-status ${escapeHtml(p.status)}">${statusLabel}</span></summary>
        <div class="page-text">${text}</div>
      </details>`;
    }).join('');
    const suspectPages = (src.pages || []).filter((p) => p.status === 'needs_ocr' || p.status === 'unclear');
    const unreadableCount = (src.unreadable_pages || []).length;
    const ocrRun = state.ocrRuns.get(src.id);
    let warn = '';
    if (ocrRun && ocrRun.running) {
      warn += `<div class="notice" style="margin-bottom:12px"><span class="spinner"></span> OCR خودکار در حال انجام است — صفحه ${faNum(ocrRun.index + 1)} از ${faNum(ocrRun.total)}. بعد از پایان دوباره متن را ببین.</div>`;
    } else if (unreadableCount) {
      warn += `<div class="notice" style="margin-bottom:12px">${faNum(unreadableCount)} بخش ناخوانا یا مشکوک است (صفحات: ${src.unreadable_pages.map((p) => faNum(p.page)).join('، ')}). LeCat از محتوای ناخوانا حدس نمی‌زند.</div>`;
    }
    let geminiBox = '';
    if (suspectPages.length) {
      const nums = suspectPages.map((p) => faNum(p.page)).join('، ');
      if (src.kind === 'pdf') {
        if (state.settings && state.settings.has_gemini_key) {
          geminiBox = `<div class="ocr-suggest" id="ocr-suggest">
            <div class="ocr-suggest-text"><strong>پیشنهاد Gemini:</strong> متن ${faNum(suspectPages.length)} صفحه (${nums}) ناخوانا یا مشکوک است. اگر کیفیت متن را مناسب نمی‌بینی، می‌توانی همان صفحه‌ها را با Gemini دوباره OCR کنی.</div>
            <div class="ocr-suggest-actions">
              <button class="btn btn-primary btn-sm" type="button" data-gemini-ocr="suspect" data-source-id="${src.id}">OCR صفحه‌های مشکوک با Gemini</button>
              <button class="btn btn-ghost btn-sm" type="button" data-gemini-ocr="all" data-source-id="${src.id}">OCR همه صفحه‌ها با Gemini</button>
            </div>
          </div>`;
        } else {
          geminiBox = `<div class="ocr-suggest" id="ocr-suggest">
            <div class="ocr-suggest-text"><strong>متن مشکوک است:</strong> متن ${faNum(suspectPages.length)} صفحه (${nums}) نامعلوم یا ناخوانا به نظر می‌رسد. OCR محلی انجام شده؛ اگر کیفیت کافی نبود، می‌توانی کلید Gemini را در تنظیمات اضافه کنی تا OCR دقیق‌تر Gemini به‌عنوان پیشنهاد در همین بخش در دسترس باشد.</div>
          </div>`;
        }
      } else {
        geminiBox = `<div class="ocr-suggest"><div class="ocr-suggest-text"><strong>متن مشکوک است:</strong> متن ${faNum(suspectPages.length)} بخش نامعلوم یا ناخوانا به نظر می‌رسد؛ ممکن است استخراج درست نباشد.</div></div>`;
      }
    }
    const fullText = (src.pages || []).map((p) => p.text).filter(Boolean).join('\n\n');
    $('#modal-title').textContent = src.title;
    $('#modal-body').innerHTML = `${warn}${geminiBox}<div id="source-preview-speak" class="modal-speak-slot"></div><div class="page-preview">${pages}</div>`;
    if (fullText) {
      $('#source-preview-speak').appendChild(createSpeakButton(() => fullText, '🔊 خواندن متن منبع'));
    }
  } catch (err) {
    $('#modal-title').textContent = 'خطا';
    $('#modal-body').innerHTML = `<p>${escapeHtml(err.message)}</p>`;
  }
}

function openGenerateModal(action, src) {
  const titles = {
    summary: 'ساخت خلاصه',
    flashcards: 'ساخت فلش‌کارت',
    quiz: 'ساخت آزمون',
    plan: 'ساخت برنامه مطالعه',
  };
  let extra = '';
  if (action === 'flashcards') {
    extra = `<div class="field">
      <label for="gen-count">تعداد کارت (خالی = خودکار؛ بین ۳ تا ۵۰)</label>
      <input id="gen-count" class="input" type="number" min="3" max="50" step="1" placeholder="خودکار بر اساس حجم منبع" inputmode="numeric">
    </div>`;
  } else if (action === 'quiz') {
    extra = `<div class="field">
      <label for="gen-count">تعداد سوال (خالی = خودکار؛ بین ۳ تا ۴۰)</label>
      <input id="gen-count" class="input" type="number" min="3" max="40" step="1" placeholder="خودکار بر اساس حجم منبع" inputmode="numeric">
    </div>`;
  }
  const defaultInstruction = {
    summary: 'یک خلاصه کامل، ساخت‌یافته و قابل مرور بنویس.',
    flashcards: 'مفاهیم کلیدی، تعریف‌ها و نکات مهم منبع را پوشش بده.',
    quiz: 'مفاهیم اصلی و نکات مهم منبع را بسنج.',
    plan: 'یک برنامه مطالعه واقع‌بینانه و مرحله‌به‌مرحله بنویس.',
  }[action] || '';

  const body = `
    <p style="margin:0 0 12px;color:var(--muted);font-size: 0.78125rem">منبع: <strong style="color:var(--ink)">${escapeHtml(src.title)}</strong></p>
    ${extra}
    <div class="field" style="margin-bottom:0">
      <label for="gen-instruction">توضیح یا تمرکز خاص (اختیاری)</label>
      <textarea id="gen-instruction" class="input" rows="3" placeholder="${escapeHtml(defaultInstruction)}"></textarea>
    </div>
    <div class="test-result err" id="gen-error" hidden style="margin-top:12px"></div>
  `;
  const btnLabel = { summary: 'تولید خلاصه', flashcards: 'تولید فلش‌کارت', quiz: 'تولید آزمون', plan: 'تولید برنامه' }[action];
  openModal(titles[action] || 'تولید محتوا', body, [
    {
      label: btnLabel,
      cls: 'btn-primary',
      id: 'gen-submit-btn',
      onClick: async (ev, btn) => {
        const instruction = $('#gen-instruction').value.trim();
        const countEl = $('#gen-count');
        const rawCount = countEl ? countEl.value.trim() : '';
        const count = rawCount === '' ? null : Number(rawCount);
        const errBox = $('#gen-error');
        errBox.hidden = true;
        btn.disabled = true;
        const original = btn.textContent;
        btn.innerHTML = '<span class="spinner"></span> در حال ساخت…';
        try {
          const data = await api('/api/generate', {
            method: 'POST',
            body: { action, source_ids: [src.id], instruction, count },
          });
          closeModal();
          handleGenerateResult(data);
        } catch (err) {
          errBox.textContent = err.message;
          errBox.hidden = false;
          btn.disabled = false;
          btn.textContent = original;
        }
      },
    },
    { label: 'انصراف', cls: 'btn-ghost', onClick: closeModal },
  ]);
}

function handleGenerateResult(data) {
  if (data.type === 'markdown') {
    showResultModal(data.title, data.content, data.category || 'summary', data.source_title || '');
  } else if (data.type === 'flashcards') {
    toast(`${faNum(data.count || 0)} فلش‌کارت ساخته و ذخیره شد.`, 'ok');
    loadCards();
    switchView('cards');
  } else if (data.type === 'quiz') {
    state.quiz = data.quiz;
    if (data.source_title && !state.quiz.source_title) state.quiz.source_title = data.source_title;
    resetQuizState();
    switchView('quiz');
    startQuizUI();
  }
}

function showResultModal(title, markdown, category = 'summary', sourceTitle = '') {
  openModal(title, `
    <div id="summary-speak-slot" class="modal-speak-slot"></div>
    <div class="md">${renderMarkdown(markdown)}</div>`, [
    {
      label: 'ذخیره PDF',
      cls: 'btn-soft',
      onClick: () => exportMarkdown(title, markdown, 'pdf', category, sourceTitle),
    },
    {
      label: 'ذخیره HTML',
      cls: 'btn-soft',
      onClick: () => exportMarkdown(title, markdown, 'html', category, sourceTitle),
    },
    {
      label: 'ذخیره Word',
      cls: 'btn-soft',
      onClick: () => exportMarkdown(title, markdown, 'docx', category, sourceTitle),
    },
    {
      label: 'کپی متن',
      cls: 'btn-ghost',
      onClick: async () => {
        try {
          await navigator.clipboard.writeText(markdown);
          toast('متن کپی شد.', 'ok');
        } catch (e) {
          toast('کپی ناموفق بود.', 'err');
        }
      },
    },
    { label: 'بستن', cls: 'btn-primary', onClick: closeModal },
  ], { wide: true });
  const slot = $('#summary-speak-slot');
  if (slot) slot.appendChild(createSpeakButton(() => markdown, '🔊 خواندن متن'));
  if (autoReadEnabled()) autoSpeakText(markdown, { requireAutoRead: true });
}

async function openOutputFolder(payload) {
  try {
    await api('/api/open-folder', { method: 'POST', body: payload });
  } catch (err) {
    toast(err.message, 'err');
  }
}

function showExportDone(data, title = 'ذخیره خروجی') {
  loadOutputFiles();
  const path = data.path || '';
  const folder = data.folder || (path ? path.replace(/[\\/][^\\/]+$/, '') : '');
  const payload = path ? { file: path } : { folder };
  openModal(title, `
    <p style="margin:0 0 10px;line-height:1.9">فایل با موفقیت ذخیره شد:</p>
    <div class="export-path">${escapeHtml(path)}</div>`, [
    {
      label: '📂 نمایش پوشه فایل',
      cls: 'btn-primary',
      onClick: () => openOutputFolder(payload),
    },
    { label: 'بستن', cls: 'btn-ghost', onClick: closeModal },
  ]);
}

async function exportMarkdown(title, markdown, format, category = 'summary', sourceTitle = '') {
  try {
    const data = await api('/api/export', {
      method: 'POST',
      body: { title, markdown, format, category, source_title: sourceTitle },
    });
    showExportDone(data);
  } catch (err) {
    toast(err.message, 'err');
  }
}

function openExportFormatModal(title, getMarkdown, category, sourceTitle) {
  const formats = [
    ['pdf', 'PDF', 'مناسب چاپ و اشتراک‌گذاری'],
    ['docx', 'Word', 'قابل ویرایش در Microsoft Word'],
    ['html', 'HTML', 'قابل مشاهده در مرورگر'],
    ['pptx', 'PowerPoint', 'قابل ویرایش در Microsoft PowerPoint'],
  ];
  const body = `
    <p style="margin:0 0 12px;color:var(--muted);font-size:0.78rem">فرمت فایل خروجی را انتخاب کن:</p>
    <div class="format-grid">
      ${formats.map(([fmt, label, desc]) => `<button type="button" class="format-card" data-export-format="${fmt}">
        <strong>${label}</strong>
        <span>${desc}</span>
      </button>`).join('')}
    </div>`;
  openModal('ذخیره خروجی', body, [
    { label: 'انصراف', cls: 'btn-ghost', onClick: closeModal },
  ], {
    onOpen: (modalBody) => {
      modalBody.querySelectorAll('[data-export-format]').forEach((btn) => {
        btn.addEventListener('click', async () => {
          const fmt = btn.dataset.exportFormat;
          const markdown = getMarkdown();
          closeModal();
          await exportMarkdown(title, markdown, fmt, category, sourceTitle);
        });
      });
    },
  });
}

function quizToMarkdown(title, questions, sourceTitle = '') {
  const lines = [`# ${title}`, ''];
  if (sourceTitle) lines.push(`**منبع:** ${sourceTitle}`, '');
  (questions || []).forEach((q, qi) => {
    const qtype = String(q.type || 'mcq').toLowerCase();
    const typeLabel = QUIZ_TYPE_META[qtype] || 'سوال';
    lines.push(`## سوال ${qi + 1}${qtype !== 'mcq' ? ` (${typeLabel})` : ''}`, '');
    lines.push(String(q.question || ''), '');
    const options = Array.isArray(q.options) ? q.options : [];
    if (isOpenQuizType(qtype)) {
      const refAns = q.answer_text || (typeof q.answer === 'string' ? q.answer : '') || '';
      lines.push(`**پاسخ نمونه:** ${refAns}`);
      if (q.selected !== undefined && q.selected !== null && String(q.selected).trim()) {
        lines.push('', `**پاسخ تو:** ${String(q.selected)}`);
      }
      if (q.feedback) lines.push('', `**بازخورد:** ${q.feedback}`);
    } else {
      options.forEach((opt, oi) => {
        lines.push(`- ${faNum(oi + 1)}) ${opt}`);
      });
      const ansIdx = q.answer_index !== undefined && q.answer_index !== null
        ? Number(q.answer_index) : Number(q.answer);
      if (Number.isFinite(ansIdx) && options[ansIdx] !== undefined) {
        lines.push('');
        lines.push(`**پاسخ درست:** ${faNum(ansIdx + 1)}) ${options[ansIdx]}`);
      } else if (q.answer_text) {
        lines.push('', `**پاسخ درست:** ${q.answer_text}`);
      }
      if (q.selected !== undefined && q.selected !== null && Number.isFinite(Number(q.selected))) {
        const sel = Number(q.selected);
        if (sel >= 0 && options[sel] !== undefined) {
          lines.push('');
          lines.push(`**پاسخ انتخاب‌شده:** ${faNum(sel + 1)}) ${options[sel]}`);
        }
      }
    }
    if (q.explanation) {
      lines.push('');
      lines.push(`**توضیح:** ${q.explanation}`);
    }
    lines.push('');
  });
  return lines.join('\n');
}

function exportCurrentQuiz() {
  if (!state.quiz) {
    toast('آزمونی برای ذخیره وجود ندارد.', 'err');
    return;
  }
  const title = state.quiz.title || 'آزمون LeCat';
  const sourceTitle = state.quiz.source_title || title;
  const questions = (state.quizAnswers && state.quizAnswers.length)
    ? state.quizAnswers.map((a) => ({
      type: a.type || 'mcq',
      question: a.question,
      options: a.options || [],
      selected: a.selected,
      answer: a.answer,
      answer_index: a.answer_index !== undefined ? a.answer_index : a.answer,
      answer_text: a.answer_text || '',
      explanation: a.explanation || '',
      feedback: a.feedback || '',
    }))
    : (state.quiz.questions || []);
  openExportFormatModal(title, () => quizToMarkdown(title, questions, sourceTitle), 'quiz', sourceTitle);
}

/* ===================== Summary / Translation / Study guide ===================== */
function fillSourceSelect(select, placeholder = 'انتخاب منبع…') {
  if (!select) return;
  const prev = select.value;
  if (!state.sources.length) {
    select.innerHTML = '<option value="">هنوز منبعی نداری؛ از کتابخانه اضافه کن</option>';
    return;
  }
  select.innerHTML = `<option value="">${escapeHtml(placeholder)}</option>` + state.sources
    .map((s) => `<option value="${s.id}">${escapeHtml(s.title)}</option>`)
    .join('');
  if (prev && state.sources.some((s) => String(s.id) === prev)) select.value = prev;
}

function refreshContentStudioSources() {
  fillSourceSelect($('#st-summary-source'));
  fillSourceSelect($('#st-translate-source'));
}

function syncGammaTopicFieldVisibility() {
  const field = $('#gamma-topic-field');
  if (!field) return;
  const src = $('#pres-source');
  const noSource = !src || !src.value;
  field.hidden = state.presMode !== 'gamma' || !noSource;
}

function syncPresentationSourcePlaceholder() {
  const sel = $('#pres-source');
  if (!sel || !sel.options.length) return;
  const first = sel.options[0];
  if (first.value !== '') return;
  if (!state.sources.length) {
    first.textContent = state.presMode === 'gamma' ? 'بدون منبع (موضوع آزاد)' : 'هنوز منبعی نداری؛ از کتابخانه اضافه کن';
  } else {
    first.textContent = state.presMode === 'gamma' ? 'بدون منبع (موضوع آزاد)' : 'انتخاب منبع…';
  }
}

function refreshStudyGuideSources() {
  fillSourceSelect($('#sg-source'));
  fillSourceSelect($('#pres-source'));
  syncPresentationSourcePlaceholder();
  fillSourceSelect($('#exam-source'));
  refreshPodcastSources();
}

function refreshPodcastSources() {
  const sel = $('#podcast-source');
  if (!sel) return;
  fillSourceSelect(sel);
  if (sel.value) loadPodcastForSource();
}

function setPresentationMode(mode) {
  state.presMode = mode === 'gamma' ? 'gamma' : 'local';
  $$('#presentation-mode-tabs .view-tab').forEach((btn) => btn.classList.toggle('active', btn.dataset.presMode === state.presMode));
  const localTools = $('#pres-local-tools');
  const gammaTools = $('#pres-gamma-tools');
  if (localTools) localTools.hidden = state.presMode !== 'local';
  if (gammaTools) gammaTools.hidden = state.presMode !== 'gamma';
  const gammaHelpBtn = $('#gamma-help-btn');
  if (gammaHelpBtn) gammaHelpBtn.hidden = state.presMode !== 'gamma';
  const presHist = $('#pres-history-section');
  if (presHist) presHist.hidden = !!state.presentation;
  updateStudioHistoryCollapse('presentation');
  syncPresentationSourcePlaceholder();
  syncGammaTopicFieldVisibility();
  const countLabel = $('#pres-count-label');
  const countInput = $('#pres-count');
  if (countInput) {
    if (state.presMode === 'gamma') {
      if (countLabel) countLabel.textContent = 'تعداد اسلاید (حداکثر ۱۰)';
      countInput.min = '1';
      countInput.max = '10';
      if (Number(countInput.value) > 10 || Number(countInput.value) < 1) countInput.value = '8';
      loadGammaStatus(true);
      loadStudioHistory('presentation');
    } else {
      if (countLabel) countLabel.textContent = 'تعداد اسلاید';
      countInput.min = '3';
      countInput.max = '15';
      if (Number(countInput.value) < 3) countInput.value = '8';
    }
  }
}

function setSummaryTranslateTab(tab) {
  const next = tab === 'translate' ? 'translate' : 'summary';
  const changed = state.stTab !== next;
  state.stTab = next;
  $$('#summary-translate-tabs .subtab').forEach((btn) => {
    btn.classList.toggle('active', btn.dataset.stTab === state.stTab);
  });
  const summaryPane = $('#st-pane-summary');
  const translatePane = $('#st-pane-translate');
  if (summaryPane) summaryPane.hidden = state.stTab !== 'summary';
  if (translatePane) translatePane.hidden = state.stTab !== 'translate';
  if (changed) {
    resetSpeakButtons();
    state.stResult = null;
    renderStudioResult('st', null);
    state.studioHistoryCollapsed.summary = true;
    state.studioHistoryCollapsed.translation = true;
    updateStudioHistoryCollapse('summary');
    updateStudioHistoryCollapse('translation');
  }
  loadStudioHistory(next === 'translate' ? 'translation' : 'summary');
}

function studioHistoryKindForPrefix(prefix) {
  if (prefix === 'st') return state.stTab === 'translate' ? 'translation' : 'summary';
  if (prefix === 'sg') return 'study_guide';
  return 'presentation';
}

function renderStudioResult(prefix, result) {
  const box = $(`#${prefix}-result`);
  const titleEl = $(`#${prefix}-result-title`);
  const bodyEl = $(`#${prefix}-result-body`);
  const speakSlot = $(`#${prefix}-result-speak`);
  const saveBtn = $(`#${prefix}-save-btn`);
  const histKind = studioHistoryKindForPrefix(prefix);
  const histSection = prefix === 'st' ? $('#st-history-section') : (prefix === 'sg' ? $('#sg-history-section') : null);
  if (histSection) histSection.hidden = !!result;
  if (!box) return;
  if (!result) {
    resetSpeakButtons();
    state.studioHistoryCollapsed[histKind] = false;
    updateStudioHistoryCollapse(histKind);
    box.hidden = true;
    if (titleEl) titleEl.textContent = '';
    if (bodyEl) bodyEl.innerHTML = '';
    if (speakSlot) speakSlot.innerHTML = '';
    return;
  }
  box.hidden = false;
  if (titleEl) titleEl.textContent = result.title || '';
  if (bodyEl) bodyEl.innerHTML = renderMarkdown(result.markdown || '');
  if (speakSlot) {
    speakSlot.innerHTML = '';
    speakSlot.appendChild(createSpeakButton(() => result.markdown || '', '🔊 خواندن متن'));
    if (autoReadEnabled()) autoSpeakText(result.markdown || '', { requireAutoRead: true });
  }
  if (saveBtn) {
    saveBtn.onclick = () => openExportFormatModal(
      result.title || 'خروجی',
      () => result.markdown || '',
      result.category || 'other',
      result.sourceTitle || ''
    );
  }
  const noteBtn = $(`#${prefix}-note-btn`);
  if (noteBtn) {
    noteBtn.onclick = () => saveResultAsNote(prefix);
  }
}

/* ---------- Studio history (summary / translation / study guide / presentation) ---------- */
const STUDIO_HISTORY_UI = {
  summary: {
    list: '#st-history-list', count: '#st-history-count', title: '#st-history-title',
    toggle: '#st-history-toggle', section: '#st-history-section',
    heading: 'تاریخچه خلاصه‌ها', empty: 'هنوز خلاصه‌ای نساخته‌ای. با انتخاب منبع و زدن «تولید خلاصه» اولین خلاصه ساخته می‌شود.',
  },
  translation: {
    list: '#st-history-list', count: '#st-history-count', title: '#st-history-title',
    toggle: '#st-history-toggle', section: '#st-history-section',
    heading: 'تاریخچه ترجمه‌ها', empty: 'هنوز ترجمه‌ای نساخته‌ای. با انتخاب منبع و زبان و زدن «تولید ترجمه» اولین ترجمه ساخته می‌شود.',
  },
  study_guide: {
    list: '#sg-history-list', count: '#sg-history-count',
    toggle: '#sg-history-toggle', section: '#sg-history-section',
    heading: 'تاریخچه کمک‌آموزشی', empty: 'هنوز کمک‌آموزشی نساخته‌ای. با انتخاب منبع و زدن «تولید کمک آموزشی» اولین مورد ساخته می‌شود.',
  },
  presentation: {
    list: '#pres-history-list', count: '#pres-history-count',
    toggle: '#pres-history-toggle', section: '#pres-history-section',
    heading: 'تاریخچه پاورپوینت‌ها', empty: 'هنوز پاورپوینتی نساخته‌ای. با انتخاب منبع و زدن «ساخت پاورپوینت در LeCat» اولین پاورپوینت ساخته می‌شود.',
  },
  podcast: {
    list: '#podcast-history-list', count: '#podcast-history-count',
    toggle: '#podcast-history-toggle', section: '#podcast-history-section',
    heading: 'تاریخچه پادکست‌ها', empty: 'هنوز پادکستی نساخته‌ای. با انتخاب منبع و زدن «ساخت پادکست» اولین پادکست ساخته می‌شود.',
  },
};

function updateStudioHistoryCollapse(kind) {
  const cfg = STUDIO_HISTORY_UI[kind];
  if (!cfg) return;
  const collapsed = !!state.studioHistoryCollapsed[kind];
  const listEl = $(cfg.list);
  if (listEl) listEl.hidden = collapsed;
  const toggleEl = cfg.toggle ? $(cfg.toggle) : null;
  if (toggleEl) toggleEl.textContent = collapsed ? 'نمایش لیست' : 'بستن لیست';
}

function renderStudioHistory(kind) {
  const cfg = STUDIO_HISTORY_UI[kind];
  if (!cfg) return;
  const listEl = $(cfg.list);
  if (!listEl) return;
  if (cfg.title) {
    const titleEl = $(cfg.title);
    if (titleEl) titleEl.textContent = cfg.heading;
  }
  const items = (state.studioHistory && state.studioHistory[kind]) || [];
  const countEl = cfg.count ? $(cfg.count) : null;
  if (countEl) countEl.textContent = items.length ? `${faNum(items.length)} مورد` : '';
  updateStudioHistoryCollapse(kind);
  if (!items.length) {
    listEl.innerHTML = `<p class="muted" style="margin:0;line-height:1.9">${escapeHtml(cfg.empty)}</p>`;
    return;
  }
  listEl.innerHTML = items.map((item) => {
    const dateTxt = formatJalaliDate(new Date(item.created_at));
    const meta = [];
    if (item.language) meta.push(`زبان: ${item.language}`);
    if (item.slide_count) meta.push(`${faNum(item.slide_count)} اسلاید`);
    if (item.line_count) meta.push(`${faNum(item.line_count)} خط`);
    if (Array.isArray(item.speaker_names) && item.speaker_names.length) {
      meta.push(`گوینده‌ها: ${item.speaker_names.join(' و ')}`);
    }
    const isGammaItem = !!(item.gamma || item.engine === 'gamma');
    const gammaTag = isGammaItem ? ' <span class="gamma-history-tag">ساخته شده با گاما</span>' : '';
    return `<div class="history-row clickable" data-studio-open="${item.id}" data-studio-kind="${kind}">
      <span class="title">${escapeHtml(item.title || '')}${gammaTag}</span>
      ${item.source_title ? `<span class="muted">${escapeHtml(item.source_title)}</span>` : ''}
      ${meta.length ? `<span class="muted">${escapeHtml(meta.join(' • '))}</span>` : ''}
      <span class="muted">${escapeHtml(dateTxt)}</span>
      <button type="button" class="btn btn-primary btn-sm" data-studio-open="${item.id}" data-studio-kind="${kind}">مشاهده</button>
      <button type="button" class="btn btn-danger-soft btn-sm" data-studio-delete="${item.id}" data-studio-kind="${kind}">حذف</button>
    </div>`;
  }).join('');
}

async function loadStudioHistory(kind) {
  if (!STUDIO_HISTORY_UI[kind]) return;
  try {
    const data = await api(`/api/studio-results?kind=${encodeURIComponent(kind)}&limit=50`);
    if (!state.studioHistory) state.studioHistory = {};
    state.studioHistory[kind] = data.results || [];
  } catch (err) {
    if (!state.studioHistory) state.studioHistory = {};
    state.studioHistory[kind] = [];
  }
  renderStudioHistory(kind);
}

function studioHistoryDetailToResult(detail) {
  return {
    title: detail.title || '',
    markdown: detail.markdown || detail.content || '',
    category: detail.category || (detail.kind === 'translation' ? 'translation' : detail.kind),
    sourceTitle: detail.source_title || '',
    historyId: detail.id || null,
  };
}

async function openStudioHistoryItem(kind, id) {
  try {
    resetSpeakButtons();
    const data = await api(`/api/studio-results/${id}`);
    const detail = data.result || {};
    if (kind === 'presentation') {
      const deck = detail.presentation || {};
      setPresentationMode((deck.gamma || deck.engine === 'gamma') ? 'gamma' : 'local');
      state.presentation = deck;
      state.presentationSourceTitle = detail.source_title || '';
      state.presentationSavedPath = '';
      state.gammaSavedPath = '';
      state.presentationAutoRead = true;
      renderPresentation();
      const box = $('#pres-result');
      if (box) box.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
      return;
    }
    if (kind === 'podcast') {
      stopPodcast(false);
      const pod = detail.podcast || {};
      const podSourceId = pod.source_id ? Number(pod.source_id) : null;
      const sel = $('#podcast-source');
      if (sel && podSourceId && Array.from(sel.options).some((o) => Number(o.value) === podSourceId)) {
        sel.value = String(podSourceId);
      }
      state.podcast = {
        title: pod.title || detail.title || 'پادکست درسی',
        source_title: pod.source_title || detail.source_title || '',
        source_id: podSourceId,
        lines: Array.isArray(pod.lines) ? pod.lines : [],
        speakers: pod.speakers && typeof pod.speakers === 'object' ? pod.speakers : null,
        history_id: detail.id || null,
      };
      state.podcastIndex = 0;
      state.podcastPlaying = false;
      state.podcastSavedPath = '';
      savePodcastState();
      openPodcastStage();
      return;
    }
    const result = studioHistoryDetailToResult(detail);
    if (kind === 'study_guide') {
      state.sgResult = result;
      renderStudioResult('sg', result);
      const box = $('#sg-result');
      if (box) box.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    } else {
      state.stResult = result;
      renderStudioResult('st', result);
      const box = $('#st-result');
      if (box) box.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }
  } catch (err) {
    toast(err.message, 'err');
  }
}

async function deleteStudioHistoryItem(kind, id) {
  const ok = await confirmDialog('حذف مورد از تاریخچه', 'این مورد از تاریخچه حذف شود؟', 'حذف کن');
  if (!ok) return;
  try {
    await api(`/api/studio-results/${id}`, { method: 'DELETE' });
    toast('مورد از تاریخچه حذف شد.', 'ok');
    await loadStudioHistory(kind);
  } catch (err) {
    toast(err.message, 'err');
  }
}

async function generateContentStudio(kind) {
  const config = {
    summary: {
      select: '#st-summary-source', instruction: '#st-summary-instruction',
      button: '#st-summary-generate-btn', action: 'summary', prefix: 'st',
      loading: 'در حال تولید خلاصه…',
    },
    translate: {
      select: '#st-translate-source', instruction: '#st-translate-instruction',
      button: '#st-translate-generate-btn', action: 'translate', prefix: 'st',
      loading: 'در حال ترجمه…',
    },
    study_guide: {
      select: '#sg-source', instruction: '#sg-instruction',
      button: '#sg-generate-btn', action: 'study_guide', prefix: 'sg',
      loading: 'در حال ساخت کمک آموزشی…',
    },
  }[kind];
  if (!config) return;
  const selectEl = $(config.select);
  const sourceId = selectEl ? Number(selectEl.value) : 0;
  if (!sourceId) {
    toast('اول یک منبع را انتخاب کن.', 'err');
    return;
  }
  const source = (state.sources || []).find((s) => s.id === sourceId);
  const btn = $(config.button);
  const original = btn ? btn.textContent : '';
  if (btn) {
    btn.disabled = true;
    btn.innerHTML = `<span class="spinner"></span> ${config.loading}`;
  }
  try {
    const payload = {
      action: config.action,
      source_ids: [sourceId],
      instruction: ($(config.instruction) && $(config.instruction).value.trim()) || '',
    };
    if (kind === 'translate') {
      payload.target_language = ($('#st-translate-language') && $('#st-translate-language').value) || 'fa';
    }
    const data = await api('/api/generate', { method: 'POST', body: payload });
    const result = {
      title: data.title || '',
      markdown: data.content || '',
      category: data.category || (kind === 'translate' ? 'translation' : kind),
      sourceTitle: data.source_title || (source ? source.title : ''),
      historyId: data.history_id || null,
    };
    if (kind === 'study_guide') {
      state.sgResult = result;
      renderStudioResult('sg', result);
    } else {
      state.stResult = result;
      renderStudioResult('st', result);
    }
    const histKind = kind === 'study_guide' ? 'study_guide' : (kind === 'translate' ? 'translation' : 'summary');
    loadStudioHistory(histKind);
    const resultBox = kind === 'study_guide' ? $('#sg-result') : $('#st-result');
    if (resultBox) resultBox.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  } catch (err) {
    toast(err.message, 'err');
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = original;
    }
  }
}

async function uploadFiles(fileList) {
  const files = Array.from(fileList || []);
  if (!files.length) return;
  const btn = $('#pick-file-btn');
  const original = btn.textContent;
  btn.disabled = true;
  for (let index = 0; index < files.length; index += 1) {
    const file = files[index];
    btn.innerHTML = `<span class="spinner"></span> در حال پردازش ${faNum(index + 1)} از ${faNum(files.length)}…`;
    try {
      if (file.size > 200 * 1024 * 1024) {
        throw new Error('حجم فایل بیشتر از ۲۰۰ مگابایت است.');
      }
      const base64 = await fileToBase64(file);
      const data = await api('/api/sources/upload', {
        method: 'POST',
        body: { filename: file.name, content_base64: base64 },
      });
      const pendingOcr = (data.source.unreadable_pages || []).filter((p) => p.status === 'needs_ocr').length;
      if (pendingOcr) {
        toast(`«${data.source.title}» اضافه شد؛ OCR خودکار ${faNum(pendingOcr)} صفحه اسکن‌شده آغاز شد.`, 'ok');
      } else {
        toast(`«${data.source.title}» اضافه شد (${faNum(data.source.ok_pages)} از ${faNum(data.source.pages_count)} بخش قابل خواندن).`, 'ok');
      }
    } catch (err) {
      toast(`خطا در «${file.name}»: ${err.message}`, 'err');
    }
  }
  btn.disabled = false;
  btn.textContent = original;
  await loadSources();
}

function fileToBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const result = String(reader.result || '');
      const idx = result.indexOf(',');
      resolve(idx >= 0 ? result.slice(idx + 1) : result);
    };
    reader.onerror = () => reject(new Error('خواندن فایل ناموفق بود.'));
    reader.readAsDataURL(file);
  });
}

/* ===================== Flashcards ===================== */
async function loadCards() {
  try {
    const data = await api('/api/cards');
    state.cards = data.cards || [];
    state.cardStats = data.stats || { total: 0, due: 0, learned: 0 };
  } catch (err) {
    toast(err.message, 'err');
  }
  renderCardStats();
  renderCardsList();
  loadPlan();
}

function renderCardStats() {
  const { total, due, learned } = state.cardStats;
  $('#stat-total').textContent = faNum(total || 0);
  $('#stat-due').textContent = faNum(due || 0);
  $('#stat-learned').textContent = faNum(learned || 0);
  const badge = $('#due-badge');
  if (due > 0) {
    badge.hidden = false;
    badge.textContent = faNum(due);
  } else {
    badge.hidden = true;
  }
}

function cardGroupKey(card) {
  return card.source_id ? `source:${card.source_id}` : 'manual';
}

function cardGroupTitle(group) {
  if (!group.sourceId) return 'کارت‌های دستی';
  const src = (state.sources || []).find((s) => s.id === group.sourceId);
  return src ? src.title : `منبع ${faNum(group.sourceId)}`;
}

function cardRowHtml(card) {
  const tags = String(card.tags || '').split(',').map((t) => t.trim()).filter(Boolean);
  const dueNow = new Date(card.due_at).getTime() <= Date.now();
  return `<div class="card-row" data-id="${card.id}">
      <div class="card-row-main">
        <div class="card-row-front">${escapeHtml(card.front)}</div>
        <div class="card-row-back">${escapeHtml(card.back)}</div>
        <div class="card-row-meta">
          ${tags.map((t) => `<span class="tag-pill">${escapeHtml(t)}</span>`).join('')}
          <span class="due-pill ${dueNow ? 'now' : ''}">مرور: ${dueLabel(card.due_at)}</span>
          <span class="due-pill">${faNum(card.reps || 0)} بار مرورشده</span>
        </div>
      </div>
      <button class="icon-btn" data-card-delete="${card.id}" title="حذف کارت"><svg viewBox="0 0 24 24"><path d="M3 6h18M8 6V4h8v2M19 6l-1 14H6L5 6M10 11v6M14 11v6"/></svg></button>
    </div>`;
}

function updateCardGroupSelection() {
  const info = $('#cards-selected-info');
  const btn = $('#review-selected-btn');
  const allBtn = $('#select-all-groups-btn');
  const groupKeys = Array.from(new Set(state.cards.map(cardGroupKey)));
  const selectedCount = Array.from(state.selectedCardGroups).filter((k) => groupKeys.includes(k)).length;
  if (info) info.textContent = selectedCount
    ? `${faNum(selectedCount)} گروه انتخاب شده`
    : 'برای مرور گروهی، گروه‌ها را تیک بزن';
  if (btn) btn.disabled = selectedCount === 0;
  if (allBtn) allBtn.textContent = (selectedCount > 0 && selectedCount === groupKeys.length) ? 'لغو انتخاب همه' : 'انتخاب همه';
}

function renderCardsList() {
  const list = $('#cards-list');
  const empty = $('#empty-cards');
  if (!list || !empty) return;
  empty.hidden = state.cards.length > 0;
  const map = new Map();
  state.cards.forEach((card) => {
    const key = cardGroupKey(card);
    if (!map.has(key)) {
      map.set(key, { key, sourceId: card.source_id || null, cards: [] });
    }
    map.get(key).cards.push(card);
  });
  const sourceOrder = new Map((state.sources || []).map((s, idx) => [`source:${s.id}`, idx]));
  const groups = Array.from(map.values()).sort((a, b) => {
    if (a.key === 'manual') return 1;
    if (b.key === 'manual') return -1;
    const oa = sourceOrder.has(a.key) ? sourceOrder.get(a.key) : 9999;
    const ob = sourceOrder.has(b.key) ? sourceOrder.get(b.key) : 9999;
    return oa - ob || a.key.localeCompare(b.key);
  });
  const validKeys = new Set(groups.map((g) => g.key));
  state.selectedCardGroups = new Set(Array.from(state.selectedCardGroups).filter((k) => validKeys.has(k)));
  state.expandedCardGroups = new Set(Array.from(state.expandedCardGroups).filter((k) => validKeys.has(k)));
  const now = Date.now();
  list.innerHTML = groups.map((group) => {
    const dueCount = group.cards.filter((c) => new Date(c.due_at).getTime() <= now).length;
    const checked = state.selectedCardGroups.has(group.key) ? 'checked' : '';
    const isOpen = state.expandedCardGroups.has(group.key);
    return `<div class="card-group ${isOpen ? 'open' : ''}" data-group="${escapeHtml(group.key)}">
      <div class="card-group-head">
        <label class="card-group-pick" title="انتخاب این گروه برای مرور">
          <input type="checkbox" data-group-select="${escapeHtml(group.key)}" ${checked}>
          <span class="card-group-pick-box"></span>
        </label>
        <button type="button" class="card-group-toggle ${isOpen ? 'open' : ''}" data-group-toggle="${escapeHtml(group.key)}" aria-expanded="${isOpen}" title="${isOpen ? 'بستن کارت‌های این گروه' : 'باز کردن کارت‌های این گروه'}">
          <span class="card-group-chevron"><svg viewBox="0 0 24 24"><path d="m6 9 6 6 6-6"/></svg></span>
          <span class="card-group-title">${escapeHtml(cardGroupTitle(group))}</span>
        </button>
        <span class="card-group-meta">${faNum(group.cards.length)} کارت • ${faNum(dueCount)} سررسید</span>
        <button class="btn btn-soft btn-sm" type="button" data-group-review="${escapeHtml(group.key)}">مرور این گروه</button>
      </div>
      <div class="card-list" ${isOpen ? '' : 'hidden'}>${group.cards.map(cardRowHtml).join('')}</div>
    </div>`;
  }).join('');
  updateCardGroupSelection();
}

function toggleCardGroup(key) {
  if (!key) return;
  if (state.expandedCardGroups.has(key)) state.expandedCardGroups.delete(key);
  else state.expandedCardGroups.add(key);
  renderCardsList();
}

function startReview(filterKeys) {
  let keys = null;
  if (typeof filterKeys === 'string') keys = [filterKeys];
  else if (Array.isArray(filterKeys) && filterKeys.length) keys = filterKeys;
  let pool = state.cards;
  if (keys) pool = state.cards.filter((c) => keys.includes(cardGroupKey(c)));
  const now = Date.now();
  const due = pool.filter((c) => new Date(c.due_at).getTime() <= now);
  let queue;
  if (due.length) {
    queue = due.slice();
  } else if (pool.length) {
    queue = pool.slice().sort(() => Math.random() - 0.5);
    toast(keys
      ? 'کارت سررسیدی در گروه انتخاب‌شده نداری؛ حالت تمرین روی همه کارت‌های این گروه شروع شد.'
      : 'کارت سررسیدی نداری؛ حالت تمرین روی همه کارت‌ها شروع شد.');
  } else {
    toast(keys
      ? 'در گروه انتخاب‌شده کارتی وجود ندارد.'
      : 'هنوز کارتی نداری. اول از کتابخانه فلش‌کارت بساز یا کارت دستی اضافه کن.', 'err');
    return;
  }
  state.reviewQueue = queue;
  state.reviewIndex = 0;
  state.reviewActive = true;
  $('#review-panel').hidden = false;
  renderReviewCard();
  $('#review-panel').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
}

function renderReviewCard() {
  if (!state.reviewActive) return;
  if (state.reviewIndex >= state.reviewQueue.length) {
    endReview();
    return;
  }
  const card = state.reviewQueue[state.reviewIndex];
  resetSpeakButtons();
  $('#review-progress').textContent = `کارت ${faNum(state.reviewIndex + 1)} از ${faNum(state.reviewQueue.length)}`;
  $('#card-front').textContent = card.front;
  $('#card-back').textContent = card.back;
  const frontSpeak = $('#card-front-speak');
  if (frontSpeak) {
    frontSpeak.innerHTML = '';
    frontSpeak.appendChild(createSpeakButton(() => card.front, '🔊 خواندن پرسش'));
  }
  const backSpeak = $('#card-back-speak');
  if (backSpeak) {
    backSpeak.innerHTML = '';
    backSpeak.appendChild(createSpeakButton(() => card.back, '🔊 خواندن پاسخ'));
  }
  const fc = $('#flashcard');
  fc.classList.remove('flipped');
  $('#rating-row').hidden = true;
  if (autoReadEnabled()) autoSpeakText(card.front, { requireAutoRead: true });
}

function flipReviewCard() {
  const fc = $('#flashcard');
  fc.classList.toggle('flipped');
  const flipped = fc.classList.contains('flipped');
  $('#rating-row').hidden = !flipped;
  playSound('click');
  const card = state.reviewQueue[state.reviewIndex];
  if (flipped && card && autoReadEnabled()) {
    autoSpeakText(card.back, { requireAutoRead: true });
  }
}

async function rateCard(rating) {
  if (!state.reviewActive) return;
  const card = state.reviewQueue[state.reviewIndex];
  if (!card) return;
  playSound(rating === 'good' || rating === 'easy' ? 'correct' : 'wrong');
  $('#rating-row').hidden = true;
  try {
    const data = await api(`/api/cards/${card.id}/review`, { method: 'POST', body: { rating } });
    const idx = state.cards.findIndex((c) => c.id === card.id);
    if (idx >= 0 && data.card) state.cards[idx] = data.card;
    if (data.stats) state.cardStats = data.stats;
    renderCardStats();
  } catch (err) {
    toast(err.message, 'err');
  }
  state.reviewIndex += 1;
  renderReviewCard();
}

async function endReview() {
  const count = state.reviewQueue.length;
  const hadCards = count > 0;
  state.reviewActive = false;
  resetSpeakButtons();
  $('#review-panel').hidden = true;
  if (hadCards) {
    const summaryText = `مرور تمام شد! ${faNum(count)} کارت را مرور کردی. آفرین!`;
    toast(summaryText, 'ok');
    if (autoReadResultsEnabled()) autoSpeakText(summaryText, { silent: true });
  }
  await loadCards();
}

function openAddCardModal() {
  const body = `
    <div class="field">
      <label for="new-card-front">روی کارت (پرسش یا اصطلاح)</label>
      <textarea id="new-card-front" class="input" rows="2" placeholder="مثلاً: قانون اهم چه می‌گوید؟"></textarea>
    </div>
    <div class="field">
      <label for="new-card-back">پشت کارت (پاسخ)</label>
      <textarea id="new-card-back" class="input" rows="3" placeholder="پاسخ کوتاه و دقیق…"></textarea>
    </div>
    <div class="field" style="margin-bottom:0">
      <label for="new-card-tags">برچسب‌ها (با ویرگول جدا کن)</label>
      <input id="new-card-tags" class="input" placeholder="مثلاً: فیزیک، فصل ۳">
    </div>`;
  openModal('کارت دستی جدید', body, [
    {
      label: 'ذخیره کارت',
      cls: 'btn-primary',
      onClick: async (ev, btn) => {
        const front = $('#new-card-front').value.trim();
        const back = $('#new-card-back').value.trim();
        const tags = $('#new-card-tags').value.trim();
        if (!front || !back) {
          toast('روی و پشت کارت را کامل کن.', 'err');
          return;
        }
        btn.disabled = true;
        try {
          await api('/api/cards', { method: 'POST', body: { front, back, tags } });
          closeModal();
          toast('کارت اضافه شد.', 'ok');
          await loadCards();
        } catch (err) {
          toast(err.message, 'err');
          btn.disabled = false;
        }
      },
    },
    { label: 'انصراف', cls: 'btn-ghost', onClick: closeModal },
  ]);
}

async function importCardsFile(file) {
  const btn = $('#import-cards-btn');
  const original = btn.textContent;
  btn.disabled = true;
  btn.innerHTML = '<span class="spinner"></span> در حال ورود…';
  try {
    if (file.size > 200 * 1024 * 1024) throw new Error('حجم فایل بیشتر از ۲۰۰ مگابایت است.');
    const base64 = await fileToBase64(file);
    const data = await api('/api/cards/import', {
      method: 'POST',
      body: { filename: file.name, content_base64: base64 },
    });
    const skipped = data.skipped ? ` • ${faNum(data.skipped)} کارت تکراری رد شد` : '';
    toast(`${faNum(data.imported)} کارت اضافه شد${skipped}`, 'ok');
    await loadCards();
  } catch (err) {
    toast(err.message, 'err');
  } finally {
    btn.disabled = false;
    btn.textContent = original;
  }
}

function groupDisplayTitle(key) {
  if (key === 'manual') return 'کارت‌های دستی';
  const sourceId = Number(String(key).split(':')[1]);
  const src = (state.sources || []).find((s) => s.id === sourceId);
  return src ? src.title : 'منبع';
}

async function exportCards(format, btn) {
  if (!state.cards.length) {
    toast('هیچ کارتی برای خروجی وجود ندارد.', 'err');
    return;
  }
  const selectedKeys = Array.from(state.selectedCardGroups);
  const selectedSet = new Set(selectedKeys);
  let cards = state.cards;
  if (selectedSet.size) cards = state.cards.filter((c) => selectedSet.has(cardGroupKey(c)));
  if (!cards.length) {
    toast('در گروه‌های انتخاب‌شده کارتی وجود ندارد.', 'err');
    return;
  }
  const groupsInExport = Array.from(new Set(cards.map(cardGroupKey)));
  let sourceTitle;
  if (groupsInExport.length === 1) sourceTitle = groupDisplayTitle(groupsInExport[0]);
  else if (selectedSet.size === 1 && selectedKeys.length === 1) sourceTitle = groupDisplayTitle(selectedKeys[0]);
  else sourceTitle = 'چند-منبع';
  const deckName = `فلش‌کارت - ${sourceTitle}`;
  if (btn) btn.disabled = true;
  try {
    const data = await api('/api/cards/export', {
      method: 'POST',
      body: {
        format,
        deck_name: deckName,
        ids: cards.map((c) => c.id),
        category: 'flashcards',
        source_title: sourceTitle,
      },
    });
    showExportDone(data);
  } catch (err) {
    toast(err.message, 'err');
  } finally {
    if (btn) btn.disabled = false;
  }
}

/* ===================== Quiz ===================== */
function refreshQuizSources() {
  const select = $('#quiz-sources');
  if (!select) return;
  const valid = new Set(state.sources.map((s) => s.id));
  state.quizSelectedSources.forEach((id) => { if (!valid.has(id)) state.quizSelectedSources.delete(id); });
  if (!state.sources.length) {
    select.innerHTML = '<option value="">هنوز منبعی نداری؛ از کتابخانه اضافه کن</option>';
    $('#generate-quiz-btn').disabled = true;
    return;
  }
  $('#generate-quiz-btn').disabled = false;
  const prev = select.value;
  select.innerHTML = '<option value="">انتخاب منبع…</option>' + state.sources.map((s) =>
    `<option value="${s.id}">${escapeHtml(s.title)} (${faNum(s.pages_count)} صفحه)</option>`
  ).join('');
  if (prev && state.sources.some((s) => String(s.id) === prev)) {
    select.value = prev;
  } else if (state.quizSelectedSources.size) {
    const first = Array.from(state.quizSelectedSources)[0];
    if (state.sources.some((s) => s.id === first)) select.value = String(first);
  }
}

function stopQuizTimer() {
  if (state.quizTimerId) {
    clearInterval(state.quizTimerId);
    state.quizTimerId = null;
  }
}

function updateQuizTimer() {
  const el = $('#quiz-timer');
  const remaining = Math.max(0, Math.ceil((state.quizDeadline - Date.now()) / 1000));
  const minutes = Math.floor(remaining / 60);
  const seconds = remaining % 60;
  el.textContent = `⏱ ${faNum(String(minutes).padStart(2, '0'))}:${faNum(String(seconds).padStart(2, '0'))}`;
  el.classList.toggle('warning', remaining <= 30);
  if (remaining <= 0) {
    stopQuizTimer();
    handleQuizTimeout();
  }
}

function startQuizTimer() {
  stopQuizTimer();
  const el = $('#quiz-timer');
  if (!state.quizTimed || !state.quizTimeLimit) {
    el.hidden = true;
    el.classList.remove('warning');
    return;
  }
  state.quizDeadline = Date.now() + state.quizTimeLimit * 1000;
  el.hidden = false;
  updateQuizTimer();
  state.quizTimerId = setInterval(updateQuizTimer, 500);
}

function fillUnanswered() {
  if (!state.quiz) return;
  const total = state.quiz.questions.length;
  while (state.quizAnswers.length < total) {
    const q = state.quiz.questions[state.quizAnswers.length];
    const qtype = quizQuestionType(q);
    state.quizAnswers.push({
      type: qtype,
      question: q.question,
      selected: null,
      correct: false,
      answer: isOpenQuizType(qtype) ? -1 : q.answer_index,
      answer_index: isOpenQuizType(qtype) ? -1 : q.answer_index,
      answer_text: q.answer || (Array.isArray(q.options) && q.options[q.answer_index] !== undefined ? q.options[q.answer_index] : ''),
      explanation: q.explanation || '',
      options: q.options || [],
    });
  }
}

function handleQuizTimeout() {
  if (!state.quiz || state.quizTimeUp) return;
  state.quizTimeUp = true;
  fillUnanswered();
  toast('زمان آزمون تمام شد.', 'err');
  showQuizResult();
}

function resetQuizState() {
  stopQuizTimer();
  state.quizIndex = 0;
  state.quizSelected = null;
  state.quizOpenAnswer = '';
  state.quizGrading = false;
  state.quizSubmitted = false;
  state.quizAnswers = [];
  state.quizTimed = false;
  state.quizTimeLimit = 0;
  state.quizDeadline = 0;
  state.quizRecorded = false;
  state.quizTimeUp = false;
  $('#quiz-timer').hidden = true;
  $('#quiz-timer').classList.remove('warning');
}

function updateQuizHistoryCollapse() {
  const list = $('#quiz-history-list');
  const btn = $('#quiz-history-toggle');
  if (list) list.hidden = !!state.quizHistoryCollapsed;
  if (btn) btn.textContent = state.quizHistoryCollapsed ? 'نمایش لیست' : 'بستن لیست';
}

function updateWrongBankCollapse() {
  const body = $('#wrong-bank-body');
  const btn = $('#wrong-bank-toggle');
  if (body) body.hidden = !!state.wrongBankCollapsed;
  if (btn) btn.textContent = state.wrongBankCollapsed ? 'نمایش لیست' : 'بستن لیست';
}

async function loadWrongQuestions() {
  try {
    const data = await api('/api/wrong-questions');
    state.wrongQuestions = data.questions || [];
  } catch (err) {
    state.wrongQuestions = [];
  }
  renderWrongQuestions();
}

async function loadQuizHistory() {
  try {
    const data = await api('/api/quiz/results?limit=50');
    state.quizHistory = data.results || [];
  } catch (err) {
    state.quizHistory = [];
  }
  renderQuizHistory();
}

function renderQuizHistory() {
  const box = $('#quiz-history-list');
  if (!box) return;
  const results = state.quizHistory || [];
  if (!results.length) {
    box.innerHTML = '<p class="muted" style="margin:0">هنوز آزمونی نداده‌ای. بعد از اولین آزمون، نتیجه‌اش اینجا ذخیره می‌شود تا هر وقت خواستی دوباره مرورش کنی.</p>';
    return;
  }
  box.innerHTML = results.map((q) => {
    const cls = q.percent < 50 ? 'low' : (q.percent < 80 ? 'mid' : '');
    const date = new Date(q.created_at);
    const dateTxt = formatJalaliDate(date);
    return `<div class="quiz-history-row clickable" data-quiz-result="${q.id}">
      <span class="title">${escapeHtml(q.title)}</span>
      <span class="muted">${dateTxt || ''}</span>
      <span class="quiz-score-pill ${cls}">${faNum(q.correct)} از ${faNum(q.total)} • ${faNum(q.percent)}٪</span>
      <button type="button" class="btn btn-soft btn-sm" data-quiz-retake="${q.id}">آزمون مجدد</button>
      <button type="button" class="btn btn-primary btn-sm" data-quiz-view="${q.id}">مشاهده</button>
      <button type="button" class="btn btn-danger-soft btn-sm" data-quiz-delete="${q.id}">حذف</button>
    </div>`;
  }).join('');
}

async function deleteQuizHistoryItem(id) {
  const ok = await confirmDialog('حذف نتیجه آزمون', 'این آزمون از تاریخچه حذف شود؟', 'حذف کن');
  if (!ok) return;
  try {
    await api(`/api/quiz/results/${id}`, { method: 'DELETE' });
    toast('آزمون از تاریخچه حذف شد.', 'ok');
    await loadQuizHistory();
  } catch (err) {
    toast(err.message, 'err');
  }
}

async function retakeQuiz(id) {
  try {
    const data = await api(`/api/quiz/results/${id}`);
    const r = data.result || {};
    const details = Array.isArray(r.details) ? r.details : [];
    const questions = details.map((q) => {
      const question = String(q.question || '').trim();
      const qtype = String(q.type || 'mcq').toLowerCase();
      const explanation = q.explanation || '';
      if (!question) return null;
      if (isOpenQuizType(qtype)) {
        const answerText = String(q.answer_text || (typeof q.answer === 'string' ? q.answer : '') || '').trim();
        if (!answerText) return null;
        return { type: qtype, question, options: [], answer_index: -1, answer: answerText, explanation };
      }
      const options = Array.isArray(q.options) ? q.options.map(String) : (qtype === 'true_false' ? ['درست', 'غلط'] : []);
      const ans = Number(q.answer_index !== undefined && q.answer_index !== null ? q.answer_index : q.answer);
      if (options.length < 2 || !Number.isInteger(ans) || ans < 0 || ans >= options.length) return null;
      return {
        type: qtype === 'true_false' ? 'true_false' : 'mcq',
        question,
        options,
        answer_index: ans,
        answer: options[ans],
        explanation,
      };
    }).filter(Boolean);
    if (!questions.length) {
      toast('جزئیات سوال‌های این آزمون ذخیره نشده است؛ امکان برگزاری مجدد آن وجود ندارد.', 'err');
      return;
    }
    closeModal();
    switchView('quiz');
    const baseTitle = r.title || 'آزمون';
    state.quiz = {
      title: `${baseTitle} — آزمون مجدد`,
      questions,
      source_title: r.source_title || baseTitle,
    };
    resetQuizState();
    startQuizUI();
    setTimeout(() => {
      const play = $('#quiz-play');
      if (play) play.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }, 60);
  } catch (err) {
    toast(err.message, 'err');
  }
}

async function openQuizResultModal(id) {
  let loadedResult = null;
  openModal('مرور آزمون', '<div class="loading-line"><span class="spinner"></span> خواندن آزمون…</div>', [
    {
      label: 'آزمون مجدد',
      cls: 'btn-primary',
      onClick: () => retakeQuiz(id),
    },
    {
      label: 'ذخیره آزمون',
      cls: 'btn-soft',
      onClick: () => {
        if (!loadedResult) return;
        const r = loadedResult;
        const sourceTitle = r.source_title || r.title || 'آزمون';
        const questions = (r.details || []).map((q) => ({
          type: q.type || 'mcq',
          question: q.question,
          options: q.options || [],
          selected: q.selected,
          answer: q.answer,
          answer_index: q.answer_index !== undefined ? q.answer_index : q.answer,
          answer_text: q.answer_text || '',
          explanation: q.explanation || '',
          feedback: q.feedback || '',
        }));
        openExportFormatModal(r.title || 'آزمون', () => quizToMarkdown(r.title || 'آزمون', questions, sourceTitle), 'quiz', sourceTitle);
      },
    },
    { label: 'بستن', cls: 'btn-ghost', onClick: closeModal },
  ], { wide: true });
  try {
    const data = await api(`/api/quiz/results/${id}`);
    const r = data.result || {};
    loadedResult = r;
    const date = new Date(r.created_at);
    const dateTxt = formatJalaliDate(date);
    const head = `<div class="quiz-review-summary">
      <strong>${escapeHtml(r.title || 'آزمون')}</strong><br>
      ${dateTxt ? `تاریخ: ${dateTxt} • ` : ''}نمره: ${faNum(r.correct || 0)} از ${faNum(r.total || 0)} (${faNum(r.percent || 0)}٪)
    </div>`;
    const details = Array.isArray(r.details) ? r.details : [];
    let body;
    if (!details.length) {
      body = `${head}<p class="muted" style="margin:0;line-height:1.9">جزئیات سوال‌های این آزمون ذخیره نشده است (آزمون‌های جدیدتر با جزئیات کامل ذخیره می‌شوند).</p>`;
    } else {
      body = head + details.map((q, qi) => {
        const qtype = String(q.type || 'mcq').toLowerCase();
        const options = Array.isArray(q.options) ? q.options : [];
        const exp = q.explanation
          ? `<div class="quiz-review-exp"><strong>توضیح:</strong> ${escapeHtml(q.explanation)}</div>`
          : '';
        if (isOpenQuizType(qtype)) {
          const userAns = q.selected !== null && q.selected !== undefined && String(q.selected).trim() ? String(q.selected) : '—';
          const refAns = q.answer_text || (typeof q.answer === 'string' ? q.answer : '') || '—';
          const feedback = q.feedback ? `<div class="quiz-review-feedback"><strong>بازخورد:</strong> ${escapeHtml(q.feedback)}</div>` : '';
          const score = q.score !== null && q.score !== undefined ? `<span class="quiz-score-pill ${Number(q.score) >= 80 ? '' : (Number(q.score) < 50 ? 'low' : 'mid')}">${faNum(Number(q.score))} از ۱۰۰</span>` : '';
          return `<div class="quiz-review-item">
            <div class="quiz-review-q">${faNum(qi + 1)}. <span class="quiz-type-tag type-${escapeHtml(qtype)}">${escapeHtml(QUIZ_TYPE_META[qtype] || '')}</span> ${escapeHtml(q.question || '')} ${score}</div>
            <div class="quiz-review-open"><strong>پاسخ تو:</strong> ${escapeHtml(userAns)}</div>
            <div class="quiz-review-open correct"><strong>پاسخ نمونه:</strong> ${escapeHtml(refAns)}</div>
            ${feedback}${exp}
          </div>`;
        }
        const answer = Number(q.answer);
        const selected = Number(q.selected);
        const opts = (qtype === 'true_false' && options.length < 2 ? ['درست', 'غلط'] : options).map((opt, oi) => {
          const isCorrect = oi === answer;
          const isWrong = oi === selected && oi !== answer;
          const marks = [];
          if (isCorrect) marks.push('پاسخ درست');
          if (isWrong) marks.push('انتخاب تو');
          return `<div class="quiz-review-opt ${isCorrect ? 'correct' : ''} ${isWrong ? 'wrong' : ''}">
            <span class="opt-mark">${faNum(oi + 1)})</span>
            <span>${escapeHtml(opt)}${marks.length ? ` <small>(${marks.join(' • ')})</small>` : ''}</span>
          </div>`;
        }).join('');
        return `<div class="quiz-review-item">
          <div class="quiz-review-q">${faNum(qi + 1)}. ${qtype === 'true_false' ? `<span class="quiz-type-tag type-true_false">درست / غلط</span> ` : ''}${escapeHtml(q.question || '')}</div>
          ${opts}${exp}
        </div>`;
      }).join('');
    }
    const modalBody = $('#modal-body');
    if (modalBody) {
      modalBody.innerHTML = `<div id="quiz-review-speak" class="modal-speak-slot"></div>${body}`;
      if (details.length) {
        const speech = details.map((q, qi) => {
          const qtype = String(q.type || 'mcq').toLowerCase();
          if (isOpenQuizType(qtype)) {
            const refAns = q.answer_text || (typeof q.answer === 'string' ? q.answer : '') || '';
            return `سوال شماره ${faNum(qi + 1)}: ${q.question || ''}. پاسخ نمونه: ${refAns}. ${q.explanation || ''}`;
          }
          const options = q.options || [];
          const answer = options[Number(q.answer)] || q.answer_text || '';
          return `سوال شماره ${faNum(qi + 1)}: ${q.question || ''}. پاسخ درست: ${answer}. ${q.explanation || ''}`;
        }).join('\n');
        const slot = $('#quiz-review-speak');
        if (slot) slot.appendChild(createSpeakButton(() => speech, '🔊 خواندن سوال‌ها'));
        if (autoReadEnabled() || autoReadQuizQaEnabled()) autoSpeakText(speech, { silent: true });
      }
    }
  } catch (err) {
    const modalBody = $('#modal-body');
    if (modalBody) modalBody.innerHTML = `<p style="margin:0;color:var(--red);line-height:1.9">${escapeHtml(err.message)}</p>`;
  }
}

function renderWrongQuestions() {
  const list = $('#wrong-list');
  if (!list) return;
  const count = state.wrongQuestions.length;
  $('#wrong-count').textContent = `${faNum(count)} سوال در بانک`;
  $('#practice-wrong-btn').disabled = count === 0;
  list.innerHTML = '';
  if (!count) {
    list.innerHTML = '<p class="muted" style="margin:0">هنوز سوال غلطی ثبت نشده است. هر اشتباه در آزمون‌ها اینجا ذخیره می‌شود تا دوباره تمرینش کنی.</p>';
    return;
  }
  state.wrongQuestions.forEach((item) => {
    const row = document.createElement('div');
    row.className = 'wrong-item';
    const correctText = (item.options || [])[item.answer_index] || item.answer_text || '—';
    const typeLabel = item.qtype && item.qtype !== 'mcq' ? (QUIZ_TYPE_META[item.qtype] || '') : '';
    row.innerHTML = `
      <div class="wrong-item-main">
        <div class="wrong-q">${typeLabel ? `<span class="quiz-type-tag type-${escapeHtml(item.qtype)}">${escapeHtml(typeLabel)}</span> ` : ''}${escapeHtml(item.question)}</div>
        <div class="wrong-answer">پاسخ درست: ${escapeHtml(correctText)}</div>
        ${item.explanation ? `<div class="wrong-exp">${escapeHtml(item.explanation)}</div>` : ''}
      </div>
      ${item.times_wrong > 1 ? `<span class="wrong-badge">${faNum(item.times_wrong)} بار غلط</span>` : ''}
      <button class="icon-btn" data-wrong-delete="${item.id}" title="حذف از بانک">
        <svg viewBox="0 0 24 24"><path d="M3 6h18M8 6V4h8v2M19 6l-1 14H6L5 6M10 11v6M14 11v6"/></svg>
      </button>`;
    list.appendChild(row);
  });
}

function practiceWrongQuestions() {
  if (!state.wrongQuestions.length) {
    toast('بانک سوالات غلط خالی است.', 'err');
    return;
  }
  const questions = state.wrongQuestions
    .map((q) => {
      const qtype = q.qtype || 'mcq';
      if (isOpenQuizType(qtype)) {
        if (!q.answer_text) return null;
        return { type: qtype, question: q.question, options: [], answer_index: -1, answer: q.answer_text, explanation: q.explanation || '' };
      }
      if (!Array.isArray(q.options) || q.options.length < 2) return null;
      return {
        type: qtype,
        question: q.question,
        options: q.options,
        answer_index: q.answer_index,
        answer: (q.options[q.answer_index] !== undefined ? q.options[q.answer_index] : (q.answer_text || '')),
        explanation: q.explanation || '',
      };
    })
    .filter(Boolean)
    .sort(() => Math.random() - 0.5);
  if (!questions.length) {
    toast('سوال قابل تمرینی در بانک نیست.', 'err');
    return;
  }
  state.quiz = { title: 'تمرین سوالات غلط', questions, source_title: 'تمرین سوالات غلط' };
  resetQuizState();
  startQuizUI();
  $('#quiz-play').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
}

function startQuizUI() {
  $('#quiz-setup').hidden = true;
  $('#quiz-result').hidden = true;
  $('#wrong-bank-panel').hidden = true;
  const historyPanel = $('#quiz-history-panel');
  if (historyPanel) historyPanel.hidden = true;
  $('#quiz-play').hidden = false;
  renderQuizQuestion();
  startQuizTimer();
}

function renderQuizQuestion() {
  if (!state.quiz) return;
  const q = state.quiz.questions[state.quizIndex];
  if (!q) { showQuizResult(); return; }
  resetSpeakButtons();
  state.quizSelected = null;
  state.quizOpenAnswer = '';
  state.quizGrading = false;
  state.quizSubmitted = false;
  const qtype = quizQuestionType(q);
  const openType = isOpenQuizType(qtype);
  const totalQuestions = state.quiz.questions.length;
  $('#quiz-title').textContent = state.quiz.title || 'آزمون LeCat';
  $('#quiz-progress').textContent = `سوال ${faNum(state.quizIndex + 1)} از ${faNum(totalQuestions)} • ${QUIZ_TYPE_META[qtype] || 'سوال'}`;
  $('#quiz-question').innerHTML = `<span class="quiz-type-tag type-${qtype}">${escapeHtml(QUIZ_TYPE_META[qtype] || 'سوال')}</span> ${escapeHtml(q.question)}`;
  const box = $('#quiz-options');
  box.innerHTML = '';
  if (openType) {
    const rows = qtype === 'essay' ? 5 : (qtype === 'fill_blank' ? 2 : 3);
    box.innerHTML = `<div class="quiz-open-wrap">
      <textarea id="quiz-open-input" class="input" rows="${rows}" placeholder="${qtype === 'fill_blank' ? 'کلمه یا عبارت جاافتاده را بنویس…' : 'پاسخت را اینجا بنویس…'}"></textarea>
      <small class="muted">${qtype === 'fill_blank' ? 'پاسخ کوتاه و دقیق بنویس.' : 'پاسخ‌های باز با هوش مصنوعی تصحیح و بازخورد داده می‌شوند.'}</small>
    </div>`;
    const input = $('#quiz-open-input');
    if (input) {
      input.addEventListener('input', () => {
        if (state.quizSubmitted) return;
        state.quizOpenAnswer = input.value;
        $('#quiz-submit-btn').disabled = !input.value.trim();
      });
      setTimeout(() => { try { input.focus(); } catch (e) { /* ignore */ } }, 60);
    }
  } else {
    (q.options || []).forEach((opt, idx) => {
      const btn = document.createElement('button');
      btn.className = 'quiz-option';
      btn.innerHTML = `<span class="opt-index">${qtype === 'true_false' ? (idx === 0 ? '✓' : '✕') : faNum(idx + 1)}</span><span>${escapeHtml(opt)}</span>`;
      btn.addEventListener('click', () => {
        if (state.quizSubmitted) return;
        state.quizSelected = idx;
        $$('.quiz-option', box).forEach((b, i) => b.classList.toggle('selected', i === idx));
        $('#quiz-submit-btn').disabled = false;
      });
      box.appendChild(btn);
    });
  }
  const exp = $('#quiz-explanation');
  exp.hidden = true;
  exp.className = 'quiz-explanation';
  exp.innerHTML = '';
  const speakSlot = $('#quiz-speak-slot');
  if (speakSlot) {
    speakSlot.innerHTML = '';
    const optionsText = openType ? '' : (q.options || []).map((opt, i) =>
      `گزینه ${faNum(i + 1)}، ${opt}`
    ).join('. ');
    const questionBody = String(q.question || '').trim().replace(/[.!؟?…]+$/, '');
    const questionSpeech = `سوال شماره ${faNum(state.quizIndex + 1)} از ${faNum(totalQuestions)}. ${questionBody}.${optionsText ? ` ${optionsText}.` : ''}`;
    speakSlot.appendChild(createSpeakButton(() => questionSpeech, '🔊 خواندن سوال'));
    if (autoReadEnabled() || autoReadQuizQaEnabled()) autoSpeakText(questionSpeech);
  }
  $('#quiz-submit-btn').hidden = false;
  $('#quiz-submit-btn').disabled = true;
  $('#quiz-submit-btn').textContent = openType ? 'ارسال پاسخ برای تصحیح' : 'ثبت پاسخ';
  $('#quiz-next-btn').hidden = true;
}

function showQuizExplanation(q, qtype, correct, correctText, userText, feedback, score) {
  const exp = $('#quiz-explanation');
  exp.className = `quiz-explanation ${correct ? 'correct' : 'wrong'}`;
  let html = `<strong>${correct ? '✓ پاسخ درست بود!' : '✕ پاسخ درست نبود'}</strong>`;
  if (isOpenQuizType(qtype)) {
    html += `<div>پاسخ نمونه: ${escapeHtml(correctText || '')}</div>`;
    if (userText) html += `<div class="quiz-user-answer">پاسخ تو: ${escapeHtml(userText)}</div>`;
    if (feedback) html += `<div class="quiz-feedback">${escapeHtml(feedback)}</div>`;
    if (score !== null && score !== undefined) html += `<div class="muted">امتیاز: ${faNum(score)} از ۱۰۰</div>`;
  } else {
    html += `<div>پاسخ درست: ${escapeHtml(correctText || '')}</div>`;
  }
  if (q.explanation) html += `<div style="margin-top:4px">${escapeHtml(q.explanation)}</div>`;
  exp.innerHTML = html;
  const speechParts = [`پاسخ درست: ${correctText || ''}`];
  if (feedback) speechParts.push(feedback);
  if (q.explanation) speechParts.push(q.explanation);
  const explanationSpeech = speechParts.filter(Boolean).join('. ');
  exp.appendChild(createSpeakButton(() => explanationSpeech, '🔊 خواندن پاسخ'));
  exp.hidden = false;
  if (autoReadEnabled() || autoReadQuizQaEnabled()) autoSpeakText(explanationSpeech);
}

async function submitQuizAnswer() {
  if (!state.quiz || state.quizSubmitted || state.quizGrading) return;
  const q = state.quiz.questions[state.quizIndex];
  const qtype = quizQuestionType(q);
  const openType = isOpenQuizType(qtype);
  if (openType) {
    const userAnswer = String(state.quizOpenAnswer || '').trim();
    if (!userAnswer) return;
    state.quizGrading = true;
    const submitBtn = $('#quiz-submit-btn');
    const originalLabel = submitBtn.textContent;
    submitBtn.disabled = true;
    submitBtn.innerHTML = '<span class="spinner"></span> در حال تصحیح پاسخ…';
    let result;
    try {
      result = await api('/api/quiz/grade', {
        method: 'POST',
        body: {
          question: q.question,
          type: qtype,
          reference_answer: q.answer || '',
          user_answer: userAnswer,
          explanation: q.explanation || '',
        },
      });
    } catch (err) {
      state.quizGrading = false;
      submitBtn.disabled = false;
      submitBtn.textContent = originalLabel;
      toast(err.message || 'تصحیح پاسخ ناموفق بود.', 'err');
      return;
    }
    state.quizGrading = false;
    const correct = !!result.correct;
    const feedback = result.feedback || '';
    const score = result.score !== undefined && result.score !== null ? Number(result.score) : null;
    const userEl = $('#quiz-open-input');
    if (userEl) { userEl.readOnly = true; userEl.classList.add('locked'); }
    playSound(correct ? 'correct' : 'wrong');
    state.quizSubmitted = true;
    state.quizAnswers.push({
      type: qtype,
      question: q.question,
      selected: userAnswer,
      correct,
      answer: -1,
      answer_index: -1,
      answer_text: q.answer || '',
      explanation: q.explanation || '',
      options: [],
      feedback,
      score,
    });
    showQuizExplanation(q, qtype, correct, q.answer || '', userAnswer, feedback, score);
    submitBtn.hidden = true;
    const next = $('#quiz-next-btn');
    next.hidden = false;
    next.textContent = state.quizIndex + 1 >= state.quiz.questions.length ? 'پایان و مشاهده نتیجه' : 'سوال بعدی';
    return;
  }
  if (state.quizSelected === null) return;
  const selected = state.quizSelected;
  const correct = selected === q.answer_index;
  const correctText = (q.options && q.options[q.answer_index] !== undefined) ? q.options[q.answer_index] : (q.answer || '');
  playSound(correct ? 'correct' : 'wrong');
  state.quizSubmitted = true;
  state.quizAnswers.push({
    type: qtype,
    question: q.question,
    selected,
    correct,
    answer: q.answer_index,
    answer_index: q.answer_index,
    answer_text: correctText,
    explanation: q.explanation || '',
    options: q.options || [],
  });
  const opts = $$('.quiz-option', $('#quiz-options'));
  opts.forEach((btn, idx) => {
    btn.disabled = true;
    btn.classList.remove('selected');
    if (idx === q.answer_index) btn.classList.add('correct');
    if (idx === selected && !correct) btn.classList.add('wrong');
  });
  showQuizExplanation(q, qtype, correct, correctText, correct ? '' : (q.options[selected] || ''), '', null);
  $('#quiz-submit-btn').hidden = true;
  const next = $('#quiz-next-btn');
  next.hidden = false;
  next.textContent = state.quizIndex + 1 >= state.quiz.questions.length ? 'پایان و مشاهده نتیجه' : 'سوال بعدی';
}

function nextQuizQuestion() {
  if (!state.quiz) return;
  playSound('next');
  state.quizIndex += 1;
  if (state.quizIndex >= state.quiz.questions.length) {
    showQuizResult();
  } else {
    renderQuizQuestion();
  }
}

function recordQuizResult() {
  if (state.quizRecorded || !state.quiz) return;
  state.quizRecorded = true;
  fillUnanswered();
  const total = state.quiz.questions.length;
  const correctAnswers = state.quizAnswers.filter((a) => a.correct);
  const wrongAnswers = state.quizAnswers.filter((a) => !a.correct);
  const payload = {
    title: state.quiz.title || 'آزمون LeCat',
    source_title: state.quiz.source_title || '',
    total,
    correct: correctAnswers.length,
    details: state.quizAnswers.map((a) => ({
      type: a.type || 'mcq',
      question: a.question,
      options: a.options || [],
      selected: a.selected,
      answer: a.answer,
      answer_index: a.answer_index !== undefined ? a.answer_index : a.answer,
      answer_text: a.answer_text || '',
      explanation: a.explanation || '',
      feedback: a.feedback || '',
      score: a.score !== undefined ? a.score : null,
    })),
    wrong_questions: wrongAnswers.map((a) => {
      const qtype = a.type || 'mcq';
      if (isOpenQuizType(qtype)) {
        return {
          type: qtype,
          question: a.question,
          options: [],
          answer_index: -1,
          answer_text: a.answer_text || '',
          explanation: a.explanation || '',
        };
      }
      return {
        type: qtype,
        question: a.question,
        options: a.options || [],
        answer_index: a.answer,
        answer_text: a.answer_text || '',
        explanation: a.explanation || '',
      };
    }),
    correct_questions: correctAnswers.map((a) => a.question),
  };
  api('/api/quiz/results', { method: 'POST', body: payload })
    .then(() => {
      loadWrongQuestions();
      loadQuizHistory();
    })
    .catch(() => {});
}

function showQuizResult() {
  stopQuizTimer();
  resetSpeakButtons();
  $('#quiz-play').hidden = true;
  $('#quiz-result').hidden = false;
  $('#wrong-bank-panel').hidden = false;
  const historyPanel = $('#quiz-history-panel');
  if (historyPanel) historyPanel.hidden = false;
  fillUnanswered();
  const total = state.quiz ? state.quiz.questions.length : 0;
  const correct = state.quizAnswers.filter((a) => a.correct).length;
  const percent = total ? Math.round((correct / total) * 100) : 0;
  playSound(percent >= 80 ? 'success' : (percent < 50 ? 'error' : 'toast_ok'));
  $('#quiz-score').innerHTML = `<span>${faNum(percent)}٪</span>`;
  $('#quiz-score').style.background = `conic-gradient(var(--accent) ${percent * 3.6}deg, #efe7d8 0deg)`;
  let message;
  if (percent >= 80) message = `عالی بود! ${faNum(correct)} از ${faNum(total)} پاسخ درست. آمادگی‌ات خیلی خوب است. 🎉`;
  else if (percent >= 50) message = `خوب بود! ${faNum(correct)} از ${faNum(total)} پاسخ درست. چند مفهوم را مرور کن و دوباره امتحان بده.`;
  else message = `${faNum(correct)} از ${faNum(total)} پاسخ درست. نگران نباش؛ با مرور و فلش‌کارت خیلی بهتر می‌شود.`;
  if (state.quizTimeUp) message = `زمان آزمون تمام شد. ${message}`;
  $('#quiz-result-title').textContent = `نتیجه: ${state.quiz && state.quiz.title ? state.quiz.title : 'آزمون LeCat'}`;
  $('#quiz-result-text').textContent = message;
  recordQuizResult();
  if (autoReadResultsEnabled()) {
    autoSpeakText(`نتیجه آزمون: ${message}`, { silent: true });
  }
}

function exitQuiz() {
  stopQuizTimer();
  resetSpeakButtons();
  state.quiz = null;
  $('#quiz-play').hidden = true;
  $('#quiz-result').hidden = true;
  $('#quiz-setup').hidden = false;
  $('#wrong-bank-panel').hidden = false;
  const historyPanel = $('#quiz-history-panel');
  if (historyPanel) historyPanel.hidden = false;
  refreshQuizSources();
  loadWrongQuestions();
  loadQuizHistory();
}

async function generateQuiz() {
  const selectedId = Number(($('#quiz-sources') && $('#quiz-sources').value) || 0);
  const ids = selectedId ? [selectedId] : [];
  if (!ids.length) {
    toast('اول یک منبع انتخاب کن.', 'err');
    return;
  }
  let count = null;
  const rawCount = $('#quiz-count').value.trim();
  if (rawCount !== '') {
    count = Math.round(Number(rawCount));
    if (!Number.isFinite(count)) count = null;
    else {
      count = Math.max(3, Math.min(40, count));
      $('#quiz-count').value = String(count);
    }
  }
  const btn = $('#generate-quiz-btn');
  const original = btn.textContent;
  btn.disabled = true;
  btn.innerHTML = '<span class="spinner"></span> در حال ساخت آزمون…';
  try {
    const data = await api('/api/generate', {
      method: 'POST',
      body: {
        action: 'quiz',
        source_ids: ids,
        count,
        quiz_mode: ($('#quiz-mode') && $('#quiz-mode').value) || 'mcq',
        instruction: $('#quiz-instruction').value.trim(),
      },
    });
    state.quiz = data.quiz;
    resetQuizState();
    const timed = $('#quiz-timed').checked;
    let minutes = Math.round(Number($('#quiz-minutes').value));
    if (!Number.isFinite(minutes)) minutes = 10;
    minutes = Math.max(1, Math.min(180, minutes));
    $('#quiz-minutes').value = String(minutes);
    state.quizTimed = timed;
    state.quizTimeLimit = timed ? minutes * 60 : 0;
    startQuizUI();
  } catch (err) {
    toast(err.message, 'err');
  } finally {
    btn.disabled = false;
    btn.textContent = original;
  }
}

/* ===================== Study guide & PowerPoint ===================== */
function setStudyGuideTab(tab) {
  const current = tab === 'presentation' ? 'presentation' : (tab === 'podcast' ? 'podcast' : 'guide');
  const changed = state.sgTab !== current;
  state.sgTab = current;
  if (changed) {
    resetSpeakButtons();
    if (typeof stopPodcast === 'function') stopPodcast();
    if (typeof setPodcastStageOpen === 'function') setPodcastStageOpen(false);
    if (state.sgResult) {
      state.sgResult = null;
      renderStudioResult('sg', null);
    }
    if (state.presentation) {
      state.presentation = null;
      state.presentationSavedPath = '';
      renderPresentation();
    }
    state.studioHistoryCollapsed.study_guide = true;
    state.studioHistoryCollapsed.presentation = true;
    state.studioHistoryCollapsed.podcast = true;
    updateStudioHistoryCollapse('study_guide');
    updateStudioHistoryCollapse('presentation');
    updateStudioHistoryCollapse('podcast');
  }
  $$('#study-guide-tabs .view-tab').forEach((btn) => btn.classList.toggle('active', btn.dataset.sgTab === current));
  const guidePanel = $('#study-guide-panel');
  const presPanel = $('#presentation-panel');
  const podcastPanel = $('#podcast-panel');
  if (guidePanel) guidePanel.hidden = current !== 'guide';
  if (presPanel) presPanel.hidden = current !== 'presentation';
  if (podcastPanel) podcastPanel.hidden = current !== 'podcast';
  if (current === 'presentation') {
    refreshStudyGuideSources();
    setPresentationMode(state.presMode || 'local');
    loadGammaStatus(true);
    loadStudioHistory('presentation');
  } else if (current === 'podcast') {
    refreshPodcastSources();
    loadPodcastForSource();
    loadStudioHistory('podcast');
  } else {
    loadStudioHistory('study_guide');
  }
}

function renderPresentation() {
  const box = $('#pres-result');
  if (!box) return;
  const deck = state.presentation;
  const histSec = $('#pres-history-section');
  if (histSec) histSec.hidden = !!deck;
  if (!deck) {
    resetSpeakButtons();
    state.studioHistoryCollapsed.presentation = false;
    updateStudioHistoryCollapse('presentation');
    box.hidden = true;
    const slidesEl = $('#pres-slides');
    if (slidesEl) slidesEl.innerHTML = '';
    const speak = $('#pres-speak');
    if (speak) speak.innerHTML = '';
    const folderBtn = $('#pres-open-folder-btn');
    if (folderBtn) folderBtn.hidden = true;
    const saveBtnReset = $('#pres-save-btn');
    if (saveBtnReset) {
      saveBtnReset.hidden = false;
      saveBtnReset.disabled = false;
      saveBtnReset.textContent = 'ذخیره پاورپوینت (.pptx)';
    }
    return;
  }
  box.hidden = false;
  const isGamma = !!(deck.gamma || deck.engine === 'gamma');
  const titleEl = $('#pres-result-title');
  if (titleEl) {
    titleEl.innerHTML = `${escapeHtml(deck.title || 'پاورپوینت')}${isGamma ? ' <span class="gamma-history-tag">ساخته شده با گاما</span>' : ''}`;
  }
  const slides = deck.slides || [];
  const slidesEl = $('#pres-slides');
  if (slidesEl) {
    if (isGamma) {
      slidesEl.innerHTML = `<div class="gamma-deck-card">
        <div class="gamma-deck-head">
          <span class="gamma-deck-badge">✨ ساخته شده با گاما</span>
          <span class="muted">این پاورپوینت به‌صورت خودکار توسط Gamma.app ساخته شده است.</span>
        </div>
        <div class="button-row">
          ${deck.gamma_url ? '<button class="btn btn-primary btn-sm" type="button" data-pres-gamma-open>باز کردن در Gamma</button>' : ''}
          ${deck.export_url ? '<button class="btn btn-soft btn-sm" type="button" data-pres-gamma-download>دانلود فایل PPTX</button>' : ''}
        </div>
      </div>`;
    } else {
      slidesEl.innerHTML = slides.map((s, i) => `<div class="pres-slide-card"><strong>اسلاید ${faNum(i + 1)}: ${escapeHtml(s.title || '')}</strong><ul>${(s.bullets || []).map((b) => `<li>${escapeHtml(b)}</li>`).join('')}</ul></div>`).join('');
    }
  }
  const outlineText = isGamma
    ? `${deck.title || 'پاورپوینت'}؛ ساخته شده با گاما`
    : [deck.title, ...slides.map((s, i) => `اسلاید ${i + 1}: ${s.title}. ${(s.bullets || []).join('، ')}`)].join('\n');
  const slot = $('#pres-speak');
  if (slot) {
    slot.innerHTML = '';
    slot.appendChild(createSpeakButton(() => outlineText, '🔊 خواندن خلاصه اسلایدها'));
  }
  const folderBtn = $('#pres-open-folder-btn');
  if (folderBtn) folderBtn.hidden = !state.presentationSavedPath;
  const saveBtn = $('#pres-save-btn');
  if (saveBtn) {
    saveBtn.hidden = isGamma;
    saveBtn.disabled = false;
    saveBtn.textContent = 'ذخیره پاورپوینت (.pptx)';
  }
  if (autoReadEnabled() && !state.presentationAutoRead) {
    state.presentationAutoRead = true;
    autoSpeakText(outlineText, { requireAutoRead: true });
  }
}

async function generatePresentation() {
  const sourceId = Number(($('#pres-source') && $('#pres-source').value) || 0);
  if (!sourceId) { toast('اول یک منبع انتخاب کن.', 'err'); return; }
  const count = Math.min(15, Math.max(3, Math.round(Number(($('#pres-count') && $('#pres-count').value) || 8)) || 8));
  const btn = $('#pres-generate-btn');
  const original = btn.textContent;
  btn.disabled = true;
  btn.innerHTML = '<span class="spinner"></span> در حال ساخت پاورپوینت…';
  try {
    const data = await api('/api/generate', {
      method: 'POST',
      body: {
        action: 'presentation',
        source_ids: [sourceId],
        count,
        instruction: (($('#pres-instruction') && $('#pres-instruction').value) || '').trim(),
      },
    });
    state.presentation = data.presentation;
    state.presentationSourceTitle = data.source_title || '';
    state.presentationSavedPath = '';
    state.presentationAutoRead = false;
    renderPresentation();
    loadStudioHistory('presentation');
    toast('ساختار پاورپوینت آماده شد؛ حالا می‌توانی آن را ذخیره کنی.', 'ok');
  } catch (err) {
    toast(err.message, 'err');
  } finally {
    btn.disabled = false;
    btn.textContent = original;
  }
}

async function savePresentation() {
  if (!state.presentation) return;
  const btn = $('#pres-save-btn');
  if (btn) btn.disabled = true;
  try {
    const data = await api('/api/presentation/export', {
      method: 'POST',
      body: {
        presentation: state.presentation,
        title: state.presentation.title || 'پاورپوینت LeCat',
        source_title: state.presentationSourceTitle || '',
      },
    });
    state.presentationSavedPath = data.path || '';
    const folderBtn = $('#pres-open-folder-btn');
    if (folderBtn) folderBtn.hidden = !data.path;
    if (btn) btn.disabled = false;
    showExportDone(data, 'پاورپوینت ذخیره شد');
  } catch (err) {
    toast(err.message, 'err');
    if (btn) btn.disabled = false;
  }
}

function clearPresentation() {
  state.presentation = null;
  state.presentationSavedPath = '';
  renderPresentation();
  loadStudioHistory('presentation');
}

function openSavedPresentationFolder() {
  if (state.presentationSavedPath) openOutputFolder({ file: state.presentationSavedPath });
  else openOutputFolder({ folder: 'presentation' });
}

/* ---------- Gamma.app ---------- */
function stopGammaPolling() {
  if (state.gammaPollTimer) {
    clearInterval(state.gammaPollTimer);
    state.gammaPollTimer = null;
  }
}

function setGammaUI(status) {
  const box = $('#gamma-status-box');
  if (!box) return;
  const st = status || {};
  const name = st.state || 'idle';
  const running = name === 'starting' || name === 'running';
  const genBtn = $('#gamma-generate-btn');
  if (genBtn) genBtn.disabled = running;
  const cancelBtn = $('#gamma-cancel-btn');
  if (cancelBtn) cancelBtn.hidden = !running;
  if (name === 'idle' && !st.gamma_url && !st.error) {
    box.hidden = true;
    return;
  }
  box.hidden = false;
  const textEl = $('#gamma-status-text');
  const progress = $('#gamma-progress');
  const bar = $('#gamma-progress-bar');
  const actions = $('#gamma-result-actions');
  if (progress) progress.hidden = !running;
  if (bar && running) {
    const pct = st.progress && st.progress.percent != null ? Number(st.progress.percent) : 10;
    bar.style.width = `${Math.max(5, Math.min(99, pct))}%`;
  }
  if (textEl) {
    if (name === 'starting') textEl.textContent = 'در حال ارسال درخواست به Gamma.app…';
    else if (name === 'running') {
      const p = st.progress || {};
      let extra = '';
      if (p.percent != null) extra = ` (${faNum(Math.round(Number(p.percent) || 0))}٪${p.total ? ` — ${faNum(p.done || 0)} از ${faNum(p.total)} کارت` : ''})`;
      textEl.textContent = `Gamma در حال ساخت پاورپوینت است؛ ممکن است چند دقیقه طول بکشد…${extra}`;
    } else if (name === 'completed') textEl.textContent = 'پاورپوینت در Gamma آماده شد!';
    else if (name === 'error') textEl.textContent = `خطا: ${st.error || 'نامشخص'}`;
    else textEl.textContent = '';
  }
  const hasResult = name === 'completed' && (st.gamma_url || st.export_url);
  if (actions) actions.hidden = !hasResult;
  const openBtn = $('#gamma-open-btn');
  if (openBtn) openBtn.hidden = !st.gamma_url;
  const dlBtn = $('#gamma-download-btn');
  if (dlBtn) dlBtn.hidden = !st.export_url;
  const folderBtn = $('#gamma-open-folder-btn');
  if (folderBtn && name !== 'completed') folderBtn.hidden = true;
}

function startGammaPolling() {
  if (state.gammaPollTimer) return;
  state.gammaPollTimer = setInterval(async () => {
    try {
      const data = await api('/api/presentation/gamma/status');
      const st = data.status || {};
      state.gammaStatus = st;
      setGammaUI(st);
      if (st.state === 'completed') {
        stopGammaPolling();
        loadStudioHistory('presentation');
        toast('پاورپوینت Gamma آماده شد و در تاریخچه ذخیره شد.', 'ok');
      } else if (st.state === 'error') {
        stopGammaPolling();
        toast(`ساخت در Gamma ناموفق بود: ${st.error || 'خطای نامشخص'}`, 'err');
      } else if (st.state === 'idle') {
        stopGammaPolling();
      }
    } catch (e) { /* keep polling */ }
  }, 3000);
}

async function loadGammaStatus(silent = true) {
  try {
    const data = await api('/api/presentation/gamma/status');
    const st = data.status || {};
    state.gammaStatus = st;
    setGammaUI(st);
    if (st.state === 'starting' || st.state === 'running') startGammaPolling();
    if (st.state === 'completed') loadStudioHistory('presentation');
    return st;
  } catch (err) {
    if (!silent) toast(err.message, 'err');
    return null;
  }
}

async function startGammaPresentation() {
  const sourceId = Number(($('#pres-source') && $('#pres-source').value) || 0);
  const instruction = (($('#pres-instruction') && $('#pres-instruction').value) || '').trim();
  const topic = (!sourceId && state.presMode === 'gamma')
    ? ((($('#gamma-topic-input') && $('#gamma-topic-input').value) || '').trim())
    : '';
  if (!sourceId && !topic && !instruction) {
    toast('برای ساخت با گاما بدون منبع، موضوع یا توضیح پاورپوینت را بنویس.', 'err');
    return;
  }
  const count = Math.min(10, Math.max(1, Math.round(Number(($('#pres-count') && $('#pres-count').value) || 8)) || 8));
  const body = {
    source_ids: sourceId ? [sourceId] : [],
    num_cards: count,
    topic,
    instruction,
  };
  try {
    const btn = $('#gamma-generate-btn');
    if (btn) btn.disabled = true;
    const data = await api('/api/presentation/gamma/start', { method: 'POST', body });
    state.gammaStatus = data.status || {};
    setGammaUI(state.gammaStatus);
    startGammaPolling();
    toast('درخواست به Gamma.app ارسال شد؛ ساخت ممکن است چند دقیقه طول بکشد.', 'ok');
  } catch (err) {
    toast(err.message, 'err');
    const btn = $('#gamma-generate-btn');
    if (btn) btn.disabled = false;
  }
}

function goToGammaKeySettings() {
  closeModal();
  switchView('settings');
  setTimeout(() => {
    const box = $('#gamma-key-box');
    if (box) {
      box.scrollIntoView({ behavior: 'smooth', block: 'center' });
      box.classList.add('gamma-key-highlight');
      setTimeout(() => box.classList.remove('gamma-key-highlight'), 2200);
    }
    const input = $('#gamma-settings-key-input');
    if (input) {
      setTimeout(() => {
        try { input.focus(); } catch (e) { /* ignore */ }
      }, 350);
    }
  }, 220);
}

function openGammaHelpModal() {
  const html = `<div class="gamma-help">
    <p>برای ساخت خودکار پاورپوینت با <strong>Gamma.app</strong> به کلید API گاما نیاز داری.</p>
    <ol>
      <li>از صفحه <a href="https://gamma.app/settings/api-keys" target="_blank" rel="noopener">gamma.app/settings/api-keys</a> کلید API گاما را بگیر.</li>
      <li>در LeCat به بخش «تنظیمات ← اتصال به سرویس هوش مصنوعی ← کلید API گاما» برو و کلید را ذخیره کن.</li>
      <li>در حالت گاما انتخاب منبع اختیاری است؛ اگر منبعی انتخاب نکنی، موضوع یا توضیح را در کادر «توضیح یا تمرکز خاص» بنویس تا پاورپوینت خارج از منابع کتابخانه ساخته شود.</li>
    </ol>
    <p class="muted">استفاده از API گاما ممکن است از اعتبار (Credits) حساب گاما کم کند.</p>
  </div>`;
  openModal('راهنمای کلید API گاما', html, [
    { label: 'رفتن به تنظیمات و کلید گاما', cls: 'btn-primary', id: 'gamma-help-go-btn', onClick: goToGammaKeySettings },
    { label: 'بستن', cls: 'btn-ghost', onClick: closeModal },
  ]);
}

async function cancelGammaPresentation() {
  try {
    const data = await api('/api/presentation/gamma/cancel', { method: 'POST', body: {} });
    stopGammaPolling();
    state.gammaStatus = data.status || {};
    setGammaUI(state.gammaStatus);
    toast('پیگیری ساخت Gamma لغو شد.');
  } catch (err) {
    toast(err.message, 'err');
  }
}

async function openGammaUrl() {
  const url = state.gammaStatus && state.gammaStatus.gamma_url;
  if (!url) return;
  try {
    await api('/api/open-url', { method: 'POST', body: { url } });
  } catch (err) {
    toast(err.message, 'err');
  }
}

async function downloadGammaExport() {
  const st = state.gammaStatus || {};
  if (!st.export_url) {
    toast('فایل خروجی PPTX در دسترس نیست؛ از دکمه «باز کردن در Gamma» استفاده کن.', 'err');
    return;
  }
  const btn = $('#gamma-download-btn');
  const original = btn ? btn.textContent : '';
  if (btn) { btn.disabled = true; btn.innerHTML = '<span class="spinner"></span> دانلود…'; }
  try {
    const data = await api('/api/presentation/gamma/download', {
      method: 'POST',
      body: {
        url: st.export_url,
        title: st.title || 'پاورپوینت Gamma',
        source_title: st.source_title || '',
      },
    });
    state.gammaSavedPath = data.path || '';
    const folderBtn = $('#gamma-open-folder-btn');
    if (folderBtn) folderBtn.hidden = false;
    showExportDone(data, 'خروجی Gamma ذخیره شد');
  } catch (err) {
    toast(err.message, 'err');
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = original; }
  }
}

function openGammaFolder() {
  if (state.gammaSavedPath) openOutputFolder({ file: state.gammaSavedPath });
  else openOutputFolder({ folder: 'presentation' });
}

async function openGammaFromDeck() {
  const url = state.presentation && state.presentation.gamma_url;
  if (!url) { toast('لینک صفحه Gamma برای این مورد ذخیره نشده است.', 'err'); return; }
  try {
    await api('/api/open-url', { method: 'POST', body: { url } });
  } catch (err) {
    toast(err.message, 'err');
  }
}

async function downloadGammaFromDeck() {
  const deck = state.presentation || {};
  const url = deck.export_url;
  if (!url) {
    toast('فایل خروجی PPTX در دسترس نیست؛ از دکمه «باز کردن در Gamma» استفاده کن.', 'err');
    return;
  }
  const btn = document.querySelector('[data-pres-gamma-download]');
  const original = btn ? btn.textContent : '';
  if (btn) { btn.disabled = true; btn.innerHTML = '<span class="spinner"></span> دانلود…'; }
  try {
    const data = await api('/api/presentation/gamma/download', {
      method: 'POST',
      body: {
        url,
        title: deck.title || 'پاورپوینت Gamma',
        source_title: state.presentationSourceTitle || '',
      },
    });
    state.gammaSavedPath = data.path || '';
    state.presentationSavedPath = data.path || '';
    const folderBtn = $('#pres-open-folder-btn');
    if (folderBtn) folderBtn.hidden = false;
    showExportDone(data, 'خروجی Gamma ذخیره شد');
  } catch (err) {
    toast(err.message, 'err');
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = original; }
  }
}

/* ===================== Notebook ===================== */
function refreshNotebookSources() {
  const sel = $('#note-source-select');
  if (!sel) return;
  const prev = sel.value;
  fillSourceSelect(sel, 'بدون منبع');
  if (prev && Array.from(sel.options).some((o) => o.value === prev)) sel.value = prev;
}

function renderNotesList() {
  const list = $('#notes-list');
  const countEl = $('#notes-count');
  if (!list) return;
  const q = String(state.notesQuery || '').trim().toLowerCase();
  const all = Array.isArray(state.notes) ? state.notes : [];
  const notes = q
    ? all.filter((n) => [n.title, n.content, n.tags, n.source_title].some((v) => String(v || '').toLowerCase().includes(q)))
    : all;
  if (countEl) countEl.textContent = all.length ? `${faNum(all.length)} یادداشت` : '';
  if (!notes.length) {
    list.innerHTML = `<p class="muted" style="margin:0;line-height:1.9">${all.length ? 'یادداشتی با این عبارت پیدا نشد.' : 'هنوز یادداشتی نداری. روی «یادداشت جدید» بزن و اولین یادداشتت را بنویس.'}</p>`;
    return;
  }
  list.innerHTML = notes.map((n) => {
    const tags = String(n.tags || '').split(/[,،]/).map((t) => t.trim()).filter(Boolean);
    const dateTxt = formatJalaliDate(new Date(n.updated_at || n.created_at));
    const active = Number(state.currentNoteId) === Number(n.id);
    const excerpt = String(n.content || '').replace(/\s+/g, ' ').trim().slice(0, 90);
    return `<button type="button" class="note-row${active ? ' active' : ''}" data-note-open="${n.id}">
      <span class="note-row-title">${escapeHtml(n.title || 'یادداشت')}</span>
      ${excerpt ? `<span class="note-row-excerpt muted">${escapeHtml(excerpt)}</span>` : ''}
      <span class="note-row-meta muted">${n.source_title ? `${escapeHtml(n.source_title)} • ` : ''}${dateTxt ? escapeHtml(dateTxt) : ''}</span>
      ${tags.length ? `<span class="note-tags">${tags.map((t) => `<span class="note-tag">${escapeHtml(t)}</span>`).join('')}</span>` : ''}
    </button>`;
  }).join('');
}

function openNoteInEditor(note) {
  const idEl = $('#note-id-input');
  const heading = $('#note-editor-heading');
  const delBtn = $('#delete-note-btn');
  if (!note) {
    state.currentNoteId = null;
    if (idEl) idEl.value = '';
    if (heading) heading.textContent = 'یادداشت جدید';
    if ($('#note-title-input')) $('#note-title-input').value = '';
    if ($('#note-content-input')) $('#note-content-input').value = '';
    if ($('#note-tags-input')) $('#note-tags-input').value = '';
    const srcSel = $('#note-source-select');
    if (srcSel) srcSel.value = '';
    if (delBtn) delBtn.hidden = true;
  } else {
    state.currentNoteId = note.id;
    if (idEl) idEl.value = String(note.id || '');
    if (heading) heading.textContent = `ویرایش: ${note.title || 'یادداشت'}`;
    if ($('#note-title-input')) $('#note-title-input').value = note.title || '';
    if ($('#note-content-input')) $('#note-content-input').value = note.content || '';
    if ($('#note-tags-input')) $('#note-tags-input').value = note.tags || '';
    const srcSel = $('#note-source-select');
    if (srcSel) srcSel.value = note.source_id ? String(note.source_id) : '';
    if (delBtn) delBtn.hidden = false;
  }
  renderNotesList();
}

function newNoteInEditor() {
  openNoteInEditor(null);
  const titleInput = $('#note-title-input');
  if (titleInput) setTimeout(() => { try { titleInput.focus(); } catch (e) { /* ignore */ } }, 60);
}

async function loadNotes() {
  try {
    const data = await api('/api/notes');
    state.notes = data.notes || [];
  } catch (err) {
    state.notes = [];
  }
  if (state.currentNoteId && !state.notes.some((n) => Number(n.id) === Number(state.currentNoteId))) {
    state.currentNoteId = null;
  }
  renderNotesList();
  if (!state.currentNoteId && state.notes.length) {
    openNoteInEditor(state.notes[0]);
  } else if (!state.notes.length) {
    openNoteInEditor(null);
  } else {
    const current = state.notes.find((n) => Number(n.id) === Number(state.currentNoteId));
    if (current && !$('#note-id-input').value) openNoteInEditor(current);
  }
}

async function saveNote() {
  const id = Number(($('#note-id-input') && $('#note-id-input').value) || 0);
  const titleInput = $('#note-title-input');
  const contentInput = $('#note-content-input');
  const tagsInput = $('#note-tags-input');
  const srcSel = $('#note-source-select');
  const content = (contentInput && contentInput.value) || '';
  let title = (titleInput && titleInput.value || '').trim();
  if (!title) title = content.trim().split('\n')[0].slice(0, 60) || 'یادداشت';
  const sourceId = srcSel && srcSel.value ? Number(srcSel.value) : null;
  const sourceTitle = sourceId && srcSel && srcSel.options[srcSel.selectedIndex] ? srcSel.options[srcSel.selectedIndex].textContent : '';
  const btn = $('#save-note-btn');
  const original = btn ? btn.textContent : '';
  if (btn) { btn.disabled = true; btn.textContent = 'ذخیره…'; }
  try {
    const data = await api('/api/notes', {
      method: 'POST',
      body: {
        id: id || null,
        title,
        content,
        tags: (tagsInput && tagsInput.value) || '',
        source_id: sourceId,
        source_title: sourceId ? sourceTitle : '',
      },
    });
    state.notes = data.notes || [];
    const saved = data.note;
    if (saved) {
      state.currentNoteId = saved.id;
      if ($('#note-id-input')) $('#note-id-input').value = String(saved.id);
      if ($('#note-editor-heading')) $('#note-editor-heading').textContent = `ویرایش: ${saved.title || 'یادداشت'}`;
      const delBtn = $('#delete-note-btn');
      if (delBtn) delBtn.hidden = false;
    }
    renderNotesList();
    toast('یادداشت ذخیره شد.', 'ok');
  } catch (err) {
    toast(err.message, 'err');
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = original; }
  }
}

async function deleteCurrentNote() {
  const id = Number(($('#note-id-input') && $('#note-id-input').value) || 0);
  if (!id) return;
  const ok = await confirmDialog('حذف یادداشت', 'این یادداشت برای همیشه حذف شود؟', 'حذف کن');
  if (!ok) return;
  try {
    await api(`/api/notes/${id}`, { method: 'DELETE' });
    toast('یادداشت حذف شد.', 'ok');
    state.currentNoteId = null;
    await loadNotes();
  } catch (err) {
    toast(err.message, 'err');
  }
}

async function createNoteFromSource(source) {
  if (!source) return;
  try {
    const data = await api('/api/notes', {
      method: 'POST',
      body: {
        title: `یادداشت ${source.title || 'منبع'}`,
        content: '',
        tags: 'منبع',
        source_id: source.id,
        source_title: source.title || '',
      },
    });
    state.notes = data.notes || state.notes;
    const saved = data.note;
    state.currentNoteId = saved ? saved.id : null;
    switchView('notebook');
    await loadNotes();
    if (saved) openNoteInEditor(saved);
    toast('یادداشت جدید برای این منبع ساخته شد.', 'ok');
  } catch (err) {
    toast(err.message, 'err');
  }
}

async function saveResultAsNote(prefix) {
  const result = prefix === 'st' ? state.stResult : state.sgResult;
  if (!result) return;
  const tags = prefix === 'st' ? (state.stTab === 'translate' ? 'ترجمه' : 'خلاصه') : 'کمک آموزشی';
  try {
    const data = await api('/api/notes', {
      method: 'POST',
      body: {
        title: result.title || 'یادداشت',
        content: result.markdown || '',
        tags,
        source_id: null,
        source_title: result.sourceTitle || '',
      },
    });
    state.notes = data.notes || state.notes;
    toast('متن در دفترچه یادداشت ذخیره شد.', 'ok');
  } catch (err) {
    toast(err.message, 'err');
  }
}

/* ===================== Study podcast (two-voice audio) ===================== */
const PODCAST_SPEAKERS = {
  A: { name: 'آوا', voice: 'fa-IR-DilaraNeural', cls: 'speaker-a' },
  B: { name: 'کاوه', voice: 'fa-IR-FaridNeural', cls: 'speaker-b' },
};

function podcastSpeakers() {
  const saved = state.podcast && state.podcast.speakers && typeof state.podcast.speakers === 'object'
    ? state.podcast.speakers : {};
  const norm = (key, base) => {
    const src = saved[key] && typeof saved[key] === 'object' ? saved[key] : {};
    const name = String(src.name || base.name).trim() || base.name;
    const voice = String(src.voice || base.voice).trim() || base.voice;
    return { name, voice, cls: key === 'A' ? 'speaker-a' : 'speaker-b' };
  };
  return { A: norm('A', PODCAST_SPEAKERS.A), B: norm('B', PODCAST_SPEAKERS.B) };
}

function podcastSpeakerFor(line) {
  const speakers = podcastSpeakers();
  return line && String(line.speaker || 'A').toUpperCase() === 'B' ? speakers.B : speakers.A;
}

function renderPodcastText(text) {
  const src = String(text || '');
  const re = /[A-Za-z0-9][A-Za-z0-9'’+\-./#&_:;,!?()%]*(?:[ \t]+[A-Za-z0-9][A-Za-z0-9'’+\-./#&_:;,!?()%]*)*/g;
  let out = '';
  let last = 0;
  let m;
  while ((m = re.exec(src))) {
    out += escapeHtml(src.slice(last, m.index));
    out += `<bdi dir="ltr">${escapeHtml(m[0])}</bdi>`;
    last = re.lastIndex;
  }
  out += escapeHtml(src.slice(last));
  return out;
}

function podcastStorageKey(sourceId) {
  return `lecat_podcast_${sourceId || 'general'}`;
}

function savePodcastState() {
  if (!state.podcast) return;
  try {
    const key = podcastStorageKey(state.podcast.source_id);
    localStorage.setItem(key, JSON.stringify({
      title: state.podcast.title || '',
      source_title: state.podcast.source_title || '',
      source_id: state.podcast.source_id || null,
      lines: state.podcast.lines || [],
      speakers: state.podcast.speakers || null,
      history_id: state.podcast.history_id || null,
      index: state.podcastIndex || 0,
      savedAt: Date.now(),
    }));
  } catch (e) { /* ignore */ }
}

function stopPodcastAudio() {
  // Pause the actual audio element BEFORE resolving the line promise: the
  // promise resolver clears state.podcastAudio, so resolving first used to
  // leave the old audio playing in the background.
  const a = state.podcastAudio;
  state.podcastAudio = null;
  if (a) {
    try {
      a.onended = null;
      a.onerror = null;
      a.pause();
      a.currentTime = 0;
      if (typeof a.removeAttribute === 'function') a.removeAttribute('src');
      if (typeof a.load === 'function') a.load();
    } catch (e) { /* ignore */ }
  }
  const resolver = state.podcastResolve;
  state.podcastResolve = null;
  if (typeof resolver === 'function') { try { resolver(); } catch (e) { /* ignore */ } }
}

function stopPodcast(save = true) {
  state.podcastSeq += 1;
  state.podcastPlaying = false;
  stopPodcastAudio();
  updatePodcastUI();
  if (save) savePodcastState();
}

function setPodcastPageFocus(open) {
  const view = $('#view-study-guide');
  if (!view) return;
  const head = view.querySelector(':scope > .section-head');
  const tabs = $('#study-guide-tabs');
  const guide = $('#study-guide-panel');
  const pres = $('#presentation-panel');
  const podcastPanel = $('#podcast-panel');
  if (open) {
    if (head) head.hidden = true;
    if (tabs) tabs.hidden = true;
    if (guide) guide.hidden = true;
    if (pres) pres.hidden = true;
    if (podcastPanel) podcastPanel.hidden = false;
    if (state.currentView === 'study-guide') {
      const titleEl = $('#page-title');
      const subEl = $('#page-subtitle');
      if (titleEl) titleEl.textContent = 'پادکست درسی';
      if (subEl) subEl.textContent = 'گفتگوی صوتی دو نفره از منبع';
    }
  } else {
    if (head) head.hidden = false;
    if (tabs) tabs.hidden = false;
    const current = state.sgTab === 'presentation' ? 'presentation' : (state.sgTab === 'podcast' ? 'podcast' : 'guide');
    if (podcastPanel) podcastPanel.hidden = current !== 'podcast';
    if (guide) guide.hidden = current !== 'guide';
    if (pres) pres.hidden = current !== 'presentation';
    if (state.currentView === 'study-guide') {
      const meta = PAGE_META['study-guide'] || ['کمک آموزشی', ''];
      const titleEl = $('#page-title');
      const subEl = $('#page-subtitle');
      if (titleEl) titleEl.textContent = meta[0];
      if (subEl) subEl.textContent = meta[1];
    }
  }
}

function setPodcastStageOpen(open) {
  const setup = $('#podcast-setup-view');
  const stage = $('#podcast-play-view');
  const wasOpen = !!state.podcastStageOpen;
  state.podcastStageOpen = !!open;
  if (setup) setup.hidden = !!open;
  if (stage) stage.hidden = !open;
  if (open) {
    state.sgTab = 'podcast';
    setPodcastPageFocus(true);
    const view = $('#view-study-guide');
    if (view) view.scrollTop = 0;
  } else if (wasOpen) {
    setPodcastPageFocus(false);
    const view = $('#view-study-guide');
    if (view) view.scrollTop = 0;
  }
}

function openPodcastStage() {
  if (!state.podcast || !Array.isArray(state.podcast.lines) || !state.podcast.lines.length) return;
  setPodcastStageOpen(true);
  updatePodcastUI();
}

function closePodcastStage() {
  stopPodcast();
  setPodcastStageOpen(false);
  loadStudioHistory('podcast');
}

function updatePodcastUI() {
  const titleEl = $('#podcast-title');
  const progressEl = $('#podcast-progress-text');
  const playBtn = $('#podcast-play-btn');
  const linesEl = $('#podcast-lines');
  const chatEl = $('#podcast-chat');
  const emptyEl = $('#podcast-empty');
  const finishBtn = $('#podcast-finish-btn');
  const folderBtn = $('#podcast-open-folder-btn');
  const hostStrip = $('#podcast-host-strip');
  const p = state.podcast;
  if (!linesEl || !chatEl) return;
  if (!p || !Array.isArray(p.lines) || !p.lines.length) {
    linesEl.innerHTML = '';
    linesEl.dataset.podcastKey = '';
    if (emptyEl) emptyEl.hidden = false;
    if (hostStrip) hostStrip.innerHTML = '';
    if (finishBtn) finishBtn.hidden = true;
    return;
  }
  if (titleEl) titleEl.textContent = p.title || 'پادکست درسی';
  const total = p.lines.length;
  const idx = Math.min(Number(state.podcastIndex) || 0, total);
  const playing = !!state.podcastPlaying;
  const speakers = podcastSpeakers();
  const key = JSON.stringify([p.history_id || '', p.source_id || '', p.title || '', p.lines]);
  if (linesEl.dataset.podcastKey !== key) {
    linesEl.dataset.podcastKey = key;
    linesEl.innerHTML = p.lines.map((line, i) => {
      const isB = String(line.speaker || 'A').toUpperCase() === 'B';
      const sp = isB ? speakers.B : speakers.A;
      const avatar = isB ? '/assets/avatar-male.svg' : '/assets/avatar-female.svg';
      return `<div class="podcast-msg ${isB ? 'speaker-b' : 'speaker-a'}" data-podcast-line="${i}">
        <img class="podcast-avatar" src="${avatar}" alt="${escapeHtml(sp.name)}">
        <div class="podcast-bubble-wrap">
          <div class="podcast-msg-name">${escapeHtml(sp.name)}</div>
          <div class="podcast-bubble">${renderPodcastText(line.text || '')}</div>
        </div>
      </div>`;
    }).join('');
    try { chatEl.scrollTop = 0; } catch (e) { /* ignore */ }
  }
  if (hostStrip) {
    hostStrip.innerHTML = `<span class="podcast-host-chip"><img src="/assets/avatar-female.svg" alt="">${escapeHtml(speakers.A.name)}</span><span class="podcast-host-chip"><img src="/assets/avatar-male.svg" alt="">${escapeHtml(speakers.B.name)}</span>`;
  }
  let visibleCount = 0;
  let lastVisible = null;
  linesEl.querySelectorAll('.podcast-msg').forEach((el, i) => {
    const isVisible = i < idx || (playing && i === idx) || (!playing && idx >= total);
    el.classList.toggle('visible', isVisible);
    el.classList.toggle('active', playing && i === idx);
    el.classList.toggle('played', i < idx || (!playing && idx >= total));
    if (isVisible) { visibleCount += 1; lastVisible = el; }
  });
  if (emptyEl) emptyEl.hidden = visibleCount > 0;
  if (progressEl) {
    if (playing) progressEl.textContent = `در حال پخش پیام ${faNum(Math.min(idx + 1, total))} از ${faNum(total)}`;
    else if (idx >= total) progressEl.textContent = `پایان پادکست • ${faNum(total)} پیام`;
    else if (idx > 0) progressEl.textContent = `ادامه از پیام ${faNum(idx + 1)} از ${faNum(total)}`;
    else progressEl.textContent = `آماده پخش • ${faNum(total)} پیام`;
  }
  if (playBtn) {
    playBtn.disabled = playing;
    playBtn.textContent = idx >= total ? '▶ پخش از اول' : (idx > 0 ? '▶ ادامه پخش' : '▶ پخش');
  }
  const stopBtn = $('#podcast-stop-btn');
  if (stopBtn) stopBtn.disabled = !playing;
  if (folderBtn) folderBtn.hidden = !state.podcastSavedPath;
  if (finishBtn) finishBtn.hidden = !(!playing && idx >= total);
  const scrollTarget = playing ? (linesEl.querySelector('.podcast-msg.active') || lastVisible) : (idx > 0 && idx < total ? lastVisible : null);
  if (scrollTarget) {
    const targetTop = scrollTarget.offsetTop;
    const targetBottom = targetTop + scrollTarget.offsetHeight;
    const viewTop = chatEl.scrollTop;
    const viewBottom = viewTop + chatEl.clientHeight;
    if (targetBottom > viewBottom - 8) {
      chatEl.scrollTop = Math.max(0, Math.min(targetTop - 8, targetBottom - chatEl.clientHeight + 8));
    } else if (targetTop < viewTop) {
      chatEl.scrollTop = Math.max(0, targetTop - 8);
    }
  }
}

function loadPodcastForSource() {
  const sel = $('#podcast-source');
  const sourceId = sel ? Number(sel.value || 0) : 0;
  stopPodcast(false);
  let saved = null;
  if (sourceId) {
    try { saved = JSON.parse(localStorage.getItem(podcastStorageKey(sourceId)) || 'null'); } catch (e) { saved = null; }
  }
  if (saved && Array.isArray(saved.lines) && saved.lines.length) {
    state.podcast = { ...saved, source_id: sourceId };
    state.podcastIndex = Math.max(0, Math.min(saved.lines.length, Number(saved.index) || 0));
  } else {
    state.podcast = null;
    state.podcastIndex = 0;
  }
  state.podcastSavedPath = '';
  updatePodcastUI();
}

async function playPodcastFrom(index) {
  const p = state.podcast;
  if (!p || !Array.isArray(p.lines) || !p.lines.length) return;
  stopPodcastAudio();
  const seq = ++state.podcastSeq;
  if (!Number.isFinite(index) || index < 0) index = 0;
  if (index >= p.lines.length) index = 0;
  state.podcastPlaying = true;
  state.podcastIndex = index;
  updatePodcastUI();
  const playBtn = $('#podcast-play-btn');
  try {
    while (state.podcastIndex < p.lines.length) {
      if (seq !== state.podcastSeq) return;
      const i = state.podcastIndex;
      const line = p.lines[i];
      const sp = podcastSpeakerFor(line);
      updatePodcastUI();
      if (playBtn) playBtn.textContent = `⏳ آماده‌سازی پیام ${faNum(i + 1)}…`;
      const data = await api('/api/tts', { method: 'POST', body: { text: line.text, engine: 'edge', voice: sp.voice } });
      if (seq !== state.podcastSeq) return;
      const blob = base64ToBlob(data.audio_base64, data.mime || 'audio/mpeg');
      await new Promise((resolve, reject) => {
        if (seq !== state.podcastSeq) { resolve(); return; }
        const url = URL.createObjectURL(blob);
        const audio = new Audio(url);
        state.podcastAudio = audio;
        const speedEl = $('#podcast-speed');
        const speed = Number((speedEl && speedEl.value) || state.podcastSpeed || 1) || 1;
        audio.playbackRate = speed;
        let done = false;
        const finish = (err) => {
          if (done) return;
          done = true;
          if (state.podcastResolve === release) state.podcastResolve = null;
          try { URL.revokeObjectURL(url); } catch (e) { /* ignore */ }
          if (state.podcastAudio === audio) state.podcastAudio = null;
          if (err) reject(err); else resolve();
        };
        const release = () => finish();
        state.podcastResolve = release;
        audio.onended = () => finish();
        audio.onerror = () => finish(new Error('فایل صوتی این پیام قابل پخش نبود.'));
        const pr = audio.play();
        if (pr && pr.catch) pr.catch((err) => finish(err || new Error('پخش صدا با خطا مواجه شد.')));
      });
      if (seq !== state.podcastSeq) return;
      state.podcastIndex = i + 1;
      savePodcastState();
      if (state.podcastIndex >= p.lines.length) {
        state.podcastPlaying = false;
        state.podcastIndex = p.lines.length;
        updatePodcastUI();
        savePodcastState();
        playSound('success');
        return;
      }
      updatePodcastUI();
    }
  } catch (err) {
    if (seq !== state.podcastSeq) return;
    state.podcastPlaying = false;
    updatePodcastUI();
    const msg = err && err.name === 'NotAllowedError'
      ? 'مرورگر اجازه پخش صدا را نداد؛ دوباره دکمه پخش را بزن.'
      : (err && err.message ? err.message : 'خطای نامشخص');
    toast(`پخش پادکست ناموفق بود: ${msg}`, 'err');
  }
}

function togglePodcastPlay() {
  if (!state.podcast || !state.podcast.lines || !state.podcast.lines.length) return;
  if (state.podcastPlaying) { stopPodcast(); return; }
  playPodcastFrom(state.podcastIndex);
}

function restartPodcast() {
  if (!state.podcast || !state.podcast.lines || !state.podcast.lines.length) return;
  stopPodcast();
  state.podcastIndex = 0;
  updatePodcastUI();
  playPodcastFrom(0);
}

async function generatePodcast() {
  const sourceId = Number(($('#podcast-source') && $('#podcast-source').value) || 0);
  if (!sourceId) { toast('اول یک منبع انتخاب کن.', 'err'); return; }
  const btn = $('#podcast-generate-btn');
  const original = btn ? btn.textContent : '';
  if (btn) { btn.disabled = true; btn.innerHTML = '<span class="spinner"></span> در حال ساخت پادکست…'; }
  stopPodcast();
  try {
    const data = await api('/api/generate', {
      method: 'POST',
      body: {
        action: 'podcast',
        source_ids: [sourceId],
        instruction: (($('#podcast-instruction') && $('#podcast-instruction').value) || '').trim(),
      },
    });
    state.podcast = {
      title: data.title || 'پادکست درسی',
      source_title: data.source_title || '',
      source_id: sourceId,
      lines: Array.isArray(data.lines) ? data.lines : [],
      speakers: data.speakers && typeof data.speakers === 'object' ? data.speakers : null,
      history_id: data.history_id || null,
    };
    state.podcastIndex = 0;
    state.podcastPlaying = false;
    state.podcastSavedPath = '';
    savePodcastState();
    loadStudioHistory('podcast');
    openPodcastStage();
    toast('پادکست آماده شد؛ دکمه پخش را بزن.', 'ok');
  } catch (err) {
    toast(err.message, 'err');
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = original; }
  }
}

async function exportPodcast() {
  const p = state.podcast;
  if (!p || !Array.isArray(p.lines) || !p.lines.length) {
    toast('اول یک پادکست بساز یا از تاریخچه انتخاب کن.', 'err');
    return;
  }
  const btn = $('#podcast-export-btn');
  if (btn && btn.disabled) return;
  const original = btn ? btn.textContent : '';
  if (btn) {
    btn.disabled = true;
    btn.innerHTML = '<span class="spinner"></span> در حال ساخت فایل صوتی…';
  }
  try {
    const speakers = podcastSpeakers();
    const data = await api('/api/podcast/export', {
      method: 'POST',
      body: {
        title: p.title || 'پادکست درسی',
        source_title: p.source_title || '',
        lines: p.lines,
        speakers,
      },
    });
    state.podcastSavedPath = data.path || '';
    updatePodcastUI();
    toast(`فایل صوتی ذخیره شد: ${data.filename || 'podcast.mp3'}`, 'ok');
    playSound('success');
  } catch (err) {
    toast(err.message || 'ذخیره فایل صوتی ناموفق بود.', 'err');
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = original;
    }
  }
}

function initPodcastSpeed() {
  try {
    const saved = parseFloat(localStorage.getItem('lecat_podcast_speed') || '1');
    if (Number.isFinite(saved) && saved > 0) state.podcastSpeed = saved;
  } catch (e) { state.podcastSpeed = 1; }
  const sel = $('#podcast-speed');
  if (sel) sel.value = String(state.podcastSpeed || 1);
}

/* ===================== Exam planner ===================== */
function examPlanToSpeech(plan) {
  const data = (plan && plan.plan) || {};
  const days = data.days || [];
  const examDate = formatJalaliDate(plan.exam_date || data.exam_date || '');
  return `برنامه امتحان ${plan.exam_title || data.title || ''}${examDate ? ` (امتحان: ${examDate})` : ''}. ` + days.slice(0, 12).map((d) =>
    `${formatJalaliDate(d.date) || d.date}: ${d.title || ''}. ${(d.tasks || []).join('، ')}`
  ).join('. ');
}

function renderExamPlansList() {
  const box = $('#exam-plans-list');
  const head = $('#exam-plans-head');
  if (!box) return;
  const plans = state.examPlans || [];
  if (head) head.hidden = !plans.length;
  box.innerHTML = plans.map((p) => `<div class="exam-plan-row">
    <span>📅 ${escapeHtml(p.exam_title || 'برنامه امتحان')} — ${escapeHtml(formatJalaliDate(p.exam_date) || faNum(p.exam_date || ''))}${p.source_title ? ` • ${escapeHtml(p.source_title)}` : ''}</span>
    <span class="actions">
      <button class="btn btn-soft btn-sm" type="button" data-exam-action="view" data-exam-id="${p.id}">مشاهده</button>
      <button class="btn btn-danger-soft btn-sm" type="button" data-exam-action="delete" data-exam-id="${p.id}">حذف</button>
    </span>
  </div>`).join('');
}

function renderExamPlan(plan) {
  const box = $('#exam-current');
  if (!box) return;
  if (!plan) {
    box.hidden = true;
    box.innerHTML = '';
    return;
  }
  const p = plan.plan || {};
  const days = p.days || [];
  box.hidden = false;
  box.innerHTML = `<div class="exam-current-head">
      <strong>${escapeHtml(plan.exam_title || p.title || 'برنامه امتحان')}</strong>
      <span class="muted">• تاریخ امتحان: ${escapeHtml(formatJalaliDate(plan.exam_date || p.exam_date || '') || faNum(plan.exam_date || p.exam_date || ''))}${p.days_to_exam != null ? ` • ${faNum(p.days_to_exam)} روز تا امتحان` : ''}</span>
    </div>
    <div id="exam-current-speak" class="modal-speak-slot"></div>
    <div class="exam-plan-days">${days.map((d) => `<div class="exam-day-card">
      <strong>${escapeHtml(formatJalaliDate(d.date) || d.date || '')} — ${escapeHtml(d.title || '')}</strong>
      <ul>${(d.tasks || []).map((t) => `<li>${escapeHtml(t)}</li>`).join('')}</ul>
      ${d.minutes ? `<small class="muted">${faNum(d.minutes)} دقیقه</small>` : ''}
    </div>`).join('')}</div>
    ${(p.tips && p.tips.length) ? `<div class="muted" style="margin-top:10px;line-height:1.9"><strong>نکته‌ها:</strong> ${p.tips.map((t) => escapeHtml(t)).join(' • ')}</div>` : ''}
    <div class="button-row" style="margin-top:12px">
      <button class="btn btn-danger-soft btn-sm" type="button" data-exam-delete-current="${plan.id}">حذف این برنامه</button>
    </div>`;
  const speech = examPlanToSpeech(plan);
  const slot = $('#exam-current-speak');
  if (slot) slot.appendChild(createSpeakButton(() => speech, '🔊 خواندن برنامه'));
  if (autoReadEnabled()) autoSpeakText(speech, { requireAutoRead: true });
}

function showExamPlan(id, silent = false) {
  const found = (state.examPlans || []).find((p) => p.id === id);
  if (!found) return;
  state.currentExamPlan = found;
  renderExamPlan(found);
  if (!silent) {
    const box = $('#exam-current');
    if (box) box.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }
}

async function loadExamPlans() {
  try {
    const data = await api('/api/exam-plans');
    state.examPlans = data.plans || [];
    renderExamPlansList();
    if (!state.currentExamPlan && state.examPlans.length) {
      state.currentExamPlan = state.examPlans[0];
      renderExamPlan(state.currentExamPlan);
    }
  } catch (err) { /* non-fatal */ }
}

async function generateExamPlan() {
  const title = (($('#exam-title-input') && $('#exam-title-input').value) || '').trim();
  const jd = Number(($('#exam-date-day') && $('#exam-date-day').value) || 0);
  const jm = Number(($('#exam-date-month') && $('#exam-date-month').value) || 0);
  const jy = Number(($('#exam-date-year') && $('#exam-date-year').value) || 0);
  const sourceId = Number(($('#exam-source') && $('#exam-source').value) || 0);
  const minutes = Math.max(10, Math.min(720, Math.round(Number(($('#exam-minutes') && $('#exam-minutes').value) || 60)) || 60));
  if (!jy || !jm || !jd) { toast('تاریخ امتحان را انتخاب کن (روز، ماه و سال).', 'err'); return; }
  let greg;
  try {
    greg = jalaliToGregorian(jy, jm, jd);
    const back = gregorianToJalali(greg.gy, greg.gm, greg.gd);
    if (back.jy !== jy || back.jm !== jm || back.jd !== jd) throw new Error('invalid');
  } catch (e) {
    toast('تاریخ انتخاب‌شده در تقویم شمسی معتبر نیست.', 'err');
    return;
  }
  const todayJ = jalaliTodayParts();
  const beforeToday = jy < todayJ.jy
    || (jy === todayJ.jy && (jm < todayJ.jm || (jm === todayJ.jm && jd < todayJ.jd)));
  if (beforeToday) { toast('تاریخ امتحان نمی‌تواند قبل از امروز باشد.', 'err'); return; }
  const examDate = `${greg.gy}-${_pad2(greg.gm)}-${_pad2(greg.gd)}`;
  if (!sourceId) { toast('اول یک منبع انتخاب کن.', 'err'); return; }
  const btn = $('#exam-generate-btn');
  const original = btn.textContent;
  btn.disabled = true;
  btn.innerHTML = '<span class="spinner"></span> در حال ساخت برنامه…';
  try {
    const data = await api('/api/generate', {
      method: 'POST',
      body: {
        action: 'exam_plan',
        source_ids: [sourceId],
        exam_title: title,
        exam_date: examDate,
        daily_minutes: minutes,
        instruction: (($('#exam-instruction') && $('#exam-instruction').value) || '').trim(),
      },
    });
    state.currentExamPlan = data.plan;
    state.examPlans = [data.plan, ...(state.examPlans || []).filter((p) => p.id !== data.plan.id)];
    renderExamPlansList();
    renderExamPlan(data.plan);
    toast('برنامه امتحان ساخته و ذخیره شد.', 'ok');
  } catch (err) {
    toast(err.message, 'err');
  } finally {
    btn.disabled = false;
    btn.textContent = original;
  }
}

async function deleteExamPlan(id) {
  const ok = await confirmDialog('حذف برنامه امتحان', 'این برنامه مطالعاتی حذف شود؟', 'حذف کن');
  if (!ok) return;
  try {
    await api(`/api/exam-plans/${id}`, { method: 'DELETE' });
    state.examPlans = (state.examPlans || []).filter((p) => p.id !== id);
    if (state.currentExamPlan && state.currentExamPlan.id === id) {
      state.currentExamPlan = state.examPlans[0] || null;
      renderExamPlan(state.currentExamPlan);
    }
    renderExamPlansList();
    toast('برنامه حذف شد.', 'ok');
  } catch (err) {
    toast(err.message, 'err');
  }
}

/* ===================== Welcome, name & daily greeting ===================== */
const WHATS_NEW_NOTES = {
  '1.3.2': [
    'ظاهر جدید Arc Obsidian Black با شیشه‌ی مات، برف معلق و آدم‌برفی در همه‌ی بخش‌ها',
    'تم روشن هم با همان ظاهر شیشه‌ای و طلایی هماهنگ شد',
    'جمع شدن تدریجی برف با گذر زمان و انیمیشن‌های روان‌تر بخش‌ها',
    'آدم‌برفی کوچک ثابت روی کادر پیام با چشم‌هایی که دنبال موس می‌گردند',
    'خراب شدن آدم‌برفی‌ها با برخورد موس و جمع کردن گلوله‌ی برفی با نگه داشتن کلیک چپ',
    'خاموش کردن تم زمستانی همه‌ی برف‌ها و آدم‌برفی را پنهان می‌کند',
    'گربه‌ی وسط صفحه در حالت زمستانی لباس و کلاه زمستانی می‌پوشد',
    'رفع باگ‌های برف و آدم‌برفی و مرتب شدن ظاهر دکمه‌ها، فیلدها و منوها',
    'افزایش حجم مجاز آپلود منبع به ۲۰۰ مگابایت',
    'باز کردن پیش‌نمایش منبع دیگر متن را خودکار نمی‌خواند',
    'نادیده گرفتن محتوای تبلیغاتی و اسپانسری در پاسخ‌های گفتگو',
    'تشخیص گفتار آفلاین ویس چت با موتور دقیق‌تر TinyASR و مدل فارسی سبک‌تر (مدل قدیمی Vosk خودکار پاک می‌شود)',
    'مجوز پروژه به GPL-3.0 به‌روز شد',
  ],
  '1.3.1': [
    'رفع نمایش دوباره پنجره تغییرات نسخه هنگام باز کردن نسخه قبلی بعد از انتشار آپدیت',
  ],
  '1.3.0': [
    'OCR خودکار و آفلاین جزوه‌های اسکن‌شده با مدل Ketab OCR؛ بدون نیاز به کلید و اینترنت',
    'اعلام صفحات ناخوانا یا مشکوک و امکان OCR دوباره با Gemini به‌عنوان جایگزین',
    'رفع پرش اسکرول توضیحات آپدیت هنگام دانلود',
    'درخواست امن میکروفون در ویس چت و راهنمای فعال‌سازی دوباره دسترسی',
    'رفع بریده‌شدن افکت‌های صوتی بالای گربه در ویس چت و حذف انتخاب منبع هنگام تغییر بخش',
    'بخش کامل مجوزها و اعتبارها داخل برنامه',
  ],
  '1.2.0': [
    'ویس چت آزمایشی با تشخیص گفتار آفلاین فارسی (Vosk) و پاسخ صوتی طبیعی',
    'نشانگرهای موس اختصاصی Kitty و KleinCat با پشتیبانی در منوهای کشویی',
    'تم زمستانی تعاملی با بارش برف، گلوله برفی و ساخت آدم‌برفی',
    'بهینه‌سازی مصرف رم و بارگذاری تنبل مدل تشخیص گفتار',
    'امنیت بیشتر سرور محلی و بررسی سلامت آپدیت با SHA-256',
    'بهبود رابط کاربری ویس چت، تنظیمات و کادر پیام',
  ],
  '1.1.1': [
    'نصب آپدیت از داخل برنامه با دکمه «نصب آپدیت»',
    'پاک شدن خودکار فایل دانلودی آپدیت بعد از نصب',
    'نمایش خوانا و راست‌به‌چپ توضیحات Release در پنجره آپدیت',
  ],
  '1.1.0': [
    'آزمون‌های ترکیبی و حالت «از خودم بپرس» با تصحیح هوشمند',
    'استناد به منابع در پاسخ‌های گفتگو',
    'پادکست درسی دو نفره با تاریخچه، خروجی MP3 و پخش شبیه گفتگو',
    'دفترچه یادداشت با جستجو، برچسب و اتصال به منبع',
    'نام شما در گفتگو، خوش‌آمد روزانه و تنظیمات',
    'بهبود اتصال Ollama و پخش صدا',
  ],
};

function markVersionSeen(version) {
  if (state.settings) state.settings.last_seen_version = version;
  api('/api/settings', { method: 'POST', body: { last_seen_version: version } })
    .then((data) => { if (data.settings) state.settings = data.settings; })
    .catch(() => {});
}

function maybeShowDailyGreeting() {
  const s = state.settings;
  if (!s || !s.welcome_ack) return;
  if (s.daily_greeting_enabled === false) return;
  const today = localTodayISO();
  if (s.daily_greeting_date === today) return;
  setTimeout(() => openWelcomeModal('daily'), 450);
}

function openWhatsNewModal(version) {
  const notes = WHATS_NEW_NOTES[version] || ['نسخه جدید LeCat نصب شد؛ بهبودها و رفع خطاهای این نسخه فعال شد.'];
  markVersionSeen(version);
  const items = notes.map((note) => `<li>${escapeHtml(note)}</li>`).join('');
  const body = `<div class="welcome-body whats-new-body">
      <img src="/assets/logo-256.png" alt="LeCat">
      <h3>تغییرات نسخه ${escapeHtml(version)} 🎉</h3>
      <p>این نسخه چیزهای جدیدی دارد؛ یک نگاه کوتاه به تغییراتش بینداز:</p>
      <ul class="whats-new-list">${items}</ul>
    </div>`;
  openModal(`تغییرات نسخه ${version}`, body, [
    { label: 'فهمیدم، بریم!', cls: 'btn-primary', id: 'whats-new-close-btn', onClick: closeModal },
  ], {
    wide: true,
    onClose: () => { setTimeout(() => maybeShowDailyGreeting(), 250); },
  });
}

function openLicensesModal() {
  const body = `<div class="licenses-box" dir="rtl">
    <p class="muted">فهرست کامل مجوزها و اعتبارهای نرم‌افزارها، مدل‌ها و فونت‌های استفاده‌شده در LeCat. متن کامل لایسنس هر پروژه در مخزن آن در دسترس است.</p>
    <h4>خود برنامه و رابط کاربری</h4>
    <ul class="licenses-list">
      <li><strong>LeCat</strong> (کد برنامه) — مجوز GPL-3.0 — سازنده: edi-cu</li>
      <li><strong>فونت Vazirmatn</strong> — مجوز SIL Open Font License 1.1 (OFL) — صابر راستی‌کردار</li>
      <li><strong>ONNX Runtime Web</strong> — مجوز MIT — Microsoft</li>
      <li><strong>pywebview</strong> — مجوز BSD-3-Clause — Roman Matějka و همکاران؛ <strong>pythonnet</strong> — MIT؛ <strong>Microsoft Edge WebView2 SDK</strong> — لایسنس Microsoft</li>
    </ul>
    <h4>هوش مصنوعی محلی و صوتی</h4>
    <ul class="licenses-list">
      <li><strong>Ketab OCR</strong> (خواننده v10 و تشخیص‌دهنده خطوط) — مجوز Apache-2.0 — Nima Akbarzadeh / iw4p؛ مدل تشخیص خطوط بر پایه PaddleOCR PP-OCRv5 (Apache-2.0)</li>
      <li><strong>مدل صدای آفلاین tiny-ava v2</strong> — مجوز مدل CC BY 4.0 — Mehdi Allahyari / OncillaAI (مدل همراه برنامه نیست و در صورت درخواست از تنظیمات دانلود می‌شود)</li>
      <li><strong>TinyASR</strong> — مجوز GPL-3.0 — dkaraush / Telegram Messenger؛ مدل فارسی fa.tzf — GPL-3.0 (در صورت درخواست از تنظیمات دانلود می‌شود)</li>
      <li><strong>edge-tts</strong> — مجوز LGPL-3.0 — rany2 و همکاران؛ صداهای Edge-TTS سرویس مایکروسافت هستند</li>
    </ul>
    <h4>پردازش فایل، خروجی و کتابخانه‌های جانبی</h4>
    <ul class="licenses-list">
      <li><strong>PyMuPDF (MuPDF)</strong> — مجوز AGPL-3.0 یا لایسنس تجاری Artifex — برای خواندن و رندر PDF</li>
      <li><strong>pypdf</strong> — BSD-3-Clause (در صورت نبود PyMuPDF)</li>
      <li><strong>python-docx</strong> — MIT؛ <strong>python-pptx</strong> — MIT</li>
      <li><strong>genanki</strong> — MIT</li>
      <li><strong>Pillow</strong> — MIT-CMU (HPND)</li>
    </ul>
    <h4>سرویس‌های آنلاین اختیاری</h4>
    <p class="muted">گفتگو، خلاصه، فلش‌کارت، آزمون، پادکست و OCR جایگزین با Gemini (یا هر سرویس‌دهنده‌ای که خودت وصل می‌کنی) انجام می‌شود؛ این سرویس‌ها بخشی از LeCat نیستند و قوانین و شرایط خودشان را دارند.</p>
    <p class="muted">متن مجوز فونت Vazirmatn در فایل <span class="ltr">web/assets/fonts/OFL.txt</span> و مجوز مدل‌های Ketab OCR در فایل <span class="ltr">web/ketab/LICENSE</span> همراه برنامه قرار دارد.</p>
  </div>`;
  openModal('مجوزها و اعتبارهای LeCat', body, [{ label: 'بستن', cls: 'btn-ghost', onClick: closeModal }], { wide: true });
}

function openWelcomeModal(kind) {
  const isWelcome = kind === 'welcome';
  const hour = iranDateParts().hour;
  const greet = hour < 12 ? 'صبح بخیر' : (hour < 17 ? 'وقت بخیر' : 'شب بخیر');
  const rawName = getUserName('');
  const name = rawName || 'دوست من';
  const title = isWelcome ? 'به LeCat خوش آمدی! 🐾' : `${greet}${rawName ? `، ${rawName}` : ''}! 👋`;
  const voiceText = isWelcome
    ? 'سلام! خوشحالم که LeCat را برای همراهی درس و مطالعه‌ات انتخاب کردی. اول اسمت را بنویس تا از این به بعد با همون صدات کنم. بزن بریم!'
    : `سلام ${name}! امروز را با یک قدم کوچک یادگیری شروع کنیم؟ من آماده‌ام؛ بزن بریم!`;
  const body = isWelcome
    ? `<div class="welcome-body">
        <img src="/assets/logo-256.png" alt="LeCat">
        <h3>خوشحالم که LeCat را انتخاب کردی!</h3>
        <p>من همراه مطالعه‌ی تو هستم تا کتاب‌ها و جزوه‌هایت را به گفتگو، خلاصه، فلش‌کارت، آزمون و پاورپوینت تبدیل کنم.</p>
        <div class="welcome-name-field">
          <label for="welcome-name-input">اسمت را بنویس تا از این به بعد با همون صدات کنم:</label>
          <input id="welcome-name-input" class="input" maxlength="40" placeholder="مثلاً: مبین" autocomplete="off">
        </div>
        <p>بیا با هم یادگیری را ساده‌تر، منظم‌تر و شیرین‌تر کنیم. 🐾</p>
        <ul><li>گفتگوی تدریسی</li><li>خلاصه و ترجمه</li><li>فلش‌کارت</li><li>آزمون</li><li>پاورپوینت</li></ul>
      </div>`
    : `<div class="welcome-body">
        <img src="/assets/logo-256.png" alt="LeCat">
        <h3>${escapeHtml(greet)}${rawName ? `، ${escapeHtml(rawName)}` : ''}!</h3>
        <p>${rawName ? `${escapeHtml(rawName)} جان، ` : ''}امروز را با یادگیری شروع کنیم؟</p>
        <p>حتی چند دقیقه مطالعه هم تو را به هدفت نزدیک‌تر می‌کند. من آماده‌ام! 🐾</p>
      </div>`;
  openModal(title, body, [
    {
      label: isWelcome ? 'بزن بریم!' : 'بریم!',
      cls: 'btn-primary',
      id: isWelcome ? 'welcome-start-btn' : 'daily-start-btn',
      onClick: async () => {
        if (isWelcome) {
          const input = $('#welcome-name-input');
          const nameValue = input ? input.value.replace(/\s+/g, ' ').trim() : '';
          if (!nameValue) {
            toast('لطفاً اول اسمت را بنویس.', 'err');
            if (input) { try { input.focus(); } catch (e) { /* ignore */ } }
            return;
          }
          try {
            const version = String(updateCurrentVersion() || '').trim();
            const data = await api('/api/settings', {
              method: 'POST',
              body: { welcome_ack: true, user_name: nameValue.slice(0, 40), last_seen_version: version },
            });
            if (data.settings) state.settings = data.settings;
          } catch (e) { /* ignore */ }
          closeModal();
          applySettingsUI();
        } else {
          try {
            const data = await api('/api/settings', { method: 'POST', body: { daily_greeting_date: localTodayISO() } });
            if (data.settings) state.settings = data.settings;
          } catch (e) { /* ignore */ }
          closeModal();
        }
      },
    },
  ], {
    onOpen: () => {
      if (isWelcome) {
        setTimeout(() => {
          const el = $('#welcome-name-input');
          if (el) { try { el.focus(); } catch (e) { /* ignore */ } }
        }, 120);
      }
      autoSpeakText(voiceText, { silent: true, delay: 350 });
    },
  });
}

async function maybeShowStartupModals() {
  const s = state.settings;
  if (!s) return;
  const version = String(updateCurrentVersion() || '').trim();
  if (!s.welcome_ack) {
    setTimeout(() => openWelcomeModal('welcome'), 350);
    return;
  }
  const seen = String(s.last_seen_version || '').trim();
  if (version && (!seen || compareVersions(version, seen) > 0)) {
    setTimeout(() => openWhatsNewModal(version), 400);
    return;
  }
  maybeShowDailyGreeting();
}

/* ===================== In-app updates ===================== */
function stopUpdatePolling() {
  if (state.updatePollTimer) {
    clearInterval(state.updatePollTimer);
    state.updatePollTimer = null;
  }
}

function compareVersions(a, b) {
  // Returns 1 if a is newer than b, -1 if older, 0 if equal.
  const parts = (value) => String(value || '').trim().toLowerCase().replace(/^v/, '')
    .split(/[^0-9]+/).filter((x) => x !== '').map(Number);
  const pa = parts(a), pb = parts(b);
  const len = Math.max(pa.length, pb.length, 3);
  for (let i = 0; i < len; i += 1) {
    const x = pa[i] || 0, y = pb[i] || 0;
    if (x !== y) return x > y ? 1 : -1;
  }
  return 0;
}

function updateCurrentVersion() {
  return (state.settings && state.settings.version) || '1.3.2';
}

function renderUpdateAll() {
  // Update polling re-renders these containers every 700 ms; keep the changelog
  // scroll position so the user can read it while the download runs.
  const scrollState = [];
  ['#update-modal-body', '#settings-update-body'].forEach((sel) => {
    const root = $(sel);
    if (!root) return;
    root.querySelectorAll('.update-notes').forEach((el, index) => {
      scrollState.push({ sel, index, top: el.scrollTop, left: el.scrollLeft });
    });
  });
  const html = renderUpdateHTML();
  const modalBody = $('#update-modal-body');
  if (modalBody) modalBody.innerHTML = html;
  const settingsBody = $('#settings-update-body');
  if (settingsBody) settingsBody.innerHTML = html;
  scrollState.forEach((item) => {
    const root = $(item.sel);
    if (!root) return;
    const notes = root.querySelectorAll('.update-notes');
    const el = notes[item.index];
    if (el) { el.scrollTop = item.top; el.scrollLeft = item.left; }
  });
}

function cleanReleaseNotes(raw) {
  let s = String(raw || '').replace(/\r\n/g, '\n');
  s = s.replace(/<br\s*\/?>/gi, '\n');
  s = s.replace(/<li[^>]*>/gi, '\n- ');
  s = s.replace(/<\/(p|div|li|h[1-6])>/gi, '\n');
  s = s.replace(/<[^>]+>/g, '');
  s = s.replace(/&rlm;|&lrm;/gi, '').replace(/&nbsp;/gi, ' ');
  s = s.replace(/&amp;/gi, '&').replace(/&lt;/gi, '<').replace(/&gt;/gi, '>')
    .replace(/&quot;/gi, '"').replace(/&#39;/gi, "'");
  s = s.replace(/\n{3,}/g, '\n\n').trim();
  return s;
}

function renderUpdateHTML() {
  const info = state.updateInfo;
  const st = state.updateStatus || {};
  const downloading = st.state === 'downloading';
  let html = '<div class="update-box">';
  html += `<div>نسخه فعلی: <strong>v${escapeHtml(updateCurrentVersion())}</strong>`;
  if (info && info.latest_version) {
    html += ` <span class="muted">• آخرین نسخه منتشرشده: <strong>v${escapeHtml(info.latest_version)}</strong></span>`;
  }
  html += '</div>';
  if (!info) {
    html += '<div class="muted">برای بررسی نسخه جدید روی «بررسی آپدیت» بزن.</div>';
  } else if (info.error && !info.update_available) {
    html += `<div class="muted">${escapeHtml(info.error)}</div>`;
  } else if (!info.update_available) {
    html += '<div class="muted">برنامه به‌روز است؛ نسخه جدیدی موجود نیست.</div>';
  } else {
    html += `<div><strong>نسخه ${escapeHtml(info.latest_version)} در دسترس است.</strong>${info.release_name ? ` — ${escapeHtml(info.release_name)}` : ''}</div>`;
    if (info.recommended_asset) {
      html += `<div class="muted">فایل پیشنهادی: ${escapeHtml(info.recommended_asset.name)}${info.recommended_asset.size ? ` (${formatBytes(info.recommended_asset.size)})` : ''}</div>`;
    }
  }
  const installing = st.state === 'installing';
  const finished = st.state === 'done' && !!st.path;
  const installerPath = /\.(exe|msi)$/i.test(String(st.path || ''));
  html += '<div class="update-actions-row">';
  html += `<button class="btn btn-soft btn-sm" data-upd-action="check" type="button"${installing ? ' disabled' : ''}>${info ? 'بررسی مجدد' : 'بررسی آپدیت'}</button>`;
  if (info && info.update_available && info.recommended_asset && !installing) {
    if (!downloading && !finished) html += '<button class="btn btn-primary btn-sm" data-upd-action="download" type="button">دانلود آپدیت</button>';
    html += '<button class="btn btn-ghost btn-sm" data-upd-action="release" type="button">صفحه دانلود نسخه جدید</button>';
  }
  if (downloading) html += '<button class="btn btn-ghost btn-sm" data-upd-action="cancel" type="button">لغو دانلود</button>';
  if (finished) {
    if (installerPath) html += '<button class="btn btn-primary btn-sm" data-upd-action="install" type="button">نصب آپدیت</button>';
    html += '<button class="btn btn-soft btn-sm" data-upd-action="folder" type="button">نمایش پوشه فایل</button>';
  }
  html += '</div>';
  if (downloading || st.state === 'done' || st.state === 'error' || installing) {
    const pct = Math.round(Number(st.percent) || 0);
    if (downloading || st.state === 'done') {
      html += `<div class="tts-progress"><span style="width:${Math.max(0, Math.min(100, pct))}%"></span></div>`;
    }
    if (downloading) {
      html += `<div class="muted">در حال دانلود: ${faNum(pct)}٪ — ${formatBytes(st.downloaded_bytes || 0)} از ${formatBytes(st.total_bytes || 0)}${st.speed_bps ? ` • ${formatBytes(st.speed_bps)}/ثانیه` : ''}</div>`;
    } else if (installing) {
      html += '<div class="muted">در حال نصب آپدیت؛ برنامه بسته و دوباره باز می‌شود…</div>';
    } else if (st.state === 'done') {
      html += installerPath
        ? '<div class="muted">دانلود کامل شد. برای نصب روی «نصب آپدیت» بزن؛ فایل دانلودی بعد از نصب خودکار پاک می‌شود.</div>'
        : '<div class="muted">دانلود کامل شد، اما این فایل نصبی نیست (ZIP). برای نصب خودکار، نسخه‌ای را دانلود کن که فایل Setup دارد.</div>';
    } else if (st.state === 'error') {
      html += `<div class="tts-offline-error">دانلود ناموفق بود: ${escapeHtml(st.error || '')}</div>`;
    }
  }
  if (info && info.release_notes && info.update_available) {
    const notesHtml = renderMarkdown(cleanReleaseNotes(info.release_notes));
    html += `<div class="update-notes md" dir="rtl">${notesHtml}</div>`;
  }
  html += '</div>';
  return html;
}

async function loadUpdateStatus() {
  try {
    const data = await api('/api/update/status');
    state.updateStatus = data.status || {};
    renderUpdateAll();
    if (state.updateStatus.state === 'downloading') startUpdatePolling();
  } catch (e) { /* ignore */ }
}

function startUpdatePolling() {
  if (state.updatePollTimer) return;
  state.updatePollTimer = setInterval(async () => {
    try {
      const data = await api('/api/update/status');
      const st = data.status || {};
      state.updateStatus = st;
      renderUpdateAll();
      if (st.state === 'done') {
        stopUpdatePolling();
        toast('دانلود آپدیت کامل شد. برای نصب روی «نصب آپدیت» بزن.', 'ok');
      } else if (st.state === 'error') {
        stopUpdatePolling();
        toast(`دانلود آپدیت ناموفق بود: ${st.error || 'خطای نامشخص'}`, 'err');
      } else if (st.state === 'idle') {
        stopUpdatePolling();
      }
    } catch (e) { /* keep polling */ }
  }, 700);
}

async function startUpdateDownload(asset) {
  if (!asset || !asset.download_url) return;
  try {
    const data = await api('/api/update/download', { method: 'POST', body: {} });
    state.updateStatus = data.status || {};
    renderUpdateAll();
    startUpdatePolling();
    toast('دانلود آپدیت شروع شد.');
  } catch (err) {
    toast(err.message, 'err');
  }
}

async function handleUpdateAction(action) {
  if (action === 'check') {
    renderUpdateAll();
    await checkForUpdates(true, { render: true, manual: true });
  } else if (action === 'download') {
    const info = state.updateInfo;
    if (info && info.recommended_asset) await startUpdateDownload(info.recommended_asset);
  } else if (action === 'release') {
    const url = (state.updateInfo && state.updateInfo.release_url) || '';
    if (!url) return;
    try { await api('/api/open-url', { method: 'POST', body: { url } }); } catch (err) { toast(err.message, 'err'); }
  } else if (action === 'cancel') {
    try {
      const data = await api('/api/update/cancel', { method: 'POST', body: {} });
      stopUpdatePolling();
      state.updateStatus = data.status || {};
      renderUpdateAll();
    } catch (err) { toast(err.message, 'err'); }
  } else if (action === 'install') {
    const st = state.updateStatus || {};
    if (!st.path) { toast('فایل آپدیت پیدا نشد.', 'err'); return; }
    if (!/\.(exe|msi)$/i.test(String(st.path))) {
      toast('این فایل نصبی نیست؛ لطفاً فایل Setup نسخه جدید را دانلود کن.', 'err');
      return;
    }
    try {
      await api('/api/update/install', { method: 'POST', body: { path: st.path } });
      state.updateStatus = { ...st, state: 'installing' };
      renderUpdateAll();
      toast('نصب آپدیت شروع شد؛ برنامه بسته و دوباره باز می‌شود.', 'ok');
    } catch (err) {
      toast(err.message, 'err');
    }
  } else if (action === 'folder') {
    try { await api('/api/update/open-folder', { method: 'POST', body: {} }); } catch (err) { toast(err.message, 'err'); }
  }
}

async function checkForUpdates(manual = false, opts = {}) {
  try {
    const force = manual || opts.force || opts.manual;
    const data = await api('/api/update/check' + (force ? '?force=1' : ''));
    const info = data.update || {};
    state.updateInfo = info;
    if (manual || opts.manual) {
      if (info.update_available) toast(`نسخه جدید ${info.latest_version} در دسترس است.`, 'ok');
      else if (info.error && !info.no_release) toast(info.error, 'err');
      else if (info.no_release) toast('هنوز نسخه جدیدی منتشر نشده است.');
      else toast('برنامه به‌روز است؛ نسخه جدیدی موجود نیست.', 'ok');
    }
    if (opts.render || opts.manual || manual) renderUpdateAll();
    if (info.update_available && opts.auto) {
      const ver = info.latest_version || '';
      if (state.updateDismissed !== ver && state.updateAutoOpened !== ver) {
        state.updateAutoOpened = ver;
        toast(`نسخه جدید LeCat (${ver}) در دسترس است.`, 'ok');
        const openWhenFree = () => {
          if ($('#modal-backdrop').hidden) {
            openUpdateModal(false);
            return true;
          }
          return false;
        };
        if (!openWhenFree()) {
          let tries = 0;
          const timer = setInterval(() => {
            tries += 1;
            if ($('#modal-backdrop').hidden) {
              clearInterval(timer);
              openUpdateModal(false);
            } else if (tries > 360) {
              clearInterval(timer);
            }
          }, 500);
        }
      }
    }
    return info;
  } catch (err) {
    if (manual) toast(err.message || 'بررسی آپدیت ناموفق بود.', 'err');
    if (opts.render) renderUpdateAll();
    return null;
  }
}

async function openUpdateModal(manual = false) {
  openModal('آپدیت برنامه LeCat', '<div id="update-modal-body"><div class="muted"><span class="spinner"></span> در حال بررسی آپدیت…</div></div>', [
    {
      label: 'بستن',
      cls: 'btn-ghost',
      onClick: () => {
        if (state.updateInfo && state.updateInfo.latest_version) state.updateDismissed = state.updateInfo.latest_version;
        closeModal();
      },
    },
  ]);
  await loadUpdateStatus();
  if (manual || !state.updateInfo) await checkForUpdates(true, { render: true });
  else renderUpdateAll();
}

function startUpdateAutoCheck() {
  // Silent check on every app launch (forced so a cached result never hides a new release).
  checkForUpdates(false, { auto: true, force: true, render: true });
  setInterval(() => { checkForUpdates(false, { auto: true, force: true, render: true }); }, 6 * 60 * 60 * 1000);
}

/* ===================== Flashcard due help ===================== */
function openDueHelpModal() {
  const html = `<div class="due-help">
    <p><strong>کارت سررسید یعنی چه؟</strong> هر فلش‌کارت یک «تاریخ مرور بعدی» دارد. وقتی زمان آن برسد، کارت <strong>سررسید</strong> شده و در بخش «سررسید امروز» شمرده می‌شود. تا وقتی زمان کارت نرسیده باشد، در این عدد حساب نمی‌شود.</p>
    <h4>بعد از هر مرور، کارت کِی دوباره می‌آید؟</h4>
    <table>
      <thead><tr><th>پاسخ تو</th><th>زمان مرور بعدی</th></tr></thead>
      <tbody>
        <tr><td>بلد نبودم</td><td>۱۰ دقیقه دیگر (همان جلسه دوباره می‌آید)</td></tr>
        <tr><td>سخت بود</td><td>حداقل ۱ روز دیگر؛ فاصله‌ها آرام‌آرام بیشتر می‌شوند</td></tr>
        <tr><td>خوب بود</td><td>۱ روز، بعد ۳ روز، بعد با ضریب آسانی (پیش‌فرض ۲.۵ برابر) بیشتر می‌شود</td></tr>
        <tr><td>راحت بود</td><td>فاصله بلندتر؛ حدود ۲ روز در اولین مرور و بعد ضریب آسانی × ۱.۳</td></tr>
      </tbody>
    </table>
    <h4>چند نکته مهم</h4>
    <ul>
      <li><strong>سررسید امروز:</strong> فقط کارت‌هایی که <em>همین الان</em> وقت مرورشان است. اگر کارتی ساعت ۲۱ امشب موعدش باشد، تا ساعت ۲۱ جزو سررسید حساب نمی‌شود.</li>
      <li><strong>عقب‌افتاده:</strong> کارت‌هایی که موعدشان گذشته هم در «سررسید امروز» می‌آیند تا مرور شوند.</li>
      <li><strong>مرورشده:</strong> تعداد کارت‌هایی که امروز مرور کرده‌ای؛ هدف روزانه از تعداد کارت‌های سررسید جدا است.</li>
      <li><strong>وقتی کارت سررسید نداری:</strong> نوتیف یادآور نمی‌آید؛ اما اگر خودت «شروع مرور» را بزنی، حالت تمرین روی همه کارت‌ها شروع می‌شود.</li>
      <li>برای مرور گروهی، از کادر «کارت‌های من» گروه‌ها را انتخاب کن و «مرور انتخاب‌شده‌ها» را بزن.</li>
    </ul>
  </div>`;
  openModal('راهنمای سررسید و مرور فاصله‌دار', html, [
    { label: 'فهمیدم', cls: 'btn-primary', onClick: closeModal },
  ], { wide: false });
}

/* ===================== Global UI sounds ===================== */
function bindGlobalUiSounds() {
  document.addEventListener('click', (ev) => {
    const raw = ev.target;
    const target = raw && raw.closest
      ? raw.closest('button, .nav-item, .view-tab, .provider-tab, .subtab, .chip-btn, .history-row.clickable, .search-item, .format-card, [role="tab"], a[href]')
      : null;
    if (!target) return;
    if (target.disabled || target.getAttribute('aria-disabled') === 'true') return;
    if (target.closest('[data-no-sound]')) return;
    if (target.classList.contains('history-toggle')) return;
    const explicit = target.dataset.sound;
    if (explicit === 'none') return;
    if (explicit) { playSound(explicit); return; }
    if (target.classList.contains('nav-item')) playSound('nav');
    else if (target.matches('.view-tab, .provider-tab, .subtab, [role="tab"]')) playSound('tab');
    else if (target.id === 'modal-close-btn') playSound('close');
    else playSound('click');
  }, true);
  document.addEventListener('change', (ev) => {
    const el = ev.target;
    if (!el || !el.matches) return;
    if (el.id === 'sound-effects-enabled') return;
    if (el.matches('select')) playSound('select');
    else if (el.matches('input[type="checkbox"], input[type="radio"]')) {
      playSound(el.checked ? 'toggle' : 'toggle_off');
    }
  }, true);
}

/* ===================== Event binding ===================== */
function bindEvents() {
  // Navigation
  $('#main-nav').addEventListener('click', (ev) => {
    const btn = ev.target.closest('.nav-item');
    if (btn) switchView(btn.dataset.view);
  });
  // Topbar tools
  $('#search-btn').addEventListener('click', openSearchModal);
  $('#pomodoro-btn').addEventListener('click', openPomodoroModal);
  $('#due-banner-review').addEventListener('click', startDueReview);
  $('#due-banner-dismiss').addEventListener('click', () => {
    state.dueBannerDismissed = true;
    renderDueBanner(state.plan);
  });
  $('#font-size-select').addEventListener('change', changeFontSize);
  const saveUserNameBtn = $('#save-user-name-btn');
  if (saveUserNameBtn) saveUserNameBtn.addEventListener('click', saveUserName);
  const userNameInput = $('#user-name-input');
  if (userNameInput) {
    userNameInput.addEventListener('keydown', (ev) => {
      if (ev.key === 'Enter') {
        ev.preventDefault();
        saveUserName();
      }
    });
  }
  $('#tts-engine-select').addEventListener('change', changeTtsEngine);
  $('#tts-voice-select').addEventListener('change', changeTtsVoice);
  $('#tinyava-download-btn').addEventListener('click', startTinyAvaDownload);
  $('#tinyava-cancel-btn').addEventListener('click', cancelTinyAvaDownload);
  $('#tinyava-delete-btn').addEventListener('click', deleteTinyAvaModel);
  const voiceSttDownloadBtn = $('#voice-stt-download-btn');
  if (voiceSttDownloadBtn) voiceSttDownloadBtn.addEventListener('click', startVoiceSttDownload);
  const voiceSttCancelBtn = $('#voice-stt-cancel-btn');
  if (voiceSttCancelBtn) voiceSttCancelBtn.addEventListener('click', cancelVoiceSttDownload);
  const voiceSttDeleteBtn = $('#voice-stt-delete-btn');
  if (voiceSttDeleteBtn) voiceSttDeleteBtn.addEventListener('click', deleteVoiceSttModel);
  $('#sound-effects-enabled').addEventListener('change', changeSoundEffects);
  const cursorPackSelect = $('#cursor-pack-select');
  if (cursorPackSelect) {
    cursorPackSelect.addEventListener('change', async () => {
      const pack = cursorPackSelect.value;
      if (window.LeCatCursor) window.LeCatCursor.setPack(pack);
      try {
        const data = await api('/api/settings', { method: 'POST', body: { cursor_pack: pack } });
        if (data && data.settings) state.settings = data.settings;
      } catch (err) {
        toast(err.message || 'ذخیره نشانگر موس ناموفق بود.', 'err');
        return;
      }
      toast(pack === 'off' ? 'نشانگر پیش‌فرض سیستم فعال شد.' : 'نشانگر موس تغییر کرد.', 'ok');
    });
  }
  $$('.provider-tab').forEach((btn) => btn.addEventListener('click', () => switchProviderTab(btn.dataset.providerTab)));
  $('#fetch-models-btn').addEventListener('click', () => fetchAvailableModels(false).catch(() => {}));
  $('#fetch-ollama-models-btn').addEventListener('click', () => fetchOllamaModels(false).catch(() => {}));
  const providerSelectEl = $('#provider-select');
  if (providerSelectEl) providerSelectEl.addEventListener('change', changeProvider);
  const clearGammaBtnEl = $('#clear-gamma-key-btn');
  if (clearGammaBtnEl) clearGammaBtnEl.addEventListener('click', async () => {
    try {
      await api('/api/settings', { method: 'POST', body: { clear_gamma_key: true } });
      await loadSettings();
      toast('کلید API گاما پاک شد.', 'ok');
    } catch (err) { toast(err.message, 'err'); }
  });
  const toggleGammaKeyBtn = $('#toggle-gamma-key-btn');
  if (toggleGammaKeyBtn) toggleGammaKeyBtn.addEventListener('click', async () => {
    const input = $('#gamma-settings-key-input');
    const btn = $('#toggle-gamma-key-btn');
    if (!input || !btn) return;
    if (input.type === 'password') {
      if (!input.value.trim()) {
        try {
          const data = await api('/api/settings/reveal-key?field=gamma');
          if (!data.api_key) {
            toast('هنوز کلید API گاما ذخیره نشده است.', 'err');
            return;
          }
          input.value = data.api_key;
          input.dataset.revealed = '1';
        } catch (err) {
          toast(err.message, 'err');
          return;
        }
      }
      input.type = 'text';
      btn.textContent = 'پنهان';
    } else {
      input.type = 'password';
      btn.textContent = 'نمایش';
      if (input.dataset.revealed === '1') {
        input.value = '';
        delete input.dataset.revealed;
      }
    }
  });
  const onlineModel = $('#model-input');
  if (onlineModel) onlineModel.addEventListener('change', changeOnlineModel);
  const ollamaModel = $('#ollama-model-input');
  if (ollamaModel) ollamaModel.addEventListener('change', changeOllamaModel);
  const autoReadToggle = $('#auto-read-enabled');
  if (autoReadToggle) autoReadToggle.addEventListener('change', () => changeBooleanSetting('auto_read_enabled', autoReadToggle.checked, autoReadToggle.checked ? 'خواندن خودکار فعال شد.' : 'خواندن خودکار خاموش شد.'));
  const autoResultsToggle = $('#auto-read-results-enabled');
  if (autoResultsToggle) autoResultsToggle.addEventListener('change', () => changeBooleanSetting('auto_read_results', autoResultsToggle.checked));
  const autoQuizQaToggle = $('#auto-read-quiz-qa-enabled');
  if (autoQuizQaToggle) autoQuizQaToggle.addEventListener('change', () => changeBooleanSetting('auto_read_quiz_qa', autoQuizQaToggle.checked, autoQuizQaToggle.checked ? 'خواندن خودکار سوالات و پاسخ‌های آزمون فعال شد.' : 'خواندن خودکار سوالات و پاسخ‌های آزمون خاموش شد.'));
  const savePlanBtn = $('#save-plan-btn');
  if (savePlanBtn) savePlanBtn.addEventListener('click', savePlanSettings);
  const dailyGreetingToggle = $('#daily-greeting-enabled');
  if (dailyGreetingToggle) dailyGreetingToggle.addEventListener('change', () => changeBooleanSetting('daily_greeting_enabled', dailyGreetingToggle.checked, dailyGreetingToggle.checked ? 'خوش‌آمد روزانه فعال شد.' : 'خوش‌آمد روزانه خاموش شد.'));
  const interactiveBtn = $('#interactive-mode-btn');
  if (interactiveBtn) interactiveBtn.addEventListener('click', toggleInteractiveMode);
  const dueHelpBtn = $('#due-help-btn');
  if (dueHelpBtn) dueHelpBtn.addEventListener('click', openDueHelpModal);
  $$('#study-guide-tabs .view-tab').forEach((btn) => btn.addEventListener('click', () => setStudyGuideTab(btn.dataset.sgTab)));
  const podcastGen = $('#podcast-generate-btn');
  if (podcastGen) podcastGen.addEventListener('click', generatePodcast);
  const podcastPlay = $('#podcast-play-btn');
  if (podcastPlay) podcastPlay.addEventListener('click', togglePodcastPlay);
  const podcastRestart = $('#podcast-restart-btn');
  if (podcastRestart) podcastRestart.addEventListener('click', restartPodcast);
  const podcastExport = $('#podcast-export-btn');
  if (podcastExport) podcastExport.addEventListener('click', exportPodcast);
  const podcastFolder = $('#podcast-open-folder-btn');
  if (podcastFolder) podcastFolder.addEventListener('click', () => {
    if (state.podcastSavedPath) openOutputFolder({ file: state.podcastSavedPath });
    else openOutputFolder({ folder: 'podcast' });
  });
  const podcastBack = $('#podcast-back-btn');
  if (podcastBack) podcastBack.addEventListener('click', closePodcastStage);
  const podcastStop = $('#podcast-stop-btn');
  if (podcastStop) podcastStop.addEventListener('click', () => stopPodcast());
  const podcastFinish = $('#podcast-finish-btn');
  if (podcastFinish) podcastFinish.addEventListener('click', closePodcastStage);
  const podcastSource = $('#podcast-source');
  if (podcastSource) podcastSource.addEventListener('change', () => loadPodcastForSource());
  const podcastSpeed = $('#podcast-speed');
  if (podcastSpeed) podcastSpeed.addEventListener('change', () => {
    const speed = Number(podcastSpeed.value) || 1;
    state.podcastSpeed = speed;
    try { localStorage.setItem('lecat_podcast_speed', String(speed)); } catch (e) { /* ignore */ }
    if (state.podcastAudio) {
      try { state.podcastAudio.playbackRate = speed; } catch (e) { /* ignore */ }
    }
  });
  const podcastLines = $('#podcast-lines');
  if (podcastLines) podcastLines.addEventListener('click', (ev) => {
    const btn = ev.target.closest('[data-podcast-line]');
    if (!btn) return;
    const idx = Number(btn.dataset.podcastLine);
    if (Number.isFinite(idx)) playPodcastFrom(idx);
  });
  $$('#presentation-mode-tabs .view-tab').forEach((btn) => btn.addEventListener('click', () => setPresentationMode(btn.dataset.presMode)));
  const presGen = $('#pres-generate-btn');
  if (presGen) presGen.addEventListener('click', generatePresentation);
  const presSave = $('#pres-save-btn');
  if (presSave) presSave.addEventListener('click', savePresentation);
  const presClear = $('#pres-clear-btn');
  if (presClear) presClear.addEventListener('click', clearPresentation);
  const presFolder = $('#pres-open-folder-btn');
  if (presFolder) presFolder.addEventListener('click', () => openSavedPresentationFolder());
  const gammaGen = $('#gamma-generate-btn');
  if (gammaGen) gammaGen.addEventListener('click', startGammaPresentation);
  const presSourceSel = $('#pres-source');
  if (presSourceSel) presSourceSel.addEventListener('change', () => {
    syncPresentationSourcePlaceholder();
    syncGammaTopicFieldVisibility();
  });
  const gammaHelp = $('#gamma-help-btn');
  if (gammaHelp) gammaHelp.addEventListener('click', openGammaHelpModal);
  const gammaCancel = $('#gamma-cancel-btn');
  if (gammaCancel) gammaCancel.addEventListener('click', cancelGammaPresentation);
  const gammaOpen = $('#gamma-open-btn');
  if (gammaOpen) gammaOpen.addEventListener('click', openGammaUrl);
  const gammaDownload = $('#gamma-download-btn');
  if (gammaDownload) gammaDownload.addEventListener('click', downloadGammaExport);
  const gammaFolder = $('#gamma-open-folder-btn');
  if (gammaFolder) gammaFolder.addEventListener('click', openGammaFolder);
  const presSlides = $('#pres-slides');
  if (presSlides) presSlides.addEventListener('click', (ev) => {
    const openBtn = ev.target.closest('[data-pres-gamma-open]');
    if (openBtn) { openGammaFromDeck(); return; }
    const dlBtn = ev.target.closest('[data-pres-gamma-download]');
    if (dlBtn) { downloadGammaFromDeck(); }
  });
  const examGen = $('#exam-generate-btn');
  if (examGen) examGen.addEventListener('click', generateExamPlan);
  const examRefresh = $('#exam-plans-refresh-btn');
  if (examRefresh) examRefresh.addEventListener('click', loadExamPlans);
  const examList = $('#exam-plans-list');
  if (examList) {
    examList.addEventListener('click', (ev) => {
      const btn = ev.target.closest('button[data-exam-action]');
      if (!btn) return;
      const id = Number(btn.dataset.examId || 0);
      if (btn.dataset.examAction === 'view') showExamPlan(id);
      if (btn.dataset.examAction === 'delete') deleteExamPlan(id);
    });
  }
  const quizHistoryToggle = $('#quiz-history-toggle');
  if (quizHistoryToggle) quizHistoryToggle.addEventListener('click', () => {
    state.quizHistoryCollapsed = !state.quizHistoryCollapsed;
    updateQuizHistoryCollapse();
    playSound(state.quizHistoryCollapsed ? 'close' : 'open');
  });
  const wrongBankToggle = $('#wrong-bank-toggle');
  if (wrongBankToggle) wrongBankToggle.addEventListener('click', () => {
    state.wrongBankCollapsed = !state.wrongBankCollapsed;
    updateWrongBankCollapse();
    playSound(state.wrongBankCollapsed ? 'close' : 'open');
  });
  const examCurrent = $('#exam-current');
  if (examCurrent) {
    examCurrent.addEventListener('click', (ev) => {
      const btn = ev.target.closest('button[data-exam-delete-current]');
      if (btn) deleteExamPlan(Number(btn.dataset.examDeleteCurrent || 0));
    });
  }
  $('#backup-btn').addEventListener('click', downloadBackup);
  $('#restore-backup-btn').addEventListener('click', async () => {
    const ok = await confirmDialog(
      'بازیابی از پشتیبان',
      'داده‌های فعلی منابع، فلش‌کارت‌ها و گفتگوها با نسخه پشتیبان جایگزین می‌شوند. کلید API فعلی تو حفظ می‌شود. ادامه می‌دهی؟',
      'ادامه'
    );
    if (ok) $('#restore-backup-input').click();
  });
  $('#restore-backup-input').addEventListener('change', (ev) => {
    const file = ev.target.files && ev.target.files[0];
    ev.target.value = '';
    if (file) restoreBackupFile(file);
  });

  // Chat
  const chatInput = $('#chat-input');
  chatInput.addEventListener('input', autoResizeTextarea);
  chatInput.addEventListener('keydown', (ev) => {
    if (ev.key === 'Enter' && !ev.shiftKey) {
      ev.preventDefault();
      sendMessage();
    }
  });
  $('#send-btn').addEventListener('click', () => sendMessage());
  $('#new-chat-btn').addEventListener('click', resetChat);
  const voiceChatBtn = $('#voice-chat-btn');
  if (voiceChatBtn) voiceChatBtn.addEventListener('click', openVoiceChat);
  const voiceCloseBtn = $('#voice-close-btn');
  if (voiceCloseBtn) voiceCloseBtn.addEventListener('click', closeVoiceChat);
  const voiceTextToggle = $('#voice-text-toggle');
  if (voiceTextToggle) voiceTextToggle.addEventListener('click', toggleVoiceText);
  const voiceStageEl = $('#voice-stage');
  if (voiceStageEl) {
    voiceStageEl.addEventListener('pointermove', (ev) => {
      const mascot = ensureVoiceMascot();
      if (!mascot) return;
      const rect = voiceStageEl.getBoundingClientRect();
      if (!rect.width || !rect.height) return;
      try {
        mascot.lookAt(((ev.clientX - rect.left) / rect.width) * 2 - 1, ((ev.clientY - rect.top) / rect.height) * 2 - 1);
      } catch (e) { /* ignore */ }
    });
    voiceStageEl.addEventListener('pointerleave', () => {
      const mascot = ensureVoiceMascot();
      if (mascot) { try { mascot.lookAt(null); } catch (e) { /* ignore */ } }
    });
  }
  const voiceMainBtn = $('#voice-main-btn');
  if (voiceMainBtn) voiceMainBtn.addEventListener('click', closeVoiceChat);
  const voiceMuteBtn = $('#voice-mute-btn');
  if (voiceMuteBtn) voiceMuteBtn.addEventListener('click', toggleVoiceMute);
  const voiceSttSettingsBtn = $('#voice-stt-settings-btn');
  if (voiceSttSettingsBtn) {
    voiceSttSettingsBtn.addEventListener('click', () => {
      closeVoiceChat();
      switchView('settings');
      setTimeout(() => {
        const box = $('#voice-stt-box');
        if (box) box.scrollIntoView({ behavior: 'smooth', block: 'center' });
      }, 250);
    });
  }
  const voiceInterruptBtn = $('#voice-interrupt-btn');
  if (voiceInterruptBtn) voiceInterruptBtn.addEventListener('click', interruptVoiceSpeech);
  const voiceTypeForm = $('#voice-type-form');
  if (voiceTypeForm) {
    voiceTypeForm.addEventListener('submit', (ev) => {
      ev.preventDefault();
      const vc = ensureVoiceChat();
      if (!vc.active) return;
      const typeInput = $('#voice-type-input');
      const value = String((typeInput && typeInput.value) || '').trim();
      if (!value) return;
      if (typeInput) typeInput.value = '';
      if (state.sending) {
        vc.pendingTurn = value;
        return;
      }
      cancelVoiceRestart();
      stopVoiceCapture();
      updateVoiceHeard(value, false);
      submitVoiceTurn(value);
    });
  }
  $('#attach-source-btn').addEventListener('click', openAttachModal);
  $('#session-select').addEventListener('change', (ev) => openSession(ev.target.value));
  $('#rename-chat-btn').addEventListener('click', renameCurrentChat);
  $('#chat-search-btn').addEventListener('click', openChatSearchModal);
  $('#summarize-chat-btn').addEventListener('click', () => summarizeSession(false));
  $('#delete-chat-btn').addEventListener('click', async () => {
    if (!state.currentSessionId) return;
    const ok = await confirmDialog('حذف گفتگو', 'این گفتگو و همه پیام‌هایش حذف شود؟', 'حذف کن');
    if (!ok) return;
    try {
      await api(`/api/sessions/${state.currentSessionId}`, { method: 'DELETE' });
      resetChat();
      await loadSessions();
      toast('گفتگو حذف شد.', 'ok');
    } catch (err) {
      toast(err.message, 'err');
    }
  });
  $('#chat-suggestions').addEventListener('click', (ev) => {
    const btn = ev.target.closest('.suggestion');
    if (btn) sendMessage(btn.dataset.text);
  });

  // Library
  const dropzone = $('#dropzone');
  const fileInput = $('#file-input');
  $('#pick-file-btn').addEventListener('click', (ev) => {
    ev.stopPropagation();
    fileInput.click();
  });
  dropzone.addEventListener('click', (ev) => {
    if (ev.target.closest('button')) return;
    fileInput.click();
  });
  fileInput.addEventListener('change', () => {
    uploadFiles(fileInput.files);
    fileInput.value = '';
  });
  ['dragenter', 'dragover'].forEach((name) => {
    dropzone.addEventListener(name, (ev) => {
      ev.preventDefault();
      dropzone.classList.add('dragover');
    });
  });
  ['dragleave', 'drop'].forEach((name) => {
    dropzone.addEventListener(name, (ev) => {
      ev.preventDefault();
      dropzone.classList.remove('dragover');
    });
  });
  dropzone.addEventListener('drop', (ev) => {
    const files = ev.dataTransfer && ev.dataTransfer.files;
    if (files && files.length) uploadFiles(files);
  });
  $('#source-list').addEventListener('click', (ev) => {
    const btn = ev.target.closest('[data-src-action]');
    if (!btn) return;
    const card = btn.closest('.source-card');
    if (!card) return;
    handleSourceAction(btn.dataset.srcAction, Number(card.dataset.id));
  });
  $('#source-list').addEventListener('change', (ev) => {
    const cb = ev.target.closest('[data-source-select]');
    if (!cb) return;
    const id = Number(cb.dataset.sourceSelect);
    if (!id) return;
    if (cb.checked) state.selectedSourceIds.add(id);
    else state.selectedSourceIds.delete(id);
    const card = cb.closest('.source-card');
    if (card) card.classList.toggle('selected', cb.checked);
    updateSourceSelection();
  });
  const selectAllSourcesBtn = $('#select-all-sources-btn');
  if (selectAllSourcesBtn) selectAllSourcesBtn.addEventListener('click', () => {
    const ids = (state.sources || []).map((s) => s.id);
    if (!ids.length) return;
    const selectedCount = ids.filter((id) => state.selectedSourceIds.has(id)).length;
    if (selectedCount === ids.length) state.selectedSourceIds.clear();
    else state.selectedSourceIds = new Set(ids);
    renderSources();
  });
  const deleteSelectedSourcesBtn = $('#delete-selected-sources-btn');
  if (deleteSelectedSourcesBtn) deleteSelectedSourcesBtn.addEventListener('click', async () => {
    const ids = (state.sources || []).map((s) => s.id).filter((id) => state.selectedSourceIds.has(id));
    if (!ids.length) return;
    const ok = await confirmDialog(
      'حذف منابع انتخاب‌شده',
      `${faNum(ids.length)} منبع انتخاب‌شده حذف شود؟ کارت‌های ساخته‌شده از آن‌ها باقی می‌مانند.`,
      'حذف کن'
    );
    if (!ok) return;
    try {
      for (const id of ids) {
        await api(`/api/sources/${id}`, { method: 'DELETE' });
      }
      state.selectedSourceIds.clear();
      toast(`${faNum(ids.length)} منبع حذف شد.`, 'ok');
      await loadSources();
    } catch (err) {
      toast(err.message, 'err');
      await loadSources();
    }
  });

  // Cards
  $('#start-review-btn').addEventListener('click', () => startReview());
  $('#review-selected-btn').addEventListener('click', () => startReview(Array.from(state.selectedCardGroups)));
  $('#select-all-groups-btn').addEventListener('click', () => {
    const keys = Array.from(new Set(state.cards.map(cardGroupKey)));
    if (!keys.length) return;
    if (Array.from(state.selectedCardGroups).filter((k) => keys.includes(k)).length === keys.length) {
      state.selectedCardGroups.clear();
    } else {
      state.selectedCardGroups = new Set(keys);
    }
    renderCardsList();
  });
  $('#cards-list').addEventListener('change', (ev) => {
    const cb = ev.target.closest('[data-group-select]');
    if (!cb) return;
    const key = cb.dataset.groupSelect;
    if (cb.checked) state.selectedCardGroups.add(key);
    else state.selectedCardGroups.delete(key);
    updateCardGroupSelection();
  });
  $('#close-review-btn').addEventListener('click', endReview);
  $('#flashcard').addEventListener('click', flipReviewCard);
  $('#flashcard').addEventListener('keydown', (ev) => {
    if (ev.key === 'Enter' || ev.key === ' ') {
      ev.preventDefault();
      flipReviewCard();
    }
  });
  $('#rating-row').addEventListener('click', (ev) => {
    const btn = ev.target.closest('[data-rating]');
    if (btn) rateCard(btn.dataset.rating);
  });
  $('#add-card-btn').addEventListener('click', openAddCardModal);
  $('#import-cards-btn').addEventListener('click', () => $('#import-cards-input').click());
  $('#import-cards-input').addEventListener('change', (ev) => {
    const file = ev.target.files && ev.target.files[0];
    ev.target.value = '';
    if (file) importCardsFile(file);
  });
  $('#cards-list').addEventListener('click', async (ev) => {
    const toggleBtn = ev.target.closest('[data-group-toggle]');
    if (toggleBtn) {
      toggleCardGroup(toggleBtn.dataset.groupToggle);
      return;
    }
    const reviewBtn = ev.target.closest('[data-group-review]');
    if (reviewBtn) {
      startReview(reviewBtn.dataset.groupReview);
      return;
    }
    const btn = ev.target.closest('[data-card-delete]');
    if (!btn) return;
    const id = Number(btn.dataset.cardDelete);
    const ok = await confirmDialog('حذف کارت', 'این کارت از جعبه حذف شود؟', 'حذف کن');
    if (!ok) return;
    try {
      const data = await api(`/api/cards/${id}`, { method: 'DELETE' });
      if (data.stats) state.cardStats = data.stats;
      await loadCards();
      toast('کارت حذف شد.', 'ok');
    } catch (err) {
      toast(err.message, 'err');
    }
  });
  $$('[data-export-cards]').forEach((btn) => {
    btn.addEventListener('click', () => exportCards(btn.dataset.exportCards, btn));
  });
  $$('[data-open-output]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const key = btn.dataset.openOutput || 'root';
      openOutputFolder({ folder: key === 'root' ? '' : key });
    });
  });

  // Quiz
  $('#quiz-sources').addEventListener('change', (ev) => {
    const id = Number(ev.target.value);
    state.quizSelectedSources.clear();
    if (id) state.quizSelectedSources.add(id);
  });
  $('#generate-quiz-btn').addEventListener('click', generateQuiz);
  $('#quiz-timed').addEventListener('change', (ev) => {
    $('#quiz-minutes').disabled = !ev.target.checked;
  });
  $('#practice-wrong-btn').addEventListener('click', practiceWrongQuestions);
  $('#wrong-list').addEventListener('click', async (ev) => {
    const btn = ev.target.closest('[data-wrong-delete]');
    if (!btn) return;
    try {
      const data = await api(`/api/wrong-questions/${btn.dataset.wrongDelete}`, { method: 'DELETE' });
      state.wrongQuestions = data.questions || [];
      renderWrongQuestions();
      toast('سوال از بانک حذف شد.', 'ok');
    } catch (err) {
      toast(err.message, 'err');
    }
  });
  $('#quiz-submit-btn').addEventListener('click', submitQuizAnswer);
  $('#quiz-next-btn').addEventListener('click', nextQuizQuestion);
  $('#quiz-exit-btn').addEventListener('click', exitQuiz);
  $('#quiz-retry-btn').addEventListener('click', exitQuiz);
  $('#quiz-export-btn').addEventListener('click', exportCurrentQuiz);

  // Notebook
  const newNoteBtn = $('#new-note-btn');
  if (newNoteBtn) newNoteBtn.addEventListener('click', newNoteInEditor);
  const newNoteInline = $('#new-note-inline-btn');
  if (newNoteInline) newNoteInline.addEventListener('click', newNoteInEditor);
  const saveNoteBtn = $('#save-note-btn');
  if (saveNoteBtn) saveNoteBtn.addEventListener('click', saveNote);
  const deleteNoteBtn = $('#delete-note-btn');
  if (deleteNoteBtn) deleteNoteBtn.addEventListener('click', deleteCurrentNote);
  const notesSearch = $('#notes-search-input');
  if (notesSearch) notesSearch.addEventListener('input', () => {
    state.notesQuery = notesSearch.value || '';
    renderNotesList();
  });
  const notesList = $('#notes-list');
  if (notesList) notesList.addEventListener('click', (ev) => {
    const row = ev.target.closest('[data-note-open]');
    if (!row) return;
    const id = Number(row.dataset.noteOpen);
    const note = (state.notes || []).find((n) => Number(n.id) === id);
    if (note) {
      openNoteInEditor(note);
      const panel = $('#note-editor-panel');
      if (panel && panel.scrollIntoView) {
        try { panel.scrollIntoView({ behavior: 'smooth', block: 'nearest' }); } catch (e) { /* ignore */ }
      }
    }
  });

  // Summary / translation / study guide
  $('#summary-translate-tabs').addEventListener('click', (ev) => {
    const btn = ev.target.closest('[data-st-tab]');
    if (!btn) return;
    playSound('tab');
    setSummaryTranslateTab(btn.dataset.stTab);
  });
  $('#st-summary-generate-btn').addEventListener('click', () => generateContentStudio('summary'));
  $('#st-translate-generate-btn').addEventListener('click', () => generateContentStudio('translate'));
  $('#sg-generate-btn').addEventListener('click', () => generateContentStudio('study_guide'));
  $('#st-clear-btn').addEventListener('click', () => {
    state.stResult = null;
    renderStudioResult('st', null);
    loadStudioHistory(state.stTab === 'translate' ? 'translation' : 'summary');
  });
  $('#sg-clear-btn').addEventListener('click', () => {
    state.sgResult = null;
    renderStudioResult('sg', null);
    loadStudioHistory('study_guide');
  });
  ['#st-history-list', '#sg-history-list', '#pres-history-list', '#podcast-history-list'].forEach((sel) => {
    const el = $(sel);
    if (!el) return;
    el.addEventListener('click', (ev) => {
      const del = ev.target.closest('[data-studio-delete]');
      if (del) {
        ev.preventDefault();
        ev.stopPropagation();
        const did = Number(del.dataset.studioDelete);
        if (did) deleteStudioHistoryItem(del.dataset.studioKind, did);
        return;
      }
      const open = ev.target.closest('[data-studio-open]');
      if (!open) return;
      const oid = Number(open.dataset.studioOpen);
      if (oid) openStudioHistoryItem(open.dataset.studioKind, oid);
    });
  });
  const studioHistoryToggles = [
    ['#st-history-toggle', () => (state.stTab === 'translate' ? 'translation' : 'summary')],
    ['#sg-history-toggle', () => 'study_guide'],
    ['#pres-history-toggle', () => 'presentation'],
    ['#podcast-history-toggle', () => 'podcast'],
  ];
  studioHistoryToggles.forEach(([sel, kindFn]) => {
    const btn = $(sel);
    if (!btn) return;
    btn.addEventListener('click', () => {
      const kind = kindFn();
      state.studioHistoryCollapsed[kind] = !state.studioHistoryCollapsed[kind];
      updateStudioHistoryCollapse(kind);
      playSound(state.studioHistoryCollapsed[kind] ? 'close' : 'open');
    });
  });
  ['#recent-quizzes', '#quiz-history-list'].forEach((sel) => {
    const el = $(sel);
    if (!el) return;
    el.addEventListener('click', (ev) => {
      const del = ev.target.closest('[data-quiz-delete]');
      if (del) {
        ev.preventDefault();
        ev.stopPropagation();
        const did = Number(del.dataset.quizDelete);
        if (did) deleteQuizHistoryItem(did);
        return;
      }
      const retake = ev.target.closest('[data-quiz-retake]');
      if (retake) {
        ev.preventDefault();
        ev.stopPropagation();
        const rid = Number(retake.dataset.quizRetake);
        if (rid) retakeQuiz(rid);
        return;
      }
      const view = ev.target.closest('[data-quiz-view]');
      if (view) {
        ev.preventDefault();
        ev.stopPropagation();
        const vid = Number(view.dataset.quizView);
        if (vid) openQuizResultModal(vid);
        return;
      }
      const row = ev.target.closest('[data-quiz-result], [data-quiz-id]');
      if (!row) return;
      const id = Number(row.dataset.quizResult || row.dataset.quizId);
      if (id) openQuizResultModal(id);
    });
  });

  // Settings
  $('#save-settings-btn').addEventListener('click', saveSettings);
  $('#pick-folder-btn').addEventListener('click', pickOutputFolder);
  $('#test-connection-btn').addEventListener('click', testConnection);
  $('#clear-key-btn').addEventListener('click', clearKey);
  $('#toggle-key-btn').addEventListener('click', async () => {
    const input = $('#api-key-input');
    const btn = $('#toggle-key-btn');
    if (input.type === 'password') {
      if (!input.value.trim()) {
        try {
          const data = await api('/api/settings/reveal-key');
          if (!data.api_key) {
            toast('هنوز کلیدی ذخیره نشده است.', 'err');
            return;
          }
          input.value = data.api_key;
          input.dataset.revealed = '1';
        } catch (err) {
          toast(err.message, 'err');
          return;
        }
      }
      input.type = 'text';
      btn.textContent = 'پنهان';
    } else {
      input.type = 'password';
      btn.textContent = 'نمایش';
      if (input.dataset.revealed === '1') {
        input.value = '';
        delete input.dataset.revealed;
      }
    }
  });
  $('#theme-toggle-btn').addEventListener('click', toggleTheme);
  const snowToggleBtn = $('#snow-toggle-btn');
  if (snowToggleBtn) snowToggleBtn.addEventListener('click', toggleSnowTheme);
  const outputFilesRefresh = $('#output-files-refresh-btn');
  if (outputFilesRefresh) outputFilesRefresh.addEventListener('click', () => loadOutputFiles());
  const outputFilesList = $('#output-files-list');
  if (outputFilesList) {
    outputFilesList.addEventListener('click', (ev) => {
      const toggle = ev.target.closest('[data-output-toggle]');
      if (toggle) {
        const cat = toggle.dataset.outputToggle || '';
        if (!cat) return;
        state.outputGroupCollapsed[cat] = !(state.outputGroupCollapsed[cat] !== false);
        updateOutputGroupCollapse(cat);
        playSound(state.outputGroupCollapsed[cat] ? 'close' : 'open');
        return;
      }
      const row = ev.target.closest('[data-output-row]');
      if (!row) return;
      const fullPath = row.dataset.outputRow || '';
      if (!fullPath) return;
      if (ev.target.closest('[data-output-reveal]')) {
        openOutputFolder({ file: fullPath });
        return;
      }
      if (ev.target.closest('[data-output-delete]')) {
        const nameEl = row.querySelector('.output-file-name');
        deleteOutputFile(fullPath, nameEl ? nameEl.textContent : 'خروجی');
      }
    });
  }
  $('#reset-settings-btn').addEventListener('click', resetSettings);
  $$('[data-clear-data]').forEach((btn) => {
    btn.addEventListener('click', () => clearData(btn.dataset.clearData));
  });
  $('#status-chip').addEventListener('click', openProviderSettings);
  $('#setup-banner-go').addEventListener('click', openProviderSettings);
  $('#setup-banner-close').addEventListener('click', () => {
    const never = $('#setup-banner-never');
    if (never && never.checked) {
      state.setupBannerNever = true;
      try { localStorage.setItem('lecat_setup_banner_never', '1'); } catch (e) { /* ignore */ }
    } else {
      state.setupBannerClosed = true;
    }
    renderSetupBanner();
  });

  document.addEventListener('click', (ev) => {
    const updBtn = ev.target.closest('[data-upd-action]');
    if (updBtn) handleUpdateAction(updBtn.dataset.updAction);
  });

  const voiceMicRetryBtn = $('#voice-mic-retry-btn');
  if (voiceMicRetryBtn) voiceMicRetryBtn.addEventListener('click', retryVoiceMic);
  const voiceMicSettingsBtn = $('#voice-mic-settings-btn');
  if (voiceMicSettingsBtn) voiceMicSettingsBtn.addEventListener('click', openMicSettings);
  const openLicensesBtn = $('#open-licenses-btn');
  if (openLicensesBtn) openLicensesBtn.addEventListener('click', openLicensesModal);
  const modalBodyForOcr = $('#modal-body');
  if (modalBodyForOcr) {
    modalBodyForOcr.addEventListener('click', (ev) => {
      const btn = ev.target.closest('[data-gemini-ocr]');
      if (!btn) return;
      const src = state.previewSource;
      if (!src || String(src.id) !== String(btn.dataset.sourceId)) return;
      startGeminiOcr(src, btn.dataset.geminiOcr || 'suspect');
    });
  }

  // Modal close
  $('#modal-close-btn').addEventListener('click', () => {
    if (modalCloseHandler) { const fn = modalCloseHandler; modalCloseHandler = null; fn(); }
    else closeModal();
  });
  $('#modal-backdrop').addEventListener('click', (ev) => {
    if (ev.target === $('#modal-backdrop')) {
      if (modalCloseHandler) { const fn = modalCloseHandler; modalCloseHandler = null; fn(); }
      else closeModal();
    }
  });
  document.addEventListener('keydown', (ev) => {
    if (ev.key !== 'Escape') return;
    if (!$('#modal-backdrop').hidden) {
      if (modalCloseHandler) { const fn = modalCloseHandler; modalCloseHandler = null; fn(); }
      else closeModal();
    }
  });
}

/* ===================== Init ===================== */
let emptyChatMascot = null;

function initEmptyChatMascot() {
  const el = $('#empty-chat-mascot');
  if (!el || !window.LeCatVoice || typeof window.LeCatVoice.create !== 'function') return;
  if (emptyChatMascot) return;
  try {
    emptyChatMascot = window.LeCatVoice.create(el);
    emptyChatMascot.setState('idle');
  } catch (err) { /* ignore */ }
}

async function init() {
  initEmptyChatMascot();
  document.addEventListener('pointermove', (ev) => {
    if (!emptyChatMascot) return;
    const empty = $('#empty-chat');
    if (!empty || empty.hidden) return;
    const el = $('#empty-chat-mascot');
    if (!el) return;
    const rect = el.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const nx = Math.max(-1, Math.min(1, (ev.clientX - (rect.left + rect.width / 2)) / 110));
    const ny = Math.max(-1, Math.min(1, (ev.clientY - (rect.top + rect.height / 2)) / 110));
    try { emptyChatMascot.lookAt(nx, ny); } catch (err) { /* ignore */ }
  });
  document.documentElement.addEventListener('pointerleave', () => {
    if (emptyChatMascot) { try { emptyChatMascot.lookAt(null); } catch (err) { /* ignore */ } }
  });
  bindEvents();
  bindGlobalUiSounds();
  initExamDateInputs();
  initPodcastSpeed();
  updateQuizHistoryCollapse();
  updateWrongBankCollapse();
  updateThemeButton();
  updateSnowButton();
  try {
    state.reminderShownFor = '';
    state.setupBannerNever = localStorage.getItem('lecat_setup_banner_never') === '1';
    state.soundEnabled = localStorage.getItem('lecat_sound_effects') !== '0';
  } catch (e) { /* ignore */ }
  try {
    await Promise.all([loadSettings(), loadSources(), loadCards(), loadSessions()]);
  } catch (err) {
    toast(err.message, 'err');
  }
  await loadPlan();
  switchView('chat');
  loadTtsStatus();
  loadVoiceSttStatus();
  maybeShowStartupModals();
  startUpdateAutoCheck();
  setInterval(() => { loadPlan(); }, 30000);
}

document.addEventListener('DOMContentLoaded', init);
