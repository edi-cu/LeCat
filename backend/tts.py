"""Text-to-speech engines for LeCat.

Engines:
* Edge-TTS (online, default) — free Microsoft Edge voices via ``edge-tts``.
* tiny-ava (offline) — runs inside the WebView with ONNX Runtime Web; this
  module only exposes its voice list and metadata.
* AI voice — auto-detected from the connected provider/API key.  Gemini TTS
  models and OpenAI-compatible ``/audio/speech`` endpoints are supported.

Every synthesized clip is cached locally under ``<data_dir>/tts_cache`` so
replaying the same text does not hit the network again.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import random
import re
import shutil
import threading
import time
import wave
from collections import OrderedDict
from typing import Callable

from .config import PROVIDER_LABELS, data_dir, normalize_provider
from .gemini import GeminiClient, GeminiError
from .providers import OpenAICompatClient

TTS_MODEL = "gemini-2.5-flash-preview-tts"
TTS_VOICE = "Kore"
MAX_TTS_CHARS = 2500

EDGE_DEFAULT_VOICE = "fa-IR-DilaraNeural"
EDGE_FALLBACK_VOICES = [
    {"id": "fa-IR-DilaraNeural", "label": "دلارا (زن، فارسی)", "locale": "fa-IR", "gender": "Female"},
    {"id": "fa-IR-FaridNeural", "label": "فرید (مرد، فارسی)", "locale": "fa-IR", "gender": "Male"},
]
# English partner voices used for Latin words inside Persian text.  They match
# the gender of the selected Persian voice so the speaker does not change.
EDGE_EN_VOICE_BY_GENDER = {
    "Female": "en-US-AvaMultilingualNeural",
    "Male": "en-US-AndrewMultilingualNeural",
}
EDGE_FA_VOICE_GENDER = {
    "fa-IR-DilaraNeural": "Female",
    "fa-IR-FaridNeural": "Male",
}
PODCAST_FEMALE_NAMES = [
    "آوا", "دلارا", "سارا", "نیلوفر", "مهسا", "باران", "الناز", "ترانه",
    "نازنین", "شبنم", "هانا", "یاسمن", "مهتاب", "شیوا", "ندا", "رویا",
]
PODCAST_MALE_NAMES = [
    "کاوه", "فرید", "آرش", "بهرام", "سامان", "نوید", "پویا", "کیان",
    "رهام", "بردیا", "آریا", "امیر", "سهیل", "پرهام", "مانی", "رادین",
]

TINYAVA_VOICES = [
    {"id": "parisa", "label": "پریسا (زن، فارسی)"},
    {"id": "mana", "label": "مانا (زن، فارسی — صدای استودیویی)"},
    {"id": "en_f2", "label": "مایا (زن، انگلیسی)"},
]

GEMINI_TTS_VOICES = [
    "Kore", "Puck", "Charon", "Fenrir", "Aoede", "Leda", "Orus", "Zephyr",
    "Callirrhoe", "Autonoe", "Enceladus", "Iapetus", "Umbriel", "Algieba",
    "Despina", "Erinome", "Algenib", "Rasalgethi", "Laomedeia", "Achernar",
    "Alnilam", "Schedar", "Gacrux", "Pulcherrima", "Achird", "Zubenelgenubi",
    "Vindemiatrix", "Sadachbia", "Sadaltager", "Sulafat",
]
OPENAI_TTS_VOICES = [
    "alloy", "ash", "ballad", "coral", "echo", "fable", "nova", "onyx",
    "sage", "shimmer", "verse",
]

_AI_CACHE: dict = {}
_AI_CACHE_LOCK = threading.Lock()
_AI_CACHE_TTL = 300.0


def pcm_to_wav(pcm: bytes, rate: int = 24000, channels: int = 1, sample_width: int = 2) -> bytes:
    """Wrap raw PCM audio bytes in a playable WAV container."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as writer:
        writer.setnchannels(channels)
        writer.setsampwidth(sample_width)
        writer.setframerate(rate)
        writer.writeframes(pcm)
    return buf.getvalue()


def _mime_rate(mime: str) -> int:
    for part in (mime or "").lower().replace(" ", "").split(";"):
        if part.startswith("rate="):
            try:
                return int(part[len("rate="):])
            except ValueError:
                return 24000
    return 24000


def _cache_key(scope: str, *parts) -> str:
    raw = "|".join([scope, str(data_dir())] + [str(p) for p in parts])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


