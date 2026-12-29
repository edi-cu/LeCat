"""Application paths, configuration and local storage helpers for LeCat."""

from __future__ import annotations

import json
import os
import platform
import re
import sys
from pathlib import Path

APP_NAME = "LeCat"
APP_VERSION = "1.3.2"
# Release builds use the normal LeCat data folder shared across installed versions.
IS_TEST_BUILD = False
APP_DATA_NAME = f"{APP_NAME}-Test-{APP_VERSION}" if IS_TEST_BUILD else APP_NAME
APP_DISPLAY_NAME = f"{APP_NAME} {APP_VERSION} — نسخه آزمایشی" if IS_TEST_BUILD else APP_NAME
DEFAULT_MODEL = "gemini-2.5-flash"
SUGGESTED_MODELS = []  # kept for backward compatibility; models are discovered from the API
PROVIDERS = ("gemini", "openai", "openrouter", "anthropic", "deepseek", "groq", "xai", "mistral", "requesty", "tokenrouter", "freepi", "megaseek", "ollama")
PROVIDER_DEFAULT_MODELS = {
    "gemini": DEFAULT_MODEL,
    "openai": "gpt-4o-mini",
    "openrouter": "openai/gpt-4o-mini",
    "anthropic": "claude-sonnet-4-5",
    "deepseek": "deepseek-chat",
    "groq": "llama-3.3-70b-versatile",
    "xai": "grok-3-mini",
    "mistral": "mistral-small-latest",
    "requesty": "google/gemma-4-31b-it",
    "tokenrouter": "deepseek/deepseek-v4.1-flash-1214-free",
    "freepi": "deepseek-v4.1-flash",
    "megaseek": "deepseek-v4.1-flash",
    "ollama": "",
}
PROVIDER_BASE_URLS = {
    "gemini": "https://generativelanguage.googleapis.com/v1beta",
    "openai": "https://api.openai.com/v1",
    "openrouter": "https://openrouter.ai/api/v1",
    "anthropic": "https://api.anthropic.com/v1",
    "deepseek": "https://api.deepseek.com/v1",
    "groq": "https://api.groq.com/openai/v1",
    "xai": "https://api.x.ai/v1",
    "mistral": "https://api.mistral.ai/v1",
    "requesty": "https://router.requesty.ai/v1",
    "tokenrouter": "https://api.tokenrouter.com/v1",
    "freepi": "https://inference.freepi.ai/v1",
    "megaseek": "https://api.megaseek.dev/v1",
    "ollama": "http://127.0.0.1:11434/v1",
}
PROVIDER_LABELS = {
    "gemini": "Gemini",
    "openai": "OpenAI",
    "openrouter": "OpenRouter",
    "anthropic": "Claude (Anthropic)",
    "deepseek": "DeepSeek",
    "groq": "Groq",
    "xai": "xAI (Grok)",
    "mistral": "Mistral",
    "requesty": "Requesty",
    "tokenrouter": "TokenRouter",
    "freepi": "Freepi",
    "megaseek": "MegaSeek",
    "ollama": "Ollama (محلی و آفلاین)",
}
TTS_ENGINES = ("edge", "tinyava", "ai")
DEFAULT_TTS_ENGINE = "edge"
DEFAULT_TTS_VOICES = {
    "edge": "fa-IR-DilaraNeural",
    "tinyava": "parisa",
    "ai": "",
}
VOICE_STT_ENGINES = ("local",)
DEFAULT_VOICE_STT_ENGINE = "local"
CURSOR_PACKS = ("kitty", "klein", "off")
DEFAULT_CURSOR_PACK = "kitty"


def normalize_voice_stt_engine(value) -> str:
    # Voice chat speech-to-text is always local/offline (TinyASR Persian).
    return "local"


def normalize_tts_engine(value) -> str:
    engine = str(value or "").strip().lower()
    if engine == "gemini":
        engine = "ai"
    elif engine == "system":
        engine = "edge"
    return engine if engine in TTS_ENGINES else DEFAULT_TTS_ENGINE


def normalize_tts_voices(raw) -> dict:
    source = raw if isinstance(raw, dict) else {}
    voices = {}
    for engine in TTS_ENGINES:
        value = str(source.get(engine) or "").strip()
        voices[engine] = value or DEFAULT_TTS_VOICES[engine]
    return voices


def normalize_provider(value) -> str:
    provider = str(value or "").strip().lower()
    return provider if provider in PROVIDERS else "gemini"


def provider_default_model(provider: str) -> str:
    return PROVIDER_DEFAULT_MODELS.get(provider, DEFAULT_MODEL)