# Audio is cached in memory only; nothing is written to disk, so replaying a
# clip during the same session is instant without increasing user data size.
# The cache is cleared when the app exits (and existing tts_cache folders are
# purged on startup by cleanup_tts_cache_dir()).
_AUDIO_CACHE: "OrderedDict[str, bytes]" = OrderedDict()
_AUDIO_CACHE_LOCK = threading.Lock()
_AUDIO_CACHE_MAX_ITEMS = 64


def _cache_get(key: str) -> bytes | None:
    with _AUDIO_CACHE_LOCK:
        data = _AUDIO_CACHE.get(key)
        if data is not None:
            _AUDIO_CACHE.move_to_end(key)
        return data


def _cache_put(key: str, data: bytes) -> None:
    with _AUDIO_CACHE_LOCK:
        _AUDIO_CACHE[key] = data
        _AUDIO_CACHE.move_to_end(key)
        while len(_AUDIO_CACHE) > _AUDIO_CACHE_MAX_ITEMS:
            _AUDIO_CACHE.popitem(last=False)


def clear_audio_cache() -> None:
    with _AUDIO_CACHE_LOCK:
        _AUDIO_CACHE.clear()


def cleanup_tts_cache_dir() -> None:
    """Remove the legacy on-disk TTS cache folder (audio is memory-only now)."""
    folder = data_dir() / "tts_cache"
    if folder.exists():
        try:
            shutil.rmtree(folder, ignore_errors=True)
        except Exception:
            pass


_TTS_BLANK_RE = re.compile(r"[_＿]{2,}|(?<!\S)[_＿](?!\S)")


def _replace_tts_blanks(text: str) -> str:
    """Turn fill-in-the-blank markers (like ``___``) into a short spoken pause."""
    raw = str(text or "")
    if not _TTS_BLANK_RE.search(raw):
        return raw
    cleaned = _TTS_BLANK_RE.sub(", ", raw)
    cleaned = re.sub(r"\s+([,.;:!?…])", r"\1", cleaned)
    cleaned = re.sub(r",\s*([.!?…])", r"\1", cleaned)
    cleaned = re.sub(r"(?:,\s*){2,}", ", ", cleaned)
    cleaned = re.sub(r"^[\s,;:]+", "", cleaned)
    cleaned = re.sub(r"[\s,;:]+$", "", cleaned)
    return cleaned


def normalize_tts_text(text: str) -> tuple[str, bool]:
    """Collapse whitespace, turn blanks into pauses and trim overly long answers."""
    source = _replace_tts_blanks(text or "")
    clean = re.sub(r"\s+", " ", source).strip()
    if not clean:
        return "", False
    if len(clean) <= MAX_TTS_CHARS:
        return clean, False
    cut = clean[:MAX_TTS_CHARS]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut.strip(), True


# --------------------------- Gemini TTS ---------------------------

def synthesize_tts(api_key: str, text: str, *, proxy: str = "", base_url: str = "",
                   voice: str = TTS_VOICE, model: str = TTS_MODEL) -> dict:
    """Return {wav_bytes, cached, truncated, chars} using a Gemini TTS model."""
    clean, truncated = normalize_tts_text(text)
    if not clean:
        raise ValueError("متنی برای خواندن انتخاب نشده است.")
    if not (api_key or "").strip():
        raise GeminiError("برای استفاده از صدای هوش مصنوعی ابتدا کلید API را در تنظیمات وارد کن.")
    key = _cache_key("gemini", model, voice, clean)
    cached = _cache_get(key)
    if cached is not None:
        return {"wav": cached, "cached": True, "truncated": truncated, "chars": len(clean)}
    client = GeminiClient(api_key, model, proxy=proxy, base_url=base_url)
    audio, mime = client.synthesize_speech(clean, voice=voice, model=model)
    if "wav" in (mime or "").lower():
        wav = audio
    else:
        wav = pcm_to_wav(audio, rate=_mime_rate(mime or ""))
    _cache_put(key, wav)
    return {"wav": wav, "cached": False, "truncated": truncated, "chars": len(clean)}


# --------------------------- Edge-TTS ---------------------------

def _run_async(coro_factory: Callable, timeout: float = 30.0):
    """Run an asyncio coroutine factory safely from a worker thread."""
    async def runner():
        return await asyncio.wait_for(coro_factory(), timeout=timeout)

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(runner())
    # Called from inside an event loop: run in a tiny helper thread.
    box: dict = {}

    def worker():
        try:
            box["value"] = asyncio.run(runner())
        except BaseException as exc:  # pragma: no cover - defensive
            box["error"] = exc

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    thread.join()
    if "error" in box:
        raise box["error"]
    return box.get("value")