def provider_default_base_url(provider: str) -> str:
    return PROVIDER_BASE_URLS.get(provider, "")


def app_root() -> Path:
    """Return the application root (works for source checkout and frozen builds)."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent.parent


def data_dir() -> Path:
    """Return the writable per-user data directory."""
    override = os.environ.get("LECAT_DATA_DIR")
    if override:
        base = Path(override).expanduser()
    else:
        system = platform.system()
        home = Path.home()
        if system == "Windows":
            root = os.environ.get("APPDATA") or str(home / "AppData" / "Roaming")
            base = Path(root) / APP_DATA_NAME
        elif system == "Darwin":
            base = home / "Library" / "Application Support" / APP_DATA_NAME
        else:
            xdg = os.environ.get("XDG_DATA_HOME")
            base = (Path(xdg) if xdg else home / ".local" / "share") / APP_DATA_NAME
    for sub in ("", "uploads", "outputs"):
        p = base / sub if sub else base
        p.mkdir(parents=True, exist_ok=True)
    return base


def config_path() -> Path:
    return data_dir() / "config.json"


def load_config() -> dict:
    path = config_path()
    cfg = {
        "api_key": "",
        "provider": "gemini",
        "provider_keys": {},
        "provider_models": {},
        "model": DEFAULT_MODEL,
        "language": "fa",
        "output_dir": "",
        "proxy": "",
        "base_url": "",
        "available_models": [],
        "window": {},
        "font_size": "medium",
        "reminder_enabled": False,
        "reminder_time": "20:00",
        "reminder_shown_date": "",
        "plan_daily_cards": 20,
        "plan_daily_minutes": 30,
        "tts_engine": DEFAULT_TTS_ENGINE,
        "tts_voices": {},
        "voice_stt_engine": DEFAULT_VOICE_STT_ENGINE,
        "auto_read_enabled": False,
        "auto_read_results": True,
        "auto_read_quiz_qa": False,
        "daily_greeting_enabled": True,
        "daily_greeting_date": "",
        "welcome_ack": False,
        "user_name": "",
        "last_seen_version": "",
        "gamma_api_key": "",
        "snow_theme_enabled": True,
        "cursor_pack": DEFAULT_CURSOR_PACK,
    }
    try:
        if path.exists():
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                cfg.update({k: raw[k] for k in cfg if k in raw and raw[k] is not None})
    except Exception:
        pass
    provider = normalize_provider(cfg.get("provider"))
    cfg["provider"] = provider
    raw_keys = cfg.get("provider_keys") if isinstance(cfg.get("provider_keys"), dict) else {}
    provider_keys = {p: str(raw_keys.get(p) or "").strip() for p in PROVIDERS}
    raw_pm = cfg.get("provider_models") if isinstance(cfg.get("provider_models"), dict) else {}
    provider_models = {}
    for p in PROVIDERS:
        entry = raw_pm.get(p) if isinstance(raw_pm.get(p), dict) else {}
        model = str(entry.get("model") or "").strip() or PROVIDER_DEFAULT_MODELS[p]
        avail = entry.get("available") if isinstance(entry.get("available"), list) else []
        entry_base = str(entry.get("base_url") or "").strip()
        provider_models[p] = {
            "model": model,
            "available": [str(m) for m in avail if str(m).strip()],
            "base_url": entry_base,
        }
    raw_api_key = str(cfg.get("api_key") or "").strip()
    if raw_api_key and not provider_keys.get(provider):
        provider_keys[provider] = raw_api_key
    cfg["provider_keys"] = provider_keys
    cfg["provider_models"] = provider_models
    active_model = str(cfg.get("model") or "").strip()
    if active_model:
        provider_models[provider]["model"] = active_model
    else:
        cfg["model"] = provider_models[provider]["model"]
    raw_available = cfg.get("available_models")
    if not isinstance(raw_available, list):
        raw_available = []
    raw_available = [str(m) for m in raw_available if str(m).strip()]
    if raw_available:
        provider_models[provider]["available"] = raw_available
    cfg["available_models"] = list(provider_models[provider]["available"])
    cfg["base_url"] = str(cfg.get("base_url") or "").strip()
    provider_models[provider]["base_url"] = cfg["base_url"]
    cfg["api_key"] = provider_keys.get(provider, "")
    if os.environ.get("GEMINI_API_KEY") and provider == "gemini":
        cfg["api_key"] = os.environ["GEMINI_API_KEY"]
        provider_keys["gemini"] = cfg["api_key"]
    if os.environ.get("LECAT_MODEL"):
        cfg["model"] = os.environ["LECAT_MODEL"]
    if os.environ.get("LECAT_OUTPUT_DIR"):
        cfg["output_dir"] = os.environ["LECAT_OUTPUT_DIR"]
    if os.environ.get("LECAT_PROXY"):
        cfg["proxy"] = os.environ["LECAT_PROXY"]
    if os.environ.get("LECAT_BASE_URL"):
        cfg["base_url"] = os.environ["LECAT_BASE_URL"]
    if not isinstance(cfg.get("model"), str) or not cfg["model"].strip():
        cfg["model"] = provider_default_model(provider)
    cfg["reminder_enabled"] = bool(cfg.get("reminder_enabled"))
    reminder_time = str(cfg.get("reminder_time") or "20:00").strip()
    cfg["reminder_time"] = reminder_time if len(reminder_time) == 5 and reminder_time[2] == ":" else "20:00"
    shown_date = str(cfg.get("reminder_shown_date") or "").strip()
    cfg["reminder_shown_date"] = shown_date if re.fullmatch(r"\d{4}-\d{2}-\d{2}", shown_date) else ""
    try:
        cfg["plan_daily_cards"] = max(1, min(200, int(cfg.get("plan_daily_cards") or 20)))
    except (TypeError, ValueError):
        cfg["plan_daily_cards"] = 20
    try:
        cfg["plan_daily_minutes"] = max(5, min(480, int(cfg.get("plan_daily_minutes") or 30)))
    except (TypeError, ValueError):
        cfg["plan_daily_minutes"] = 30
    cfg["tts_engine"] = normalize_tts_engine(cfg.get("tts_engine"))
    cfg["tts_voices"] = normalize_tts_voices(cfg.get("tts_voices"))
    cfg["voice_stt_engine"] = normalize_voice_stt_engine(cfg.get("voice_stt_engine"))
    cfg["auto_read_enabled"] = bool(cfg.get("auto_read_enabled"))
    cfg["auto_read_results"] = bool(cfg.get("auto_read_results", True))
    cfg["auto_read_quiz_qa"] = bool(cfg.get("auto_read_quiz_qa"))
    cfg["daily_greeting_enabled"] = bool(cfg.get("daily_greeting_enabled", True))
    greeting_date = str(cfg.get("daily_greeting_date") or "").strip()
    cfg["daily_greeting_date"] = greeting_date if re.fullmatch(r"\d{4}-\d{2}-\d{2}", greeting_date) else ""
    cfg["welcome_ack"] = bool(cfg.get("welcome_ack"))
    cfg["user_name"] = " ".join(str(cfg.get("user_name") or "").split())[:40]
    cfg["last_seen_version"] = str(cfg.get("last_seen_version") or "").strip()[:32]
    cfg["gamma_api_key"] = str(cfg.get("gamma_api_key") or "").strip()
    cfg["snow_theme_enabled"] = bool(cfg.get("snow_theme_enabled", True))
    cursor_pack = str(cfg.get("cursor_pack") or DEFAULT_CURSOR_PACK).strip().lower()
    cfg["cursor_pack"] = cursor_pack if cursor_pack in CURSOR_PACKS else DEFAULT_CURSOR_PACK
    return cfg


def _safe_int(value, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def save_config(cfg: dict) -> None:
    path = config_path()
    tmp = path.with_suffix(".tmp")
    provider = normalize_provider(cfg.get("provider"))
    raw_keys = cfg.get("provider_keys") if isinstance(cfg.get("provider_keys"), dict) else {}
    provider_keys = {p: str(raw_keys.get(p) or "").strip() for p in PROVIDERS}
    active_key = str(cfg.get("api_key") or "").strip()
    provider_keys[provider] = active_key
    raw_pm = cfg.get("provider_models") if isinstance(cfg.get("provider_models"), dict) else {}
    provider_models = {}
    for p in PROVIDERS:
        entry = raw_pm.get(p) if isinstance(raw_pm.get(p), dict) else {}
        model = str(entry.get("model") or "").strip() or provider_default_model(p)
        avail = entry.get("available") if isinstance(entry.get("available"), list) else []
        provider_models[p] = {
            "model": model,
            "available": [str(m) for m in avail if str(m).strip()],
            "base_url": str(entry.get("base_url") or "").strip(),
        }
    active_model = str(cfg.get("model") or "").strip() or provider_default_model(provider)
    active_available = [str(m) for m in (cfg.get("available_models") or []) if str(m).strip()]
    active_base = str(cfg.get("base_url") or "").strip()
    provider_models[provider] = {
        "model": active_model,
        "available": active_available,
        "base_url": active_base,
    }
    clean = {
        "api_key": active_key,
        "provider": provider,
        "provider_keys": provider_keys,
        "provider_models": provider_models,
        "model": active_model,
        "language": str(cfg.get("language") or "fa"),
        "output_dir": str(cfg.get("output_dir") or ""),
        "proxy": str(cfg.get("proxy") or ""),
        "base_url": str(cfg.get("base_url") or ""),
        "available_models": active_available,
        "window": {
            k: int(v) for k, v in (cfg.get("window") or {}).items()
            if k in ("width", "height", "x", "y") and isinstance(v, (int, float))
        } if isinstance(cfg.get("window"), dict) else {},
        "font_size": str(cfg.get("font_size") or "medium"),
        "reminder_enabled": bool(cfg.get("reminder_enabled")),
        "reminder_time": str(cfg.get("reminder_time") or "20:00"),
        "reminder_shown_date": str(cfg.get("reminder_shown_date") or "").strip(),
        "plan_daily_cards": max(1, min(200, _safe_int(cfg.get("plan_daily_cards"), 20))),
        "plan_daily_minutes": max(5, min(480, _safe_int(cfg.get("plan_daily_minutes"), 30))),
        "tts_engine": normalize_tts_engine(cfg.get("tts_engine")),
        "tts_voices": normalize_tts_voices(cfg.get("tts_voices")),
        "voice_stt_engine": normalize_voice_stt_engine(cfg.get("voice_stt_engine")),
        "auto_read_enabled": bool(cfg.get("auto_read_enabled")),
        "auto_read_results": bool(cfg.get("auto_read_results", True)),
        "auto_read_quiz_qa": bool(cfg.get("auto_read_quiz_qa")),
        "daily_greeting_enabled": bool(cfg.get("daily_greeting_enabled", True)),
        "daily_greeting_date": str(cfg.get("daily_greeting_date") or "").strip(),
        "welcome_ack": bool(cfg.get("welcome_ack")),
        "user_name": " ".join(str(cfg.get("user_name") or "").split())[:40],
        "last_seen_version": str(cfg.get("last_seen_version") or "").strip()[:32],
        "gamma_api_key": str(cfg.get("gamma_api_key") or "").strip(),
        "snow_theme_enabled": bool(cfg.get("snow_theme_enabled", True)),
        "cursor_pack": str(cfg.get("cursor_pack") or DEFAULT_CURSOR_PACK).strip().lower()
        if str(cfg.get("cursor_pack") or DEFAULT_CURSOR_PACK).strip().lower() in CURSOR_PACKS else DEFAULT_CURSOR_PACK,
    }
    tmp.write_text(json.dumps(clean, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)
    try:
        if os.name == "posix":
            os.chmod(path, 0o600)
    except OSError:
        pass


def output_dir() -> Path:
    """Return the directory where generated study files are saved."""
    cfg = load_config()
    raw = str(cfg.get("output_dir") or "").strip()
    base = Path(raw).expanduser() if raw else data_dir() / "outputs"
    base.mkdir(parents=True, exist_ok=True)
    return base


OUTPUT_CATEGORIES = {
    "quiz": "آزمون‌ها",
    "flashcards": "فلش‌کارت‌ها",
    "summary": "خلاصه‌ها",
    "translation": "ترجمه",
    "study_guide": "کمک‌آموزشی",
    "presentation": "پاورپوینت‌ها",
    "podcast": "پادکست‌ها",
    "plan": "برنامه مطالعه",
    "other": "سایر",
}


def safe_folder_name(name: str, fallback: str = "بدون-منبع") -> str:
    text = str(name or "").strip()
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", text)
    text = re.sub(r"\s+", " ", text).strip(" .")
    text = text[:80].strip(" .")
    return text or fallback


def ensure_output_structure() -> Path:
    """Create every section folder inside the output directory."""
    base = output_dir()
    for folder_name in OUTPUT_CATEGORIES.values():
        (base / folder_name).mkdir(parents=True, exist_ok=True)
    return base


def resolve_export_dir(category: str = "other", source_title: str = "") -> Path:
    """Return (and create) output/<section>/<source>/ for a section export."""
    ensure_output_structure()
    key = str(category or "other").strip().lower()
    folder_name = OUTPUT_CATEGORIES.get(key)
    if not folder_name:
        if key in OUTPUT_CATEGORIES.values():
            folder_name = key
        else:
            folder_name = OUTPUT_CATEGORIES["other"]
    folder = output_dir() / folder_name
    title = str(source_title or "").strip()
    if title:
        folder = folder / safe_folder_name(title)
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def mask_key(key: str) -> str:
    if not key:
        return ""
    if len(key) <= 8:
        return "*" * len(key)
    return f"{key[:4]}…{key[-4:]}"