def _edge_cache_file():
    return data_dir() / "tts_voices_edge.json"


def _read_edge_cache(max_age: float = 7 * 86400) -> list[dict]:
    try:
        path = _edge_cache_file()
        if not path.is_file():
            return []
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return []
        fetched = float(data.get("fetched_at") or 0)
        if max_age >= 0 and time.time() - fetched > max_age:
            return []
        voices = data.get("voices")
        if not isinstance(voices, list):
            return []
        cleaned = []
        for v in voices:
            if isinstance(v, dict) and v.get("id"):
                voice_id = str(v["id"])
                # Only Persian voices are shown in the Edge-TTS voice list.
                if not voice_id.startswith("fa-IR-"):
                    continue
                entry = {"id": voice_id, "label": str(v.get("label") or voice_id)}
                if v.get("gender"):
                    entry["gender"] = str(v["gender"])
                if v.get("locale"):
                    entry["locale"] = str(v["locale"])
                cleaned.append(entry)
        return cleaned
    except Exception:
        return []


def _write_edge_cache(voices: list[dict]) -> None:
    try:
        path = _edge_cache_file()
        path.write_text(json.dumps({"fetched_at": time.time(), "voices": voices}, ensure_ascii=False),
                        encoding="utf-8")
    except OSError:
        pass


def _edge_voice_label(voice: dict) -> str:
    short = str(voice.get("ShortName") or "")
    gender = str(voice.get("Gender") or "")
    locale = str(voice.get("Locale") or "")
    if short == "fa-IR-DilaraNeural":
        return "دلارا (زن، فارسی)"
    if short == "fa-IR-FaridNeural":
        return "فرید (مرد، فارسی)"
    name = short.split("-")[-1].replace("Neural", "") if "-" in short else short
    gender_fa = {"Female": "زن", "Male": "مرد"}.get(gender, gender)
    lang_fa = {"fa-IR": "فارسی", "en-US": "انگلیسی آمریکایی"}.get(locale, locale)
    return f"{name} ({gender_fa}، {lang_fa})" if gender_fa or lang_fa else name


def list_edge_voices(proxy: str = "", refresh: bool = False) -> list[dict]:
    """Return Persian voices first, then English (US) Edge-TTS voices."""
    if not refresh:
        cached = _read_edge_cache()
        if cached:
            return cached
    voices: list[dict] = []
    try:
        import edge_tts
        raw = _run_async(lambda: edge_tts.list_voices(proxy=(proxy or None)), timeout=12)
        for locale in ("fa-IR",):
            items = [v for v in (raw or []) if isinstance(v, dict)
                     and str(v.get("Locale") or "").lower() == locale.lower()]
            items.sort(key=lambda v: (0 if str(v.get("ShortName", "")).endswith(("DilaraNeural", "FaridNeural", "AriaNeural", "GuyNeural")) else 1,
                                      str(v.get("ShortName") or "")))
            for item in items:
                short = str(item.get("ShortName") or "").strip()
                if not short:
                    continue
                voices.append({
                    "id": short,
                    "label": _edge_voice_label(item),
                    "locale": str(item.get("Locale") or ""),
                    "gender": str(item.get("Gender") or ""),
                })
        if voices:
            _write_edge_cache(voices)
            return voices
    except Exception:
        pass
    stale = _read_edge_cache(max_age=10 ** 12)
    return stale or [dict(v) for v in EDGE_FALLBACK_VOICES]


def edge_voice_gender(voice: str) -> str:
    """Best-effort gender of an Edge voice (used to pick a matching English voice)."""
    name = (voice or "").strip()
    if name in EDGE_FA_VOICE_GENDER:
        return EDGE_FA_VOICE_GENDER[name]
    for item in _read_edge_cache(max_age=10 ** 12):
        if item.get("id") == name and item.get("gender") in ("Female", "Male"):
            return str(item["gender"])
    low = name.lower()
    male_hints = ("farid", "guy", "andrew", "brian", "christopher", "eric", "roger", "steffan", "male")
    if any(hint in low for hint in male_hints):
        return "Male"
    return "Female"


def edge_english_voice_for(voice: str) -> str:
    """Return the English Edge voice matching the gender of the Persian voice."""
    gender = edge_voice_gender(voice)
    return EDGE_EN_VOICE_BY_GENDER.get(gender, EDGE_EN_VOICE_BY_GENDER["Female"])


def podcast_voice_pair(selected_voice: str = "") -> dict:
    """Pick a Persian female/male Edge-TTS voice pair based on the selected voice."""
    selected = str(selected_voice or "").strip()
    female_default = "fa-IR-DilaraNeural"
    male_default = "fa-IR-FaridNeural"
    if selected.startswith("fa-IR-"):
        if edge_voice_gender(selected) == "Male":
            return {"female": female_default, "male": selected}
        return {"female": selected, "male": male_default}
    return {"female": female_default, "male": male_default}


def podcast_speakers(selected_voice: str = "", rng=None) -> dict:
    """Return two podcast hosts with varied Persian names and gender-matched voices."""
    chooser = rng or random
    pair = podcast_voice_pair(selected_voice)
    female_name = chooser.choice(PODCAST_FEMALE_NAMES)
    male_name = chooser.choice(PODCAST_MALE_NAMES)
    return {
        "A": {"name": female_name, "voice": pair["female"], "gender": "Female", "cls": "speaker-a"},
        "B": {"name": male_name, "voice": pair["male"], "gender": "Male", "cls": "speaker-b"},
    }


def podcast_line_speech(speaker_name: str, text: str) -> str:
    """Spoken form of a podcast line (speaker names stay visual only, not spoken)."""
    return str(text or "").strip()


_PERSIAN_LETTER_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]")
_LATIN_LETTER_RE = re.compile(r"[A-Za-z]")
_LATIN_CHUNK_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9'’+\-./#&_]*")


def _append_gap_piece(pieces: list, text: str) -> None:
    if not text:
        return
    kind = "fa" if _PERSIAN_LETTER_RE.search(text) else "neutral"
    pieces.append([kind, text])


def split_edge_spans(text: str) -> list[tuple[str, str]]:
    """Split text into Persian and English (Latin) spans for Edge-TTS.

    Latin words/terms are sent to an English voice; Persian text, Persian
    punctuation and standalone numbers stay with the Persian voice.
    """
    source = str(text or "")
    if not source.strip():
        return []
    pieces: list[list[str]] = []
    pos = 0
    for match in _LATIN_CHUNK_RE.finditer(source):
        if match.start() > pos:
            _append_gap_piece(pieces, source[pos:match.start()])
        chunk = match.group(0)
        if _LATIN_LETTER_RE.search(chunk):
            pieces.append(["en", chunk])
        else:
            pieces.append(["neutral", chunk])
        pos = match.end()
    if pos < len(source):
        _append_gap_piece(pieces, source[pos:])
    if not pieces:
        return [("fa", source.strip())]

    last_lang = None
    for index, piece in enumerate(pieces):
        if piece[0] != "neutral":
            last_lang = piece[0]
            continue
        if last_lang:
            piece[0] = last_lang
        else:
            next_lang = None
            for upcoming in pieces[index + 1:]:
                if upcoming[0] != "neutral":
                    next_lang = upcoming[0]
                    break
            piece[0] = next_lang or "fa"
    spans: list[list[str]] = []
    for kind, chunk in pieces:
        if spans and spans[-1][0] == kind:
            spans[-1][1] += chunk
        else:
            spans.append([kind, chunk])
    cleaned: list[tuple[str, str]] = []
    for kind, chunk in spans:
        trimmed = chunk.strip()
        # Edge-TTS returns no audio for punctuation-only spans (e.g. a lone "؟").
        if trimmed and any(ch.isalnum() for ch in trimmed):
            cleaned.append((kind, trimmed))
    return cleaned


def _synthesize_edge_segment(text: str, voice: str, proxy: str = "") -> tuple[bytes, bool]:
    """Synthesize (or read from the in-memory cache) one Edge-TTS segment."""
    key = _cache_key("edge", voice, text)
    cached = _cache_get(key)
    if cached is not None:
        return cached, True
    try:
        import edge_tts
    except ImportError as exc:
        raise GeminiError("بسته edge-tts نصب نیست؛ برای خواندن آنلاین آن را نصب کن یا از tiny-ava استفاده کن.") from exc

    async def collect():
        communicate = edge_tts.Communicate(text, voice, proxy=(proxy or None))
        audio = bytearray()
        async for chunk in communicate.stream():
            if isinstance(chunk, dict) and chunk.get("type") == "audio" and chunk.get("data"):
                audio.extend(chunk["data"])
        return bytes(audio)

    last_error: Exception | None = None
    timed_out = False
    audio = b""
    for attempt in range(3):
        try:
            audio = _run_async(collect, timeout=60)
            last_error = None
            timed_out = False
            break
        except asyncio.TimeoutError as exc:
            last_error = exc
            timed_out = True
        except Exception as exc:
            last_error = exc
            timed_out = False
        if attempt < 2:
            time.sleep(0.5 + 0.5 * attempt)
    if last_error is not None:
        if timed_out:
            raise GeminiError("اتصال به سرویس Edge-TTS بیش از حد طول کشید. اتصال اینترنت را بررسی کن یا موتور دیگری انتخاب کن.") from last_error
        raise GeminiError("اتصال به Edge-TTS برقرار نشد یا سرویس پاسخ نداد. اینترنت، پروکسی و صدای انتخاب‌شده را بررسی کن.") from last_error
    if not audio:
        raise GeminiError("پاسخ صوتی از Edge-TTS دریافت نشد.")
    _cache_put(key, audio)
    return audio, False


def synthesize_edge_tts(text: str, *, voice: str = "", proxy: str = "") -> dict:
    """Generate speech with Edge-TTS (online) and cache the MP3 locally.

    Persian spans use the selected voice; English (Latin) spans use a matching
    English voice of the same gender.  Segment MP3 frames share the same
    format and are joined into one playable stream.
    """
    clean, truncated = normalize_tts_text(text)
    if not clean:
        raise ValueError("متنی برای خواندن انتخاب نشده است.")
    voice = (voice or "").strip() or EDGE_DEFAULT_VOICE
    en_voice = edge_english_voice_for(voice)
    spans = split_edge_spans(clean) or [("fa", clean)]
    chunks: list[bytes] = []
    all_cached = True
    for lang, segment in spans:
        segment_voice = en_voice if lang == "en" else voice
        audio_part, cached = _synthesize_edge_segment(segment, segment_voice, proxy)
        chunks.append(audio_part)
        all_cached = all_cached and cached
    return {
        "audio": b"".join(chunks),
        "mime": "audio/mpeg",
        "cached": all_cached,
        "truncated": truncated,
        "chars": len(clean),
        "voice": voice,
        "en_voice": en_voice,
        "spans": [{"lang": lang, "text": segment} for lang, segment in spans],
    }


# --------------------------- AI voice (auto-detected) ---------------------------

def _openai_voice_label(name: str) -> str:
    return str(name).strip()


def _unavailable_ai(provider: str, reason: str) -> dict:
    label = PROVIDER_LABELS.get(provider, provider)
    return {
        "available": False,
        "provider": provider,
        "provider_label": label,
        "engine_label": label,
        "models": [],
        "model": "",
        "voices": [],
        "voice": "",
        "reason": reason,
    }


def detect_ai_tts(cfg: dict, force: bool = False) -> dict:
    """Detect whether the connected provider/API key can synthesize speech."""
    provider = normalize_provider(cfg.get("provider"))
    key = str(cfg.get("api_key") or "").strip()
    base_url = str(cfg.get("base_url") or "").strip()
    proxy = str(cfg.get("proxy") or "").strip()
    if provider == "ollama":
        return _unavailable_ai(provider, "Ollama محلی سرویس تبدیل متن به گفتار ندارد.")
    if provider == "anthropic":
        return _unavailable_ai(provider, "سرویس Claude امکان تولید صدا ندارد.")
    if not key:
        label = PROVIDER_LABELS.get(provider, provider)
        return _unavailable_ai(
            provider,
            f"برای خواندن با مدل هوش مصنوعی ابتدا کلید API {label} را در تنظیمات ذخیره کن.",
        )
    cache_key = (provider, base_url, hashlib.sha256(key.encode("utf-8")).hexdigest()[:16], proxy)
    now = time.monotonic()
    if not force:
        with _AI_CACHE_LOCK:
            cached = _AI_CACHE.get(cache_key)
        if cached and now - cached[0] < _AI_CACHE_TTL:
            return dict(cached[1])
    result: dict
    try:
        if provider == "gemini":
            client = GeminiClient(key, TTS_MODEL, timeout=12, proxy=proxy, base_url=base_url)
            models = client.list_tts_models()
            if not models:
                result = _unavailable_ai(provider, "برای این کلید Gemini مدل صوتی (TTS) در دسترس نیست.")
            else:
                voices = [{"id": name, "label": f"{name} (پیش‌فرض)" if name == TTS_VOICE else name}
                          for name in GEMINI_TTS_VOICES]
                model = TTS_MODEL if TTS_MODEL in models else models[0]
                result = {
                    "available": True,
                    "provider": provider,
                    "provider_label": PROVIDER_LABELS.get(provider, provider),
                    "engine_label": PROVIDER_LABELS.get(provider, provider),
                    "models": models,
                    "model": model,
                    "voices": voices,
                    "voice": TTS_VOICE,
                    "reason": "",
                }
        else:
            client = OpenAICompatClient(provider, key, "tts-1", timeout=12, proxy=proxy, base_url=base_url)
            models = client.list_speech_models()
            if not models:
                result = _unavailable_ai(
                    provider,
                    f"سرویس {PROVIDER_LABELS.get(provider, provider)} مدل تبدیل متن به گفتار در اختیار این کلید قرار نمی‌دهد.",
                )
            else:
                voices = [{"id": name, "label": _openai_voice_label(name)} for name in OPENAI_TTS_VOICES]
                result = {
                    "available": True,
                    "provider": provider,
                    "provider_label": PROVIDER_LABELS.get(provider, provider),
                    "engine_label": PROVIDER_LABELS.get(provider, provider),
                    "models": models,
                    "model": models[0],
                    "voices": voices,
                    "voice": voices[0]["id"],
                    "reason": "",
                }
    except Exception as exc:
        reason = str(exc) if isinstance(exc, GeminiError) else "تشخیص امکان تولید صدا برای این سرویس‌دهنده ناموفق بود."
        result = _unavailable_ai(provider, reason)
    with _AI_CACHE_LOCK:
        _AI_CACHE[cache_key] = (now, dict(result))
    return result


def clear_ai_tts_cache() -> None:
    with _AI_CACHE_LOCK:
        _AI_CACHE.clear()


def synthesize_ai_tts(cfg: dict, text: str, *, voice: str = "", model: str = "") -> dict:
    """Synthesize speech with whichever AI voice engine the current provider supports."""
    clean, truncated = normalize_tts_text(text)
    if not clean:
        raise ValueError("متنی برای خواندن انتخاب نشده است.")
    info = detect_ai_tts(cfg)
    if not info.get("available"):
        raise GeminiError(info.get("reason") or "صدای هوش مصنوعی برای این سرویس‌دهنده در دسترس نیست.")
    provider = normalize_provider(cfg.get("provider"))
    key = str(cfg.get("api_key") or "").strip()
    proxy = str(cfg.get("proxy") or "").strip()
    base_url = str(cfg.get("base_url") or "").strip()
    chosen_model = (model or "").strip() or info["models"][0]
    allowed_voices = [v["id"] for v in info["voices"]]
    chosen_voice = (voice or "").strip()
    if chosen_voice not in allowed_voices:
        chosen_voice = info.get("voice") or (allowed_voices[0] if allowed_voices else "")
    if provider == "gemini":
        result = synthesize_tts(key, clean, proxy=proxy, base_url=base_url,
                                voice=chosen_voice or TTS_VOICE, model=chosen_model)
        return {"audio": result["wav"], "mime": "audio/wav", "cached": result["cached"],
                "truncated": result["truncated"], "chars": result["chars"],
                "provider": provider, "model": chosen_model, "voice": chosen_voice}
    cache_key = _cache_key("ai", provider, base_url, chosen_model, chosen_voice, clean)
    cached = _cache_get(cache_key)
    if cached is not None:
        return {"audio": cached, "mime": "audio/mpeg", "cached": True,
                "truncated": truncated, "chars": len(clean),
                "provider": provider, "model": chosen_model, "voice": chosen_voice}
    client = OpenAICompatClient(provider, key, chosen_model, proxy=proxy, base_url=base_url)
    audio, mime = client.synthesize_speech(clean, voice=chosen_voice, model=chosen_model)
    mime = (mime or "audio/mpeg").strip().lower()
    if "wav" in mime:
        mime = "audio/wav"
    else:
        mime = "audio/mpeg"
    _cache_put(cache_key, audio)
    return {"audio": audio, "mime": mime, "cached": False,
            "truncated": truncated, "chars": len(clean),
            "provider": provider, "model": chosen_model, "voice": chosen_voice}
