"""Local HTTP server and JSON API for LeCat."""

from __future__ import annotations

import base64
import io
import json
import mimetypes
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import traceback
import urllib.parse
import urllib.request
import uuid
import webbrowser
import zipfile
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import presentation, prompts, tinyava, updater
from .card_import import CardImportError, parse_cards_file
from .config import (
    APP_NAME,
    APP_DISPLAY_NAME,
    APP_VERSION,
    IS_TEST_BUILD,
    DEFAULT_MODEL,
    DEFAULT_TTS_ENGINE,
    DEFAULT_VOICE_STT_ENGINE,
    OUTPUT_CATEGORIES,
    PROVIDER_DEFAULT_MODELS,
    PROVIDER_LABELS,
    PROVIDERS,
    TTS_ENGINES,
    app_root,
    data_dir,
    ensure_output_structure,
    load_config,
    mask_key,
    normalize_provider,
    normalize_tts_engine,
    normalize_tts_voices,
    normalize_voice_stt_engine,
    output_dir,
    provider_default_base_url,
    provider_default_model,
    resolve_export_dir,
    save_config,
)
from .db import Database, OCR_PIPELINE_VERSION, now_iso
from .exporter import ExportError, export_cards, export_markdown, slugify, unique_path
from .extractor import (SUPPORTED_EXTENSIONS, ExtractionError, assess_text_quality, clean_text, extract_file, render_pdf_page)
from .gemini import GeminiClient, GeminiError, history_to_contents
from .providers import AnthropicClient, OpenAICompatClient
from .retrieval import build_chat_context
from .srs import review_card
from .stt import (
    cancel_local_model_download,
    delete_local_model,
    local_model_status,
    release_local_model,
    local_model_path,
    start_local_model_download,
    transcribe_audio,
    warmup_local_model,
)
from .timeutil import IRAN_TZ, iran_day_iso, now_iran, today_iran, to_iran
from .tts import (
    EDGE_DEFAULT_VOICE,
    TINYAVA_VOICES,
    cleanup_tts_cache_dir,
    clear_ai_tts_cache,
    clear_audio_cache,
    detect_ai_tts,
    list_edge_voices,
    podcast_line_speech,
    podcast_speakers,
    synthesize_ai_tts,
    synthesize_edge_tts,
    synthesize_tts,
)

MAX_UPLOAD_BYTES = 200 * 1024 * 1024
MAX_JSON_BYTES = 400 * 1024 * 1024
SESSION_SUMMARY_SYSTEM = (
    "تو دستیار مطالعه LeCat هستی. گفتگوهای درسی بین کاربر و دستیار را به فارسی، کوتاه و منظم خلاصه کن. "
    "موضوع اصلی، نکات کلیدی و نتیجه‌گیری را در چند بند یا فهرست کوتاه بنویس. "
    "از کلی‌گویی پرهیز کن و چیزی از خودت اضافه نکن."
)


def _open_folder_in_explorer(target: Path, select_file: bool = False) -> None:
    """Open a folder in the system file manager (reliable with spaces/Persian names)."""
    target = Path(target)
    if target.is_file():
        target = target.parent
    if os.name == "nt":
        os.startfile(str(target))  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(target)])
    else:
        subprocess.Popen(["xdg-open", str(target)])


def _validate_output_path(target: Path) -> Path:
    base = output_dir().resolve()
    resolved = Path(target).resolve()
    try:
        resolved.relative_to(base)
    except ValueError as exc:
        raise ValueError("مسیر انتخاب‌شده خارج از پوشه خروجی برنامه است.") from exc
    return resolved


def _clamp_int(value, low: int, high: int, default: int) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        n = default
    return max(low, min(high, n))


def _log_error(context: str, exc: Exception) -> None:
    """Append unexpected errors to a local log file (windowed builds hide stderr)."""
    try:
        folder = data_dir() / "logs"
        folder.mkdir(parents=True, exist_ok=True)
        with open(folder / "lecat.log", "a", encoding="utf-8") as fh:
            fh.write(f"[{now_iso()}] {context}: {type(exc).__name__}: {exc}\n")
            fh.write(traceback.format_exc())
            fh.write("\n")
    except Exception:
        pass


def _build_dashboard(db: Database) -> dict:
    history = db.review_history()
    today = today_iran()
    day_counts: dict[str, int] = {}
    for row in history:
        local_day = iran_day_iso(row.get("reviewed_at"))
        if not local_day:
            continue
        day_counts[local_day] = day_counts.get(local_day, 0) + 1
    weekly = []
    # Current week from Saturday (right in RTL) to Friday.
    days_since_saturday = (today.weekday() - 5) % 7
    week_start = today - timedelta(days=days_since_saturday)
    for offset in range(7):
        day = week_start + timedelta(days=offset)
        iso = day.isoformat()
        weekly.append({"date": iso, "count": day_counts.get(iso, 0)})
    # Current daily streak: counts today if studied, else starts from yesterday if studied.
    anchor = today if today.isoformat() in day_counts else (today - timedelta(days=1))
    streak = 0
    cursor = anchor
    while cursor.isoformat() in day_counts and day_counts[cursor.isoformat()] > 0:
        streak += 1
        cursor -= timedelta(days=1)
    return {
        "streak": streak,
        "reviewed_today": day_counts.get(today.isoformat(), 0),
        "total_reviews": len(history),
        "weekly": weekly,
        "cards": db.cards_stats(),
        "quizzes": db.quiz_stats(),
        "recent_quizzes": db.quiz_results(limit=10),
        "wrong_questions": len(db.list_wrong_questions()),
        "data": db.data_stats(),
    }


def _parse_local_day(value) -> str | None:
    return iran_day_iso(value)


def _build_plan(db: Database) -> dict:
    cfg = load_config()
    now = now_iran()
    today = now.date()
    today_iso = today.isoformat()
    day_counts: dict[str, int] = {}
    for row in db.review_history():
        day_iso = _parse_local_day(row.get("reviewed_at"))
        if day_iso:
            day_counts[day_iso] = day_counts.get(day_iso, 0) + 1
    overdue = 0
    today_due = 0
    due_by_day: dict[str, int] = {}
    for raw in db.card_due_dates():
        try:
            due = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
            due = to_iran(due)
        except Exception:
            continue
        due_day = due.date()
        if due <= now:
            # Due right now (including overdue cards from previous days).
            today_due += 1
            if due_day < today:
                overdue += 1
        elif due_day > today:
            day_iso = due_day.isoformat()
            due_by_day[day_iso] = due_by_day.get(day_iso, 0) + 1
        # Cards due later today are not counted as due yet.
    week_start = today - timedelta(days=(today.weekday() - 5) % 7)  # Saturday
    days = []
    for offset in range(7):
        day = week_start + timedelta(days=offset)
        iso = day.isoformat()
        if day == today:
            due_count = today_due
        elif day > today:
            due_count = due_by_day.get(iso, 0)
        else:
            due_count = 0
        days.append({
            "date": iso,
            "due": due_count,
            "reviewed": day_counts.get(iso, 0),
            "is_today": day == today,
        })
    goal_cards = max(1, min(200, int(cfg.get("plan_daily_cards") or 20)))
    goal_minutes = max(5, min(480, int(cfg.get("plan_daily_minutes") or 30)))
    reviewed_today = day_counts.get(today_iso, 0)
    return {
        "today": {
            "date": today_iso,
            "due": today_due,
            "overdue": overdue,
            "reviewed": reviewed_today,
            "goal_cards": goal_cards,
            "goal_minutes": goal_minutes,
            "percent": min(100, round((reviewed_today / goal_cards) * 100)) if goal_cards else 0,
        },
        "days": days,
        "week_start": week_start.isoformat(),
        "week_due": sum(d["due"] for d in days),
        "reminder": {
            "enabled": bool(cfg.get("reminder_enabled")),
            "time": str(cfg.get("reminder_time") or "20:00"),
            "shown_date": str(cfg.get("reminder_shown_date") or "").strip(),
        },
    }


def _public_settings() -> dict:
    cfg = load_config()
    try:
        current_output = str(output_dir())
    except Exception:
        current_output = str(data_dir() / "outputs")
    provider = normalize_provider(cfg.get("provider"))
    online_provider = provider
    if provider == "ollama":
        saved_keys = cfg.get("provider_keys") if isinstance(cfg.get("provider_keys"), dict) else {}
        online_provider = next(
            (p for p in PROVIDERS if p != "ollama" and str(saved_keys.get(p) or "").strip()),
            "gemini",
        )
    saved_provider_keys = cfg.get("provider_keys") if isinstance(cfg.get("provider_keys"), dict) else {}
    gemini_key = (cfg.get("api_key") if provider == "gemini" else "") or saved_provider_keys.get("gemini") or ""
    return {
        "has_key": bool(cfg.get("api_key")),
        "has_gemini_key": bool(str(gemini_key).strip()),
        "key_masked": mask_key(cfg.get("api_key", "")),
        "provider": provider,
        "provider_label": PROVIDER_LABELS.get(provider, provider),
        "online_provider": online_provider,
        "online_provider_label": PROVIDER_LABELS.get(online_provider, online_provider),
        "needs_key": provider != "ollama",
        "model": cfg.get("model", ""),
        "data_dir": str(data_dir()),
        "output_dir": current_output,
        "default_output_dir": str(data_dir() / "outputs"),
        "proxy": cfg.get("proxy", ""),
        "base_url": cfg.get("base_url", ""),
        "available_models": cfg.get("available_models") or [],
        "font_size": cfg.get("font_size", "medium"),
        "reminder_enabled": bool(cfg.get("reminder_enabled")),
        "reminder_time": cfg.get("reminder_time", "20:00"),
        "reminder_shown_date": cfg.get("reminder_shown_date", ""),
        "plan_daily_cards": cfg.get("plan_daily_cards", 20),
        "plan_daily_minutes": cfg.get("plan_daily_minutes", 30),
        "tts_engine": cfg.get("tts_engine", DEFAULT_TTS_ENGINE),
        "tts_voices": cfg.get("tts_voices") or normalize_tts_voices({}),
        "voice_stt_engine": "local",
        "auto_read_enabled": bool(cfg.get("auto_read_enabled")),
        "auto_read_results": bool(cfg.get("auto_read_results", True)),
        "auto_read_quiz_qa": bool(cfg.get("auto_read_quiz_qa")),
        "daily_greeting_enabled": bool(cfg.get("daily_greeting_enabled", True)),
        "daily_greeting_date": str(cfg.get("daily_greeting_date") or "").strip(),
        "welcome_ack": bool(cfg.get("welcome_ack")),
        "user_name": str(cfg.get("user_name") or "").strip(),
        "last_seen_version": str(cfg.get("last_seen_version") or "").strip(),
        "has_gamma_key": bool(cfg.get("gamma_api_key")),
        "gamma_key_masked": mask_key(cfg.get("gamma_api_key", "")),
        "snow_theme_enabled": bool(cfg.get("snow_theme_enabled", True)),
        "cursor_pack": cfg.get("cursor_pack", "kitty"),
        "version": APP_VERSION,
        "app_name": APP_NAME,
        "app_display_name": APP_DISPLAY_NAME,
        "test_build": IS_TEST_BUILD,
    }


def _selected_podcast_voice() -> str:
    """Selected Edge-TTS voice used to choose the gender-matched podcast voices."""
    cfg = load_config()
    voices = normalize_tts_voices(cfg.get("tts_voices"))
    return str(voices.get("edge") or EDGE_DEFAULT_VOICE)


def _normalize_podcast_speakers(raw, selected_voice: str = "") -> dict:
    """Merge saved podcast speakers with safe defaults and Persian Edge voices."""
    defaults = podcast_speakers(selected_voice or _selected_podcast_voice())
    source = raw if isinstance(raw, dict) else {}
    speakers = {}
    for key in ("A", "B"):
        entry = source.get(key) if isinstance(source.get(key), dict) else {}
        base = defaults[key]
        name = str(entry.get("name") or base["name"]).strip()[:40] or base["name"]
        voice = str(entry.get("voice") or base["voice"]).strip()
        if not voice.startswith("fa-IR-"):
            voice = base["voice"]
        speakers[key] = {
            "name": name,
            "voice": voice,
            "gender": base["gender"],
            "cls": base["cls"],
        }
    return speakers


def _build_tts_status() -> dict:
    cfg = load_config()
    proxy = str(cfg.get("proxy") or "")
    edge_voices = list_edge_voices(proxy=proxy)
    ai_info = detect_ai_tts(cfg)
    tiny = tinyava.status()
    engines = {
        "edge": {
            "available": True,
            "label": "Edge-TTS",
            "voices": edge_voices,
        },
        "tinyava": {
            "available": bool(tiny.get("installed")),
            "label": "tiny-ava",
            "voices": [dict(v) for v in TINYAVA_VOICES],
        },
        "ai": {
            "available": bool(ai_info.get("available")),
            "label": ai_info.get("engine_label") or "هوش مصنوعی",
            "provider": ai_info.get("provider", ""),
            "provider_label": ai_info.get("provider_label", ""),
            "voices": ai_info.get("voices") or [],
            "models": ai_info.get("models") or [],
            "model": ai_info.get("model", ""),
            "reason": ai_info.get("reason", ""),
        },
    }
    return {
        "engine": cfg.get("tts_engine", DEFAULT_TTS_ENGINE),
        "voices": cfg.get("tts_voices") or normalize_tts_voices({}),
        "engines": engines,
        "tinyava": tiny,
        "ai": {
            "available": bool(ai_info.get("available")),
            "provider": ai_info.get("provider", ""),
            "provider_label": ai_info.get("provider_label", ""),
            "engine_label": ai_info.get("engine_label", ""),
            "models": ai_info.get("models") or [],
            "model": ai_info.get("model", ""),
            "reason": ai_info.get("reason", ""),
        },
    }


def _remember_model(model: str) -> None:
    """Persist the model that actually answered so settings shows the last used model."""
    used = str(model or "").strip()
    if used.startswith("models/"):
        used = used[len("models/"):]
    if not used:
        return
    try:
        cfg = load_config()
        if cfg.get("model") != used:
            cfg["model"] = used
            save_config(cfg)
    except Exception:
        pass


def _dir_bytes(path: Path) -> int:
    total = 0
    try:
        if not path.exists():
            return 0
        for item in path.rglob("*"):
            try:
                if item.is_file():
                    total += item.stat().st_size
            except OSError:
                continue
    except OSError:
        pass
    return total


def _storage_usage(db: Database) -> dict:
    root = data_dir()
    db_bytes = 0
    db_path = Path(db.path)
    for suffix in ("", "-wal", "-shm"):
        try:
            db_bytes += Path(str(db_path) + suffix).stat().st_size
        except OSError:
            pass
    uploads_bytes = _dir_bytes(root / "uploads")
    try:
        config_bytes = (root / "config.json").stat().st_size
    except OSError:
        config_bytes = 0
    total_bytes = _dir_bytes(root)
    other_bytes = max(0, total_bytes - db_bytes - uploads_bytes - config_bytes)
    disk_total = 0
    disk_free = 0
    try:
        usage = shutil.disk_usage(root)
        disk_total = int(usage.total)
        disk_free = int(usage.free)
    except OSError:
        pass
    return {
        "total": total_bytes,
        "database": db_bytes,
        "uploads": uploads_bytes,
        "config": config_bytes,
        "other": other_bytes,
        "disk_total": disk_total,
        "disk_free": disk_free,
        "path": str(root),
    }


def _make_client(provider: str, api_key: str, model: str, *, proxy: str = "", base_url: str = "",
                 fallback_models: list[str] | None = None, on_model_used=None):
    provider = normalize_provider(provider)
    model = (model or "").strip() or provider_default_model(provider)
    if provider == "gemini":
        return GeminiClient(
            api_key, model, proxy=proxy, base_url=base_url,
            fallback_models=fallback_models or [], on_model_used=on_model_used,
        )
    if provider == "anthropic":
        return AnthropicClient(
            api_key, model, proxy=proxy, base_url=base_url,
            fallback_models=fallback_models or [], on_model_used=on_model_used,
        )
    return OpenAICompatClient(
        provider, api_key, model, proxy=proxy, base_url=base_url,
        fallback_models=fallback_models or [], on_model_used=on_model_used,
    )


def _client_from_config(api_key: str | None = None, model: str | None = None,
                        proxy: str | None = None, base_url: str | None = None):
    cfg = load_config()
    provider = normalize_provider(cfg.get("provider"))
    return _make_client(
        provider,
        api_key if api_key is not None else cfg.get("api_key", ""),
        model or cfg.get("model", ""),
        proxy=proxy if proxy is not None else cfg.get("proxy", ""),
        base_url=base_url if base_url is not None else cfg.get("base_url", ""),
        fallback_models=cfg.get("available_models") or [],
        on_model_used=_remember_model,
    )


def _gemini_client_from_config(cfg: dict | None = None):
    cfg = cfg or load_config()
    if normalize_provider(cfg.get("provider")) == "gemini":
        return _client_from_config()
    keys = cfg.get("provider_keys") if isinstance(cfg.get("provider_keys"), dict) else {}
    gemini_key = str(keys.get("gemini") or "").strip()
    if not gemini_key:
        raise GeminiError(
            "این قابلیت با Gemini انجام می‌شود؛ کلید Gemini را ذخیره کن یا سرویس‌دهنده را روی Gemini بگذار."
        )
    gemini_models = (cfg.get("provider_models") or {}).get("gemini") or {}
    gemini_model = str(gemini_models.get("model") or DEFAULT_MODEL)
    return _make_client("gemini", gemini_key, gemini_model, proxy=cfg.get("proxy", ""),
                        on_model_used=_remember_model)


def _validate_output_dir(raw: str) -> str:
    text = str(raw or "").strip()
    if not text:
        return ""
    path = Path(text).expanduser()
    if path.exists() and not path.is_dir():
        raise ValueError("مسیر انتخاب‌شده یک پوشه نیست.")
    try:
        path.mkdir(parents=True, exist_ok=True)
    except Exception as exc:
        raise ValueError(f"ساخت پوشه ناموفق بود: {exc}") from exc
    probe = path / ".lecat-write-test"
    try:
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
    except Exception as exc:
        raise ValueError(f"اجازه نوشتن در این پوشه وجود ندارد: {exc}") from exc
    return str(path.resolve())


def _suggest_model(available_ids: list[str], current: str = "") -> str:
    if current and current in available_ids:
        return current
    if not available_ids:
        return current

    def rank(model_id: str) -> tuple:
        low = model_id.lower()
        if "flash" in low and "lite" in low:
            r = 1
        elif "flash" in low and "preview" not in low:
            r = 0
        elif "flash" in low:
            r = 2
        elif "pro" in low:
            r = 4
        else:
            r = 3
        preview = 1 if ("preview" in low or "exp" in low) else 0
        return (r, preview, model_id)

    return sorted(available_ids, key=rank)[0]


def _suggest_provider_model(provider: str, ids: list[str], current: str = "") -> str:
    if not ids:
        return current
    if current and current in ids:
        return current
    if provider == "gemini":
        return _suggest_model(ids, current)
    if provider == "anthropic":
        def rank_anthropic(model_id: str) -> tuple:
            low = model_id.lower()
            return (
                0 if "sonnet" in low else 1,
                1 if ("preview" in low or "exp" in low or "legacy" in low) else 0,
                len(low), low,
            )
        return sorted(ids, key=rank_anthropic)[0]
    if provider == "requesty":
        for preferred in ("google/gemma-4-31b-it",):
            if preferred in ids:
                return preferred
        return ids[0]
    if provider == "tokenrouter":
        preferred = "deepseek/deepseek-v4.1-flash-1214-free"
        if preferred in ids:
            return preferred
        free_ids = [m for m in ids if "free" in m.lower()]
        if free_ids:
            return sorted(free_ids)[0]
        return ids[0]
    if provider == "freepi":
        if "deepseek-v4.1-flash" in ids:
            return "deepseek-v4.1-flash"
        return ids[0]
    if provider == "megaseek":
        if "deepseek-v4.1-flash" in ids:
            return "deepseek-v4.1-flash"
        free_ids = [m for m in ids if "flash" in m.lower() or "free" in m.lower()]
        if free_ids:
            return sorted(free_ids)[0]
        return ids[0]
    if provider == "ollama":
        # Local models are fully dynamic; keep the first local model if saved one is missing.
        return current if current in ids else ids[0]

    def rank(model_id: str) -> tuple:
        low = model_id.lower()
        if provider == "openrouter":
            return (0 if low.endswith(":free") else 1,
                    0 if ("flash" in low or "mini" in low) else 1,
                    len(low), low)
        if provider == "openai":
            return (0 if ("mini" in low or "4o" in low) else 1,
                    0 if ("preview" not in low and "audio" not in low) else 1,
                    len(low), low)
        return (len(low), low)

    return sorted(ids, key=rank)[0]


KEY_PREFIX_HINTS = [
    ("sk-or-", "openrouter"),
    ("sk-ant-", "anthropic"),
    ("gsk_", "groq"),
    ("xai-", "xai"),
    ("AIza", "gemini"),
    ("rqsty-sk-", "requesty"),
    ("msk-", "megaseek"),
    ("ms-live-", "megaseek"),
]
KEY_PROBE_ORDER = ["openai", "deepseek", "openrouter", "requesty", "groq", "xai", "mistral", "gemini", "anthropic", "megaseek"]


def _key_probe_order(api_key: str) -> list[str]:
    key = (api_key or "").strip()
    hinted = [provider for prefix, provider in KEY_PREFIX_HINTS if key.startswith(prefix)]
    if key.startswith("sk-ant-"):
        hinted = ["anthropic"]
    elif key.startswith("sk-or-"):
        hinted = ["openrouter"]
    order = hinted + [p for p in KEY_PROBE_ORDER if p not in hinted]
    return order


def _detect_provider_for_key(api_key: str, proxy: str = "", base_url: str = "") -> dict:
    """Detect which online provider an API key belongs to by probing model lists."""
    key = (api_key or "").strip()
    if len(key) < 8:
        raise ValueError("کلید API معتبر نیست؛ کلید کامل را وارد کن.")
    attempts: list[tuple[str, str]] = []
    if base_url:
        attempts.append(("openai", base_url))
    for provider in _key_probe_order(key):
        attempts.append((provider, ""))
    seen: set[tuple[str, str]] = set()
    for provider, custom_base in attempts:
        if (provider, custom_base) in seen:
            continue
        seen.add((provider, custom_base))
        try:
            client = _make_client(
                provider, key, provider_default_model(provider),
                proxy=proxy, base_url=custom_base,
            )
            try:
                client.timeout = 8
            except Exception:
                pass
            models = client.list_models()
            if not models:
                continue
            ids = [m["id"] for m in models]
            suggested = _suggest_provider_model(provider, ids, "")
            return {
                "ok": True,
                "provider": provider,
                "provider_label": PROVIDER_LABELS.get(provider, provider),
                "models": models,
                "suggested_model": suggested,
            }
        except Exception:
            continue
    raise GeminiError("کلید API شناسایی نشد. مطمئن شو کلید معتبر است و اتصال اینترنت برقرار است.")


def _search_everything(db: Database, raw_query: str) -> dict:
    query = re.sub(r"\s+", " ", (raw_query or "").strip())
    results = {"sources": [], "cards": [], "sessions": []}
    if len(query) < 2:
        return {"query": query, "results": results, "total": 0}
    escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    pattern = f"%{escaped}%"

    def snippet(text: str, radius: int = 70) -> str:
        clean = re.sub(r"\s+", " ", text or "").strip()
        idx = clean.lower().find(query.lower())
        if idx < 0:
            return clean[: radius * 2]
        start = max(0, idx - radius)
        end = min(len(clean), idx + len(query) + radius)
        return ("…" if start > 0 else "") + clean[start:end] + ("…" if end < len(clean) else "")

    with db._lock, db._connect() as conn:
        src_rows = conn.execute(
            """SELECT s.id AS source_id, s.title, p.page, p.text
               FROM source_pages p JOIN sources s ON s.id = p.source_id
               WHERE p.text LIKE ? ESCAPE '\\' OR s.title LIKE ? ESCAPE '\\'
               ORDER BY s.created_at DESC, p.page LIMIT 12""",
            (pattern, pattern),
        ).fetchall()
        for row in src_rows:
            results["sources"].append({
                "source_id": row["source_id"],
                "title": row["title"],
                "page": row["page"],
                "snippet": snippet(row["text"] or row["title"]),
            })
        card_rows = conn.execute(
            """SELECT id, front, back, tags FROM cards
               WHERE front LIKE ? ESCAPE '\\' OR back LIKE ? ESCAPE '\\' OR tags LIKE ? ESCAPE '\\'
               ORDER BY id DESC LIMIT 10""",
            (pattern, pattern, pattern),
        ).fetchall()
        for row in card_rows:
            results["cards"].append({
                "id": row["id"], "front": row["front"], "back": row["back"], "tags": row["tags"],
            })
        sess_rows = conn.execute(
            """SELECT s.id AS session_id, s.title, m.content
               FROM messages m JOIN sessions s ON s.id = m.session_id
               WHERE m.content LIKE ? ESCAPE '\\' OR s.title LIKE ? ESCAPE '\\'
               ORDER BY m.id DESC LIMIT 10""",
            (pattern, pattern),
        ).fetchall()
        seen_sessions = set()
        for row in sess_rows:
            if row["session_id"] in seen_sessions:
                continue
            seen_sessions.add(row["session_id"])
            results["sessions"].append({
                "session_id": row["session_id"],
                "title": row["title"] or "گفتگوی بدون عنوان",
                "snippet": snippet(row["content"] or row["title"]),
            })
    total = sum(len(v) for v in results.values())
    return {"query": query, "results": results, "total": total}


def _build_backup_bytes(db: Database) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as archive:
        db_path = Path(db.path)
        if db_path.exists():
            archive.write(db_path, "lecat.db")
        cfg = load_config()
        safe_cfg = dict(cfg)
        safe_cfg["api_key"] = ""
        safe_cfg["provider_keys"] = {k: "" for k in (cfg.get("provider_keys") or {})}
        safe_cfg["gamma_api_key"] = ""
        archive.writestr("config.json", json.dumps(safe_cfg, ensure_ascii=False, indent=2))
        uploads = data_dir() / "uploads"
        if uploads.exists():
            for file in uploads.rglob("*"):
                if file.is_file():
                    rel = file.relative_to(uploads).as_posix()
                    archive.write(file, f"uploads/{rel}")
        manifest = {
            "app": APP_NAME,
            "version": APP_VERSION,
            "created_at": now_iso(),
            "has_db": db_path.exists(),
        }
        archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
    return buf.getvalue()


def _make_snippet(text: str, query: str, radius: int = 70) -> str:
    clean = re.sub(r"\s+", " ", text or "").strip()
    idx = clean.lower().find((query or "").lower())
    if idx < 0:
        return clean[: radius * 2]
    start = max(0, idx - radius)
    end = min(len(clean), idx + len(query) + radius)
    return ("…" if start > 0 else "") + clean[start:end] + ("…" if end < len(clean) else "")


def _fs_roots() -> list[dict]:
    roots: list[dict] = []
    home = Path.home()
    if os.name == "nt":
        letters: list[str] = []
        try:
            import ctypes

            mask = ctypes.windll.kernel32.GetLogicalDrives()
            for idx in range(26):
                if mask & (1 << idx):
                    letters.append(chr(ord("A") + idx))
        except Exception:
            letters = []
        if not letters:
            for code in range(ord("A"), ord("Z") + 1):
                letter = chr(code)
                try:
                    if os.path.exists(f"{letter}:\\"):
                        letters.append(letter)
                except OSError:
                    continue
        for letter in letters:
            roots.append({"name": f"درایو {letter}", "path": f"{letter}:\\"})
        try:
            if home.exists():
                roots.append({"name": "پوشه کاربری", "path": str(home)})
        except Exception:
            pass
    else:
        roots.append({"name": "ریشه /", "path": "/"})
        try:
            if home.exists():
                roots.append({"name": "پوشه کاربری", "path": str(home)})
        except Exception:
            pass
    seen = set()
    unique = []
    for root in roots:
        key = root["path"].lower()
        if key not in seen:
            seen.add(key)
            unique.append(root)
    return unique


def _fs_list(raw_path: str) -> dict:
    roots = _fs_roots()
    raw = (raw_path or "").strip().strip('"')
    if not raw:
        return {"path": "", "parent": None, "entries": [], "roots": roots, "home": str(Path.home())}
    path = Path(raw).expanduser()
    try:
        path = path.resolve()
    except Exception:
        pass
    if not path.exists() or not path.is_dir():
        raise ValueError("پوشه پیدا نشد یا قابل دسترسی نیست.")
    entries = []
    try:
        for child in path.iterdir():
            try:
                if child.is_dir():
                    entries.append({"name": child.name, "path": str(child)})
            except OSError:
                continue
    except PermissionError as exc:
        raise ValueError("دسترسی به این پوشه مجاز نیست.") from exc
    entries.sort(key=lambda e: e["name"].casefold())
    parent = str(path.parent) if path.parent != path else None
    return {"path": str(path), "parent": parent, "entries": entries, "roots": roots, "home": str(Path.home())}


def _fs_mkdir(parent_path: str, name: str) -> str:
    parent_raw = (parent_path or "").strip()
    if not parent_raw:
        raise ValueError("ابتدا یک پوشه یا درایو را باز کنید.")
    name = (name or "").strip()
    if not name or name in (".", "..") or any(ch in name for ch in ('/', '\\', ':', '*', '?', '"', '<', '>', '|')):
        raise ValueError("نام پوشه نامعتبر است.")
    parent = Path(parent_raw).expanduser()
    if not parent.exists() or not parent.is_dir():
        raise ValueError("پوشه مقصد پیدا نشد.")
    target = parent / name
    if target.exists():
        raise ValueError("پوشه‌ای با این نام از قبل وجود دارد.")
    try:
        target.mkdir(parents=False, exist_ok=False)
    except Exception as exc:
        raise ValueError(f"ساخت پوشه ناموفق بود: {exc}") from exc
    return str(target)


def _auto_count(action: str, sources: list[dict]) -> int:
    chars = sum(len(s.get("text") or "") for s in sources)
    if action == "flashcards":
        return _clamp_int(round(chars / 900) + 4, 8, 30, 12)
    return _clamp_int(round(chars / 1800) + 3, 5, 20, 8)


def _resolve_count(raw, action: str, sources: list[dict], low: int, high: int, default: int) -> int:
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return _auto_count(action, sources)
    try:
        number = int(float(raw))
    except (TypeError, ValueError):
        return _auto_count(action, sources)
    if number <= 0:
        return _auto_count(action, sources)
    return max(low, min(high, number))


def _load_sources_for_prompt(db: Database, source_ids: list, require: bool = True) -> list[dict]:
    ids: list[int] = []
    for raw in source_ids or []:
        try:
            ids.append(int(raw))
        except (TypeError, ValueError):
            continue
    result = []
    for sid in ids:
        src = db.get_source(sid)
        if not src:
            continue
        result.append({
            "id": src["id"],
            "title": src["title"],
            "filename": src["filename"],
            "text": db.get_source_text(sid),
        })
    if require and not result:
        raise ValueError("حداقل یک منبع انتخاب کنید.")
    return result


def _load_sources_with_pages(db: Database, source_ids: list) -> list[dict]:
    ids: list[int] = []
    for raw in source_ids or []:
        try:
            ids.append(int(raw))
        except (TypeError, ValueError):
            continue
    result = []
    for sid in ids:
        src = db.get_source(sid)
        if not src:
            continue
        result.append({
            "id": src["id"],
            "title": src["title"],
            "filename": src["filename"],
            "pages": db.get_pages(sid),
        })
    return result


def _validate_flashcards(data) -> list[dict]:
    if isinstance(data, dict):
        items = data.get("cards") or data.get("flashcards") or []
    elif isinstance(data, list):
        items = data
    else:
        items = []
    clean = []
    for item in items:
        if not isinstance(item, dict):
            continue
        front = str(item.get("front") or "").strip()
        back = str(item.get("back") or "").strip()
        if not front or not back:
            continue
        tags = item.get("tags") or []
        if isinstance(tags, list):
            tags = ", ".join(str(t).strip() for t in tags if str(t).strip())
        clean.append({"front": front, "back": back, "tags": str(tags).strip()})
    return clean


def _clean_question_type(raw) -> str:
    qtype = str(raw or "mcq").strip().lower().replace("-", "_").replace(" ", "_")
    aliases = {
        "multiple_choice": "mcq", "multiplechoice": "mcq", "choice": "mcq",
        "tf": "true_false", "truefalse": "true_false", "true/false": "true_false",
        "boolean": "true_false", "fill": "fill_blank", "fill_in_blank": "fill_blank",
        "blank": "fill_blank", "short": "short_answer", "shortanswer": "short_answer",
        "open": "short_answer", "long": "essay", "descriptive": "essay",
    }
    qtype = aliases.get(qtype, qtype)
    return qtype if qtype in ("mcq", "true_false", "fill_blank", "short_answer", "essay") else "mcq"


def _validate_quiz(data, mode: str = "mcq") -> dict:
    if not isinstance(data, dict):
        raise ValueError("ساختار آزمون نامعتبر است.")
    mode = str(mode or "mcq").strip().lower()
    title = str(data.get("title") or "آزمون LeCat").strip()
    raw_questions = data.get("questions") or []
    questions = []
    for q in raw_questions:
        if not isinstance(q, dict):
            continue
        question = str(q.get("question") or "").strip()
        explanation = str(q.get("explanation") or "").strip()
        qtype = _clean_question_type(q.get("type") or ("mcq" if mode == "mcq" else ""))
        if mode == "recall" and qtype in ("mcq", "true_false"):
            if "____" in question or "___" in question or "جای خالی" in question:
                qtype = "fill_blank"
            else:
                qtype = "short_answer"
        if not question:
            continue
        if qtype in ("mcq", "true_false"):
            options = [str(o).strip() for o in (q.get("options") or []) if str(o).strip()]
            if qtype == "true_false" and len(options) < 2:
                options = ["درست", "غلط"]
            answer_text = str(q.get("answer") or "").strip()
            try:
                answer_index = int(q.get("answer_index"))
            except (TypeError, ValueError):
                answer_index = -1
            if (answer_index < 0 or answer_index >= len(options)) and options:
                if answer_text:
                    for oi, opt in enumerate(options):
                        if opt.strip() == answer_text or answer_text in opt or opt in answer_text:
                            answer_index = oi
                            break
                if qtype == "true_false" and (answer_index < 0 or answer_index >= len(options)):
                    low = answer_text.strip().lower()
                    if low in ("true", "درست", "صحیح", "بله", "yes", "1"):
                        answer_index = 0
                    elif low in ("false", "غلط", "نادرست", "خیر", "no", "0"):
                        answer_index = 1
            if len(options) < 2 or answer_index < 0 or answer_index >= len(options):
                continue
            if not answer_text:
                answer_text = options[answer_index]
            questions.append({
                "type": qtype,
                "question": question,
                "options": options,
                "answer_index": answer_index,
                "answer": answer_text,
                "explanation": explanation,
            })
        else:
            answer_text = str(q.get("answer") or q.get("answer_text") or "").strip()
            if not answer_text:
                continue
            questions.append({
                "type": qtype,
                "question": question,
                "options": [],
                "answer_index": -1,
                "answer": answer_text,
                "explanation": explanation,
            })
    if not questions:
        raise ValueError("مدل سوالی تولید نکرد. دوباره تلاش کنید.")
    return {"title": title, "questions": questions}


def _normalize_answer_text(text: str) -> str:
    s = str(text or "").strip().lower()
    s = s.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))
    s = s.replace("ي", "ی").replace("ك", "ک").replace("ة", "ه").replace("ۀ", "ه")
    s = re.sub(r"[\u064B-\u065f\u0670\u0654\u200c\u200d]", "", s)
    s = re.sub(r"[^\w\u0600-\u06FF]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


class LeCatHandler(BaseHTTPRequestHandler):
    server_version = f"{APP_NAME}/{APP_VERSION}"
    protocol_version = "HTTP/1.0"

    @property
    def db(self) -> Database:
        return self.server.db  # type: ignore[attr-defined]

    @property
    def web_dir(self) -> Path:
        return self.server.web_dir  # type: ignore[attr-defined]

    def log_message(self, fmt: str, *args) -> None:  # quieter output
        if getattr(self.server, "debug", False):
            super().log_message(fmt, *args)

    # ---------------- response helpers ----------------
    def _send_bytes(self, status: int, body: bytes, content_type: str,
                    extra_headers: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        # Enable SharedArrayBuffer for multi-threaded ONNX Runtime Web (same-origin only app).
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("Cross-Origin-Embedder-Policy", "require-corp")
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, payload: dict | list) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send_bytes(status, body, "application/json; charset=utf-8", {"Cache-Control": "no-store"})

    def _error(self, status: int, message: str) -> None:
        self._json(status, {"ok": False, "error": message})

    def _read_json(self) -> dict:
        length_raw = self.headers.get("Content-Length") or "0"
        try:
            length = int(length_raw)
        except ValueError:
            length = 0
        if length > MAX_JSON_BYTES:
            raise ValueError("حجم درخواست بیش از حد مجاز است.")
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("بدنه درخواست JSON معتبر نیست.") from exc
        if not isinstance(data, dict):
            raise ValueError("بدنه درخواست باید یک آبجکت JSON باشد.")
        return data

    # ---------------- request origin / host guard ----------------
    def _allowed_host_headers(self) -> set[str]:
        port = self.server.server_address[1]
        names = {"127.0.0.1", "localhost"}
        bind_host = str(getattr(self.server, "bind_host", "") or "").strip().lower().strip("[]")
        if bind_host:
            names.add(bind_host)
        allowed = set()
        for name in names:
            if not name:
                continue
            host_part = f"[{name}]" if ":" in name else name
            allowed.add(f"{host_part}:{port}")
        return allowed

    def _check_request_security(self) -> bool:
        allowed_hosts = self._allowed_host_headers()
        host = str(self.headers.get("Host") or "").strip().lower()
        if host not in allowed_hosts:
            self._error(403, "درخواست از میزبان غیرمجاز رد شد.")
            return False
        origin = self.headers.get("Origin")
        if origin is not None:
            allowed_origins = {f"http://{h}" for h in allowed_hosts}
            if str(origin).strip().lower() not in allowed_origins:
                self._error(403, "درخواست از مبدأ غیرمجاز رد شد.")
                return False
        if self.command == "POST":
            length_raw = str(self.headers.get("Content-Length") or "").strip()
            has_body = False
            if length_raw:
                try:
                    has_body = int(length_raw) > 0
                except ValueError:
                    has_body = True
            elif self.headers.get("Transfer-Encoding"):
                has_body = True
            if has_body:
                ctype = str(self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
                if ctype != "application/json":
                    self._error(403, "درخواست‌های دارای بدنه باید از نوع application/json باشند.")
                    return False
        return True

    # ---------------- HTTP verbs ----------------
    def do_GET(self) -> None:
        if not self._check_request_security():
            return
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)
        try:
            if path.startswith("/tinyava-assets/"):
                self._serve_tinyava_asset(path[len("/tinyava-assets/"):])
            elif path.startswith("/api/"):
                self._handle_get(path, urllib.parse.parse_qs(parsed.query))
            else:
                self._serve_static(path)
        except (ValueError, ExtractionError, GeminiError, ExportError) as exc:
            self._error(400, str(exc))
        except Exception as exc:  # pragma: no cover - safety net
            _log_error(f"GET {path}", exc)
            traceback.print_exc()
            self._error(500, f"خطای داخلی سرور: {exc}")

    def do_HEAD(self) -> None:
        if not self._check_request_security():
            return
        self.do_GET()

    def do_POST(self) -> None:
        if not self._check_request_security():
            return
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)
        try:
            self._handle_post(path)
        except (ValueError, ExtractionError) as exc:
            self._error(400, str(exc))
        except GeminiError as exc:
            self._error(400, str(exc))
        except ExportError as exc:
            self._error(400, str(exc))
        except BrokenPipeError:
            pass
        except Exception as exc:  # pragma: no cover - safety net
            _log_error(f"POST {path}", exc)
            traceback.print_exc()
            self._error(500, f"خطای داخلی سرور: {exc}")

    def do_DELETE(self) -> None:
        if not self._check_request_security():
            return
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)
        try:
            self._handle_delete(path)
        except Exception as exc:  # pragma: no cover
            _log_error(f"DELETE {path}", exc)
            traceback.print_exc()
            self._error(500, f"خطای داخلی سرور: {exc}")

    # ---------------- static files ----------------
    def _serve_static(self, path: str) -> None:
        rel = "index.html" if path in ("", "/") else path.lstrip("/")
        base = self.web_dir.resolve()
        target = (self.web_dir / rel).resolve()
        try:
            target.relative_to(base)
        except ValueError:
            self._error(404, "یافت نشد")
            return
        if not target.is_file():
            self._error(404, "یافت نشد")
            return
        ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        if target.suffix.lower() in (".js", ".mjs"):
            ctype = "text/javascript"
        elif target.suffix.lower() == ".wasm":
            ctype = "application/wasm"
        elif target.suffix.lower() == ".css":
            ctype = "text/css"
        elif target.suffix.lower() == ".svg":
            ctype = "image/svg+xml"
        elif target.suffix.lower() == ".woff2":
            ctype = "font/woff2"
        elif target.suffix.lower() == ".woff":
            ctype = "font/woff"
        if ctype.startswith("text/") or ctype in ("application/json", "image/svg+xml"):
            ctype += "; charset=utf-8"
        self._send_bytes(200, target.read_bytes(), ctype, {"Cache-Control": "no-cache"})

    def _serve_tinyava_asset(self, name: str) -> None:
        target = tinyava.asset_path(name)
        if target is None:
            self._error(404, "فایل مدل صوتی آفلاین پیدا نشد.")
            return
        if target.suffix.lower() == ".tsv":
            ctype = "text/plain; charset=utf-8"
        else:
            ctype = "application/octet-stream"
        self._send_bytes(200, target.read_bytes(), ctype, {"Cache-Control": "no-cache"})

    # ---------------- GET API ----------------
    def _handle_get(self, path: str, query: dict) -> None:
        if path == "/api/health":
            self._json(200, {"ok": True, "app_name": APP_NAME, "version": APP_VERSION,
                             "test_build": IS_TEST_BUILD, "app_display_name": APP_DISPLAY_NAME})
            return
        if path == "/api/settings":
            self._json(200, {"ok": True, "settings": _public_settings()})
            return
        if path == "/api/settings/reveal-key":
            cfg = load_config()
            field = str((query.get("field") or [""])[0] or "").strip().lower()
            if field == "gamma":
                self._json(200, {"ok": True, "api_key": cfg.get("gamma_api_key", "")})
            else:
                self._json(200, {"ok": True, "api_key": cfg.get("api_key", "")})
            return
        if path == "/api/tts/status":
            self._json(200, {"ok": True, **_build_tts_status()})
            return
        if path == "/api/tts/tinyava/status":
            self._json(200, {"ok": True, "tinyava": tinyava.status()})
            return
        if path == "/api/voice/stt/status":
            cfg = load_config()
            self._json(200, {
                "ok": True,
                "engine": normalize_voice_stt_engine(cfg.get("voice_stt_engine")),
                "local": local_model_status(),
            })
            return
        if path == "/api/voice/stt/model":
            model_file = local_model_path()
            if model_file is None:
                self._error(404, "مدل تشخیص گفتار آفلاین هنوز دانلود نشده است.")
                return
            self._send_bytes(200, model_file.read_bytes(), "application/octet-stream", {"Cache-Control": "no-cache"})
            return
        if path == "/api/search":
            query = (query.get("q") or [""])[0]
            self._json(200, {"ok": True, **_search_everything(self.db, query)})
            return
        if path == "/api/plan":
            self._json(200, {"ok": True, "plan": _build_plan(self.db)})
            return
        if path == "/api/backup":
            data = _build_backup_bytes(self.db)
            filename = f"lecat-backup-{now_iran().strftime('%Y%m%d-%H%M%S')}.zip"
            self._send_bytes(200, data, "application/zip", {
                "Content-Disposition": f'attachment; filename="{filename}"',
                "Cache-Control": "no-store",
            })
            return
        if path == "/api/data/stats":
            self._json(200, {"ok": True, "stats": self.db.data_stats(),
                             "storage": _storage_usage(self.db)})
            return
        if path == "/api/exam-plans":
            self._json(200, {"ok": True, "plans": self.db.list_exam_plans()})
            return
        if path == "/api/output-files":
            base = ensure_output_structure()
            folder_to_category = {name: key for key, name in OUTPUT_CATEGORIES.items()}
            files = []
            try:
                entries = list(base.rglob("*"))
            except OSError:
                entries = []
            for entry in entries:
                try:
                    if not entry.is_file():
                        continue
                    st = entry.stat()
                except OSError:
                    continue
                if entry.name.startswith("~$") or entry.name.startswith(".~lock"):
                    continue
                rel = entry.relative_to(base).as_posix()
                folder_name = rel.split("/")[0] if "/" in rel else ""
                files.append({
                    "path": str(entry),
                    "rel_path": rel,
                    "name": entry.name,
                    "ext": entry.suffix.lower().lstrip("."),
                    "size": st.st_size,
                    "mtime": datetime.fromtimestamp(st.st_mtime, IRAN_TZ).isoformat(),
                    "folder": folder_name,
                    "category": folder_to_category.get(folder_name, "other"),
                })
            files.sort(key=lambda item: item["mtime"], reverse=True)
            self._json(200, {"ok": True, "base": str(base), "files": files[:500], "total": len(files)})
            return
        if path == "/api/studio-results":
            kind = str((query.get("kind") or [""])[0] or "").strip().lower()
            limit = _clamp_int((query.get("limit") or ["50"])[0], 1, 200, 50)
            self._json(200, {"ok": True, "results": self.db.list_studio_results(kind or None, limit)})
            return
        m_studio = re.fullmatch(r"/api/studio-results/(\d+)", path)
        if m_studio:
            item = self.db.get_studio_result(int(m_studio.group(1)))
            if not item:
                self._error(404, "خروجی ذخیره‌شده پیدا نشد.")
                return
            self._json(200, {"ok": True, "result": item})
            return
        if path == "/api/presentation/gamma/status":
            self._json(200, {"ok": True, "status": presentation.gamma_status()})
            return
        if path == "/api/update/check":
            force = str((query.get("force") or ["0"])[0]).lower() in ("1", "true", "yes")
            cfg = load_config()
            self._json(200, {"ok": True, "update": updater.check_updates(proxy=cfg.get("proxy", ""), force=force)})
            return
        if path == "/api/update/status":
            self._json(200, {"ok": True, "status": updater.download_status()})
            return
        m = re.fullmatch(r"/api/sources/(\d+)/ocr/pages/(\d+)/image", path)
        if m:
            src = self.db.get_source(int(m.group(1)))
            if not src:
                self._error(404, "منبع پیدا نشد.")
                return
            if src.get("kind") != "pdf":
                raise ValueError("تصویر صفحه فقط برای منابع PDF در دسترس است.")
            page_no = int(m.group(2))
            if page_no < 1 or page_no > int(src.get("pages_count") or 0):
                raise ValueError("شماره صفحه نامعتبر است.")
            png = render_pdf_page(src["stored_path"], page_no, scale=2.0)
            self._send_bytes(200, png, "image/png", {"Cache-Control": "private, max-age=600"})
            return
        if path == "/api/fs/list":
            raw_path = (query.get("path") or [""])[0]
            self._json(200, {"ok": True, **_fs_list(raw_path)})
            return
        if path == "/api/sources":
            self._json(200, {"ok": True, "sources": self.db.list_sources()})
            return
        m = re.fullmatch(r"/api/sources/(\d+)", path)
        if m:
            src = self.db.get_source(int(m.group(1)), with_pages=True)
            if not src:
                self._error(404, "منبع پیدا نشد.")
                return
            self._json(200, {"ok": True, "source": src})
            return
        if path == "/api/sessions":
            self._json(200, {"ok": True, "sessions": self.db.list_sessions()})
            return
        m = re.fullmatch(r"/api/sessions/(\d+)", path)
        if m:
            sid = int(m.group(1))
            session = self.db.get_session(sid)
            if not session:
                self._error(404, "گفتگو پیدا نشد.")
                return
            self._json(200, {"ok": True, "session": session, "messages": self.db.get_messages(sid)})
            return
        if path == "/api/notes":
            q = str((query.get("q") or [""])[0] or "").strip()
            self._json(200, {"ok": True, "notes": self.db.list_notes(q)})
            return
        if path == "/api/cards":
            cards = self.db.list_cards()
            self._json(200, {"ok": True, "cards": cards, "stats": self.db.cards_stats()})
            return
        if path == "/api/dashboard":
            self._json(200, {"ok": True, "dashboard": _build_dashboard(self.db)})
            return
        if path == "/api/wrong-questions":
            self._json(200, {"ok": True, "questions": self.db.list_wrong_questions()})
            return
        if path == "/api/quiz/results":
            limit = _clamp_int((query.get("limit") or ["50"])[0], 1, 200, 50)
            self._json(200, {"ok": True, "results": self.db.quiz_results(limit=limit)})
            return
        m = re.fullmatch(r"/api/quiz/results/(\d+)", path)
        if m:
            result = self.db.quiz_result(int(m.group(1)))
            if not result:
                self._error(404, "نتیجه آزمون پیدا نشد.")
                return
            self._json(200, {"ok": True, "result": result})
            return
        self._error(404, "مسیر API پیدا نشد.")

    # ---------------- POST API ----------------
    def _handle_post(self, path: str) -> None:
        if path == "/api/settings/reset":
            cfg = load_config()
            defaults = {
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
                "window": cfg.get("window") or {},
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
                "cursor_pack": "kitty",
            }
            save_config(defaults)
            self._json(200, {"ok": True, "settings": _public_settings()})
            return

        if path == "/api/backup/restore":
            body = self._read_json()
            content_b64 = body.get("content_base64") or ""
            if not content_b64:
                raise ValueError("فایل پشتیبان انتخاب نشده است.")
            try:
                raw = base64.b64decode(content_b64, validate=False)
            except Exception as exc:
                raise ValueError("فایل پشتیبان قابل خواندن نیست.") from exc
            if len(raw) > MAX_JSON_BYTES:
                raise ValueError("حجم فایل پشتیبان بیش از حد مجاز است.")
            try:
                archive = zipfile.ZipFile(io.BytesIO(raw))
            except zipfile.BadZipFile as exc:
                raise ValueError("فایل انتخاب‌شده یک فایل ZIP معتبر نیست.") from exc
            with archive:
                names = set(archive.namelist())
                if "lecat.db" not in names:
                    raise ValueError("فایل پشتیبان معتبر نیست: پایگاه‌داده lecat.db در آن پیدا نشد.")
                db_bytes = archive.read("lecat.db")
                tmp_path = Path(self.db.path).with_suffix(".restore.tmp")
                tmp_path.write_bytes(db_bytes)
                try:
                    conn = sqlite3.connect(str(tmp_path))
                    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                    conn.close()
                except Exception as exc:
                    tmp_path.unlink(missing_ok=True)
                    raise ValueError("پایگاه‌داده داخل فایل پشتیبان خراب است.") from exc
                if not {"sources", "cards", "sessions"} <= tables:
                    tmp_path.unlink(missing_ok=True)
                    raise ValueError("ساختار فایل پشتیبان با نسخه فعلی LeCat سازگار نیست.")
                uploads_dir = data_dir() / "uploads"
                if uploads_dir.exists():
                    shutil.rmtree(uploads_dir, ignore_errors=True)
                uploads_dir.mkdir(parents=True, exist_ok=True)
                for info in archive.infolist():
                    if info.is_dir() or not info.filename.startswith("uploads/"):
                        continue
                    safe_name = Path(info.filename).name
                    if not safe_name:
                        continue
                    (uploads_dir / safe_name).write_bytes(archive.read(info))
                with self.db._lock:
                    os.replace(tmp_path, self.db.path)
                    for suffix in ("-wal", "-shm"):
                        Path(str(self.db.path) + suffix).unlink(missing_ok=True)
                    self.db.ensure_schema()
                if "config.json" in names:
                    try:
                        backup_cfg = json.loads(archive.read("config.json").decode("utf-8"))
                        cur = load_config()
                        for key in ("model", "output_dir", "proxy", "base_url", "available_models", "font_size",
                                    "reminder_enabled", "reminder_time", "reminder_shown_date", "plan_daily_cards", "plan_daily_minutes",
                                    "tts_engine", "tts_voices", "voice_stt_engine", "auto_read_enabled", "auto_read_results", "auto_read_quiz_qa",
                                    "daily_greeting_enabled", "daily_greeting_date", "welcome_ack",
                                    "user_name", "last_seen_version", "provider", "provider_models"):
                            if key in backup_cfg and backup_cfg[key] is not None:
                                cur[key] = backup_cfg[key]
                        save_config(cur)
                        try:
                            ensure_output_structure()
                        except Exception:
                            pass
                    except Exception:
                        pass
            self._json(200, {
                "ok": True,
                "stats": self.db.data_stats(),
                "cards": self.db.cards_stats(),
                "settings": _public_settings(),
            })
            return

        if path == "/api/data/clear":
            body = self._read_json()
            do_sources = bool(body.get("sources"))
            do_cards = bool(body.get("cards"))
            do_sessions = bool(body.get("sessions"))
            if not (do_sources or do_cards or do_sessions):
                raise ValueError("هیچ موردی برای پاکسازی انتخاب نشده است.")
            removed: dict = {}
            if do_sources:
                paths = self.db.clear_sources()
                for stored in paths:
                    try:
                        Path(stored).unlink(missing_ok=True)
                    except OSError:
                        pass
                removed["sources"] = len(paths)
            if do_cards:
                removed["cards"] = self.db.clear_cards()
                self.db.clear_reviews()
            if do_sessions:
                removed["sessions"] = self.db.clear_sessions()
            if body.get("all"):
                self.db.clear_wrong_questions()
                self.db.clear_quiz_results()
                self.db.clear_exam_plans()
                self.db.clear_studio_results()
                self.db.clear_notes()
            self._json(200, {"ok": True, "removed": removed, "stats": self.db.data_stats()})
            return

        if path == "/api/tts":
            body = self._read_json()
            text = str(body.get("text") or "").strip()
            if not text:
                raise ValueError("متنی برای خواندن انتخاب نشده است.")
            cfg = load_config()
            engine = normalize_tts_engine(cfg.get("tts_engine"))
            requested_engine = str(body.get("engine") or "").strip().lower()
            if requested_engine:
                if requested_engine == "gemini":
                    requested_engine = "ai"
                elif requested_engine == "system":
                    requested_engine = "edge"
                if requested_engine not in TTS_ENGINES:
                    raise ValueError("موتور خواندن انتخاب‌شده معتبر نیست.")
                engine = requested_engine
            voices = cfg.get("tts_voices") or normalize_tts_voices({})
            voice = str(body.get("voice") or voices.get(engine) or "").strip()
            if engine == "tinyava":
                raise ValueError("صدای آفلاین tiny-ava در خود برنامه پخش می‌شود و از سرور استفاده نمی‌کند.")
            if engine == "edge":
                result = synthesize_edge_tts(text, voice=voice or EDGE_DEFAULT_VOICE,
                                             proxy=cfg.get("proxy", ""))
            else:
                result = synthesize_ai_tts(cfg, text, voice=voice)
            self._json(200, {
                "ok": True,
                "engine": engine,
                "voice": result.get("voice", voice),
                "mime": result.get("mime", "audio/mpeg"),
                "audio_base64": base64.b64encode(result["audio"]).decode("ascii"),
                "cached": bool(result.get("cached")),
                "truncated": bool(result.get("truncated")),
                "chars": result.get("chars", 0),
            })
            return

        if path == "/api/tts/tinyava/download":
            self._json(200, {"ok": True, "tinyava": tinyava.start_download()})
            return

        if path == "/api/tts/tinyava/cancel":
            self._json(200, {"ok": True, "tinyava": tinyava.cancel_download()})
            return

        if path == "/api/tts/tinyava/delete":
            try:
                status = tinyava.delete_model()
            except RuntimeError as exc:
                raise ValueError(str(exc)) from exc
            self._json(200, {"ok": True, "tinyava": status})
            return

        if path == "/api/presentation/export":
            body = self._read_json()
            deck = body.get("presentation") if isinstance(body.get("presentation"), dict) else {}
            if not deck or not isinstance(deck.get("slides"), list) or not deck["slides"]:
                raise ValueError("اسلایدی برای ذخیره وجود ندارد.")
            title = str(body.get("title") or deck.get("title") or "پاورپوینت LeCat").strip()
            source_title = str(body.get("source_title") or "").strip()
            saved = presentation.export_presentation(deck, title, source_title=source_title)
            self._json(200, {
                "ok": True, "path": str(saved), "filename": saved.name,
                "folder": str(saved.parent),
            })
            return

        if path == "/api/presentation/gamma/start":
            body = self._read_json()
            cfg = load_config()
            gamma_key = str(body.get("gamma_api_key") or "").strip()
            if gamma_key:
                cfg["gamma_api_key"] = gamma_key
                save_config(cfg)
            api_key = str(cfg.get("gamma_api_key") or "").strip()
            if not api_key:
                raise ValueError("برای ساخت با Gamma.app اول کلید API گاما را وارد کن؛ یا از «ساخت پاورپوینت در LeCat» استفاده کن.")
            sources = _load_sources_for_prompt(self.db, body.get("source_ids") or [], require=False)
            instruction = str(body.get("instruction") or "").strip()
            topic = str(body.get("topic") or "").strip()
            if not sources and not instruction and not topic:
                raise ValueError("برای ساخت پاورپوینت با Gamma بدون منبع، موضوع یا توضیح پاورپوینت را وارد کن.")
            num_cards = _clamp_int(body.get("num_cards"), 1, 10, 8)
            if sources:
                source_title = sources[0]["title"] if len(sources) == 1 else "چند-منبع"
                context = prompts.build_source_context(sources, max_total_chars=14000)
                focus_lines = []
                if topic:
                    focus_lines.append(f"موضوع/تمرکز پاورپوینت: {topic}")
                if instruction:
                    focus_lines.append(f"دستور کاربر: {instruction}")
                focus = "\n".join(focus_lines) or "دستور کاربر: ساختار منظم با مقدمه، مفاهیم کلیدی، مثال و جمع‌بندی"
                prompt = (
                    f"یک پاورپوینت آموزشی کامل به زبان فارسی درباره «{source_title}» بساز.\n"
                    f"{focus}\n\n"
                    f"محتوای منبع:\n{context}"
                )
                default_title = f"پاورپوینت - {source_title}"
            else:
                source_title = "بدون منبع"
                theme = topic or instruction
                extra = f"\nدستور تکمیلی کاربر: {instruction}" if (topic and instruction and instruction != topic) else ""
                prompt = (
                    "یک پاورپوینت آموزشی کامل به زبان فارسی درباره موضوع خواسته‌شده بساز؛ "
                    "این ارائه مستقل از منابع کتابخانه است.\n"
                    f"موضوع پاورپوینت: {theme}{extra}\n"
                    "ساختار منظم با مقدمه، مفاهیم کلیدی، مثال و جمع‌بندی داشته باشد."
                )
                topic_short = re.sub(r"\s+", " ", theme).strip()[:50]
                default_title = f"پاورپوینت - {topic_short}" if topic_short else "پاورپوینت Gamma"
            title = str(body.get("title") or default_title).strip()
            gamma_title_saved = title
            gamma_source_saved = source_title
            gamma_cards_saved = num_cards

            def _save_gamma_history(st: dict) -> None:
                saved_title = str(st.get("title") or gamma_title_saved).strip() or "پاورپوینت Gamma"
                saved_source = str(st.get("source_title") or gamma_source_saved).strip()
                deck = {
                    "title": saved_title,
                    "subtitle": "ساخته شده با گاما",
                    "slides": [],
                    "gamma": True,
                    "engine": "gamma",
                    "gamma_url": str(st.get("gamma_url") or ""),
                    "export_url": str(st.get("export_url") or ""),
                    "generation_id": str(st.get("generation_id") or ""),
                }
                saved_history = self.db.add_studio_result(
                    "presentation", saved_title, saved_source, deck,
                    {
                        "category": "presentation",
                        "gamma": True,
                        "engine": "gamma",
                        "slide_count": gamma_cards_saved,
                    },
                )
                presentation.set_gamma_history_id(saved_history.get("id"))

            try:
                status = presentation.start_gamma_job(
                    api_key, prompt, title, num_cards, source_title=source_title,
                    proxy=cfg.get("proxy", ""), on_complete=_save_gamma_history,
                )
            except presentation.GammaError as exc:
                raise ValueError(str(exc)) from exc
            self._json(200, {"ok": True, "status": status})
            return

        if path == "/api/presentation/gamma/cancel":
            self._json(200, {"ok": True, "status": presentation.cancel_gamma_job()})
            return

        if path == "/api/presentation/gamma/reset":
            self._json(200, {"ok": True, "status": presentation.reset_gamma_job()})
            return

        if path == "/api/presentation/gamma/download":
            body = self._read_json()
            cfg = load_config()
            job = presentation.gamma_status()
            url = str(body.get("url") or job.get("export_url") or "").strip()
            if not url:
                raise ValueError("فایل خروجی Gamma آماده نیست یا خروجی PPTX در دسترس نیست؛ می‌توانی صفحه Gamma را باز کنی.")
            title = str(body.get("title") or job.get("title") or "پاورپوینت Gamma").strip()
            source_title = str(body.get("source_title") or job.get("source_title") or "").strip()
            try:
                saved = presentation.download_gamma_export(url, title, source_title=source_title,
                                                           proxy=cfg.get("proxy", ""))
            except presentation.GammaError as exc:
                raise ValueError(str(exc)) from exc
            self._json(200, {
                "ok": True, "path": str(saved), "filename": saved.name,
                "folder": str(saved.parent),
            })
            return

        if path == "/api/update/download":
            # Ignore url/filename/size/digest sent by the browser; always use
            # the release metadata fetched by the server itself.
            self._read_json()
            cfg = load_config()
            info = updater.check_updates(proxy=cfg.get("proxy", ""), force=True)
            if not isinstance(info, dict):
                raise ValueError("اطلاعات آپدیت از سرور دریافت نشد.")
            asset = info.get("recommended_asset")
            if not asset:
                raise ValueError(str(info.get("error") or "فایل آپدیت در نسخه جدید پیدا نشد؛ لطفاً آن را دستی دانلود کن."))
            if not isinstance(asset, dict):
                raise ValueError("اطلاعات فایل آپدیت معتبر نیست؛ لطفاً فایل را دستی دانلود کن.")
            digest = str(asset.get("digest") or "").strip()
            if not digest:
                raise ValueError("کد بررسی سلامت (sha256) برای این آپدیت در دسترس نیست؛ لطفاً فایل نصبی را دستی دانلود کن.")
            try:
                status = updater.start_download(
                    str(asset.get("download_url") or ""),
                    str(asset.get("name") or "LeCat-Update.zip"),
                    expected_size=_clamp_int(asset.get("size"), 0, 2_000_000_000, 0),
                    digest=digest,
                    proxy=cfg.get("proxy", ""),
                )
            except ValueError as exc:
                raise ValueError(str(exc)) from exc
            self._json(200, {"ok": True, "status": status})
            return

        if path == "/api/update/cancel":
            self._json(200, {"ok": True, "status": updater.cancel_download()})
            return

        if path == "/api/update/reset":
            self._json(200, {"ok": True, "status": updater.reset_download()})
            return

        if path == "/api/update/install":
            result = updater.install_downloaded_update()
            self._json(200, {"ok": True, **result})
            # The detached installer needs this process to close so it can replace LeCat.exe.
            if os.name == "nt":
                def _quit_for_installer() -> None:
                    time.sleep(1.5)
                    os._exit(0)
                threading.Thread(target=_quit_for_installer, name="lecat-update-quit", daemon=True).start()
            return

        if path == "/api/update/open-folder":
            folder = updater.updates_dir()
            _open_folder_in_explorer(folder, select_file=False)
            self._json(200, {"ok": True, "path": str(folder)})
            return

        if path == "/api/settings":
            body = self._read_json()
            cfg = load_config()
            requested_provider = body.get("provider")
            if isinstance(requested_provider, str) and requested_provider.strip():
                new_provider = normalize_provider(requested_provider)
                old_provider = normalize_provider(cfg.get("provider"))
                if new_provider != old_provider:
                    provider_models = cfg.get("provider_models") if isinstance(cfg.get("provider_models"), dict) else {}
                    provider_models[old_provider] = {
                        "model": cfg.get("model") or provider_default_model(old_provider),
                        "available": list(cfg.get("available_models") or []),
                        "base_url": cfg.get("base_url") or "",
                    }
                    cfg["provider_models"] = provider_models
                    entry = provider_models.get(new_provider) if isinstance(provider_models.get(new_provider), dict) else {}
                    cfg["provider"] = new_provider
                    cfg["model"] = str(entry.get("model") or provider_default_model(new_provider))
                    cfg["available_models"] = list(entry.get("available") or [])
                    cfg["base_url"] = str(entry.get("base_url") or "")
                    keys = cfg.get("provider_keys") if isinstance(cfg.get("provider_keys"), dict) else {}
                    cfg["api_key"] = str(keys.get(new_provider) or "")
            if body.get("clear_key"):
                cfg["api_key"] = ""
            elif isinstance(body.get("api_key"), str) and body["api_key"].strip():
                cfg["api_key"] = body["api_key"].strip()
            model = body.get("model")
            if isinstance(model, str) and model.strip():
                cfg["model"] = model.strip()
            if "output_dir" in body:
                cfg["output_dir"] = _validate_output_dir(body.get("output_dir") or "")
            if "proxy" in body:
                cfg["proxy"] = str(body.get("proxy") or "").strip()
            if "base_url" in body:
                base = str(body.get("base_url") or "").strip().rstrip("/")
                if base and not re.match(r"^https?://", base, re.IGNORECASE):
                    raise ValueError("آدرس پایه API باید با http:// یا https:// شروع شود.")
                cfg["base_url"] = base
            if "font_size" in body:
                size = str(body.get("font_size") or "medium").strip().lower()
                if size not in ("small", "medium", "large"):
                    size = "medium"
                cfg["font_size"] = size
            if "reminder_enabled" in body:
                cfg["reminder_enabled"] = bool(body.get("reminder_enabled"))
            if "reminder_time" in body:
                t = str(body.get("reminder_time") or "").strip()
                if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", t):
                    raise ValueError("ساعت یادآور باید به شکل HH:MM باشد؛ مثلاً 20:00.")
                cfg["reminder_time"] = t
            if "reminder_shown_date" in body:
                rdate = str(body.get("reminder_shown_date") or "").strip()
                if rdate and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", rdate):
                    raise ValueError("تاریخ نمایش یادآور باید به شکل YYYY-MM-DD باشد.")
                cfg["reminder_shown_date"] = rdate
            if "plan_daily_cards" in body:
                cfg["plan_daily_cards"] = _clamp_int(body.get("plan_daily_cards"), 1, 200, 20)
            if "plan_daily_minutes" in body:
                cfg["plan_daily_minutes"] = _clamp_int(body.get("plan_daily_minutes"), 5, 480, 30)
            if "tts_engine" in body:
                engine = normalize_tts_engine(body.get("tts_engine"))
                if engine == "tinyava" and not tinyava.verify_installed():
                    raise ValueError("مدل آفلاین tiny-ava هنوز دانلود نشده است؛ اول آن را از تنظیمات دانلود کن.")
                cfg["tts_engine"] = engine
            if "voice_stt_engine" in body:
                cfg["voice_stt_engine"] = normalize_voice_stt_engine(body.get("voice_stt_engine"))
            if isinstance(body.get("tts_voices"), dict):
                current_voices = normalize_tts_voices(cfg.get("tts_voices"))
                for engine_name in TTS_ENGINES:
                    value = body["tts_voices"].get(engine_name)
                    if isinstance(value, str) and value.strip():
                        current_voices[engine_name] = value.strip()
                cfg["tts_voices"] = current_voices
            for flag in ("auto_read_enabled", "auto_read_results", "auto_read_quiz_qa", "daily_greeting_enabled", "welcome_ack", "snow_theme_enabled"):
                if flag in body:
                    cfg[flag] = bool(body.get(flag))
            if "cursor_pack" in body:
                pack = str(body.get("cursor_pack") or "").strip().lower()
                cfg["cursor_pack"] = pack if pack in ("kitty", "klein", "off") else "kitty"
            if "daily_greeting_date" in body:
                gdate = str(body.get("daily_greeting_date") or "").strip()
                if gdate and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", gdate):
                    raise ValueError("تاریخ خوش‌آمد روزانه باید به شکل YYYY-MM-DD باشد.")
                cfg["daily_greeting_date"] = gdate
            if "user_name" in body:
                cfg["user_name"] = " ".join(str(body.get("user_name") or "").split())[:40]
            if "last_seen_version" in body:
                cfg["last_seen_version"] = str(body.get("last_seen_version") or "").strip()[:32]
            if body.get("clear_gamma_key"):
                cfg["gamma_api_key"] = ""
            elif isinstance(body.get("gamma_api_key"), str) and body["gamma_api_key"].strip():
                cfg["gamma_api_key"] = body["gamma_api_key"].strip()
            if any(k in body for k in ("provider", "api_key", "clear_key", "base_url", "proxy", "tts_engine")):
                clear_ai_tts_cache()
            active_provider = normalize_provider(cfg.get("provider"))
            pm = cfg.get("provider_models") if isinstance(cfg.get("provider_models"), dict) else {}
            active_entry = pm.get(active_provider) if isinstance(pm.get(active_provider), dict) else {}
            active_entry["model"] = str(cfg.get("model") or provider_default_model(active_provider)).strip()
            active_entry["available"] = list(cfg.get("available_models") or active_entry.get("available") or [])
            active_entry["base_url"] = str(cfg.get("base_url") or active_entry.get("base_url") or "").strip()
            pm[active_provider] = active_entry
            cfg["provider_models"] = pm
            save_config(cfg)
            try:
                ensure_output_structure()
            except Exception:
                pass
            self._json(200, {"ok": True, "settings": _public_settings()})
            return

        if path == "/api/fs/mkdir":
            body = self._read_json()
            new_path = _fs_mkdir(str(body.get("parent") or ""), str(body.get("name") or ""))
            self._json(200, {"ok": True, "path": new_path})
            return

        if path == "/api/open-url":
            body = self._read_json()
            url = str(body.get("url") or "").strip()
            if not re.match(r"^https?://", url, re.IGNORECASE):
                raise ValueError("آدرس باید با http:// یا https:// شروع شود.")
            try:
                webbrowser.open(url)
            except Exception as exc:
                raise ValueError(f"باز کردن آدرس ناموفق بود: {exc}") from exc
            self._json(200, {"ok": True})
            return

        if path == "/api/settings/detect-key":
            body = self._read_json()
            cfg = load_config()
            api_key = str(body.get("api_key") or "").strip()
            proxy = str(body.get("proxy")).strip() if "proxy" in body else str(cfg.get("proxy") or "").strip()
            base_url = str(body.get("base_url")).strip().rstrip("/") if "base_url" in body else ""
            if base_url and not re.match(r"^https?://", base_url, re.IGNORECASE):
                raise ValueError("آدرس پایه API باید با http:// یا https:// شروع شود.")
            detected = _detect_provider_for_key(api_key, proxy=proxy, base_url=base_url)
            provider = detected["provider"]
            ids = [m["id"] for m in detected["models"]]
            old_provider = normalize_provider(cfg.get("provider"))
            provider_models = cfg.get("provider_models") if isinstance(cfg.get("provider_models"), dict) else {}
            if old_provider != provider:
                provider_models[old_provider] = {
                    "model": cfg.get("model") or provider_default_model(old_provider),
                    "available": list(cfg.get("available_models") or []),
                    "base_url": cfg.get("base_url") or "",
                }
            effective_base = base_url if provider == "openai" and base_url else ""
            provider_models[provider] = {  # type: ignore[index]
                "model": detected["suggested_model"],
                "available": ids,
                "base_url": effective_base,
            }
            cfg["provider"] = provider
            cfg["provider_models"] = provider_models
            cfg["api_key"] = api_key
            cfg["model"] = detected["suggested_model"]
            cfg["available_models"] = ids
            cfg["base_url"] = effective_base
            if "proxy" in body:
                cfg["proxy"] = proxy
            save_config(cfg)
            clear_ai_tts_cache()
            self._json(200, {
                "ok": True,
                "provider": provider,
                "provider_label": detected["provider_label"],
                "suggested_model": detected["suggested_model"],
                "models": detected["models"],
                "settings": _public_settings(),
            })
            return

        if path == "/api/settings/models":
            body = self._read_json()
            cfg = load_config()
            active_provider = normalize_provider(cfg.get("provider"))
            provider = normalize_provider(body.get("provider") or active_provider)
            if provider == active_provider:
                default_key = cfg.get("api_key", "")
                default_model = cfg.get("model", "")
                default_base = cfg.get("base_url", "")
            else:
                keys = cfg.get("provider_keys") if isinstance(cfg.get("provider_keys"), dict) else {}
                default_key = str(keys.get(provider) or "")
                entry = (cfg.get("provider_models") or {}).get(provider) or {}
                default_model = str(entry.get("model") or provider_default_model(provider))
                default_base = str(entry.get("base_url") or "")
            api_key = (body.get("api_key") or "").strip() or default_key
            proxy = str(body.get("proxy")).strip() if "proxy" in body else cfg.get("proxy", "")
            base_url = str(body.get("base_url")).strip().rstrip("/") if "base_url" in body else default_base
            if base_url and not re.match(r"^https?://", base_url, re.IGNORECASE):
                raise ValueError("آدرس پایه API باید با http:// یا https:// شروع شود.")
            client = _make_client(provider, api_key, default_model, proxy=proxy, base_url=base_url)
            models = client.list_models()
            if not models:
                raise GeminiError("هیچ مدل قابل استفاده‌ای برای این سرویس‌دهنده پیدا نشد.")
            ids = [m["id"] for m in models]
            if provider == "ollama":
                selected = default_model if default_model in ids else ids[0]
                pm = cfg.get("provider_models") if isinstance(cfg.get("provider_models"), dict) else {}
                entry = pm.get("ollama") if isinstance(pm.get("ollama"), dict) else {}
                entry["model"] = selected
                entry["available"] = ids
                if base_url:
                    entry["base_url"] = base_url
                pm["ollama"] = entry
                cfg["provider_models"] = pm
                if active_provider == "ollama":
                    cfg["model"] = selected
                    cfg["available_models"] = ids
                    if base_url:
                        cfg["base_url"] = base_url
                save_config(cfg)
                self._json(200, {
                    "ok": True,
                    "provider": provider,
                    "models": models,
                    "suggested_model": selected,
                })
                return
            if provider == active_provider:
                cfg["available_models"] = ids
            else:
                pm = cfg.get("provider_models") if isinstance(cfg.get("provider_models"), dict) else {}
                entry = pm.get(provider) if isinstance(pm.get(provider), dict) else {}
                entry["available"] = ids
                pm[provider] = entry
                cfg["provider_models"] = pm
            save_config(cfg)
            suggested = _suggest_provider_model(provider, ids, default_model)
            self._json(200, {
                "ok": True,
                "provider": provider,
                "models": models,
                "suggested_model": suggested,
            })
            return

        if path == "/api/settings/test":
            body = self._read_json()
            cfg = load_config()
            active_provider = normalize_provider(cfg.get("provider"))
            provider = normalize_provider(body.get("provider") or active_provider)
            if provider == active_provider:
                default_key = cfg.get("api_key", "")
                default_model = cfg.get("model", "")
                default_base = cfg.get("base_url", "")
                fallback_models = cfg.get("available_models") or []
            else:
                keys = cfg.get("provider_keys") if isinstance(cfg.get("provider_keys"), dict) else {}
                default_key = str(keys.get(provider) or "")
                entry = (cfg.get("provider_models") or {}).get(provider) or {}
                default_model = str(entry.get("model") or provider_default_model(provider))
                default_base = str(entry.get("base_url") or "")
                fallback_models = list(entry.get("available") or [])
            api_key = (body.get("api_key") or "").strip() or default_key
            model = (body.get("model") or "").strip() or default_model
            proxy = str(body.get("proxy")).strip() if "proxy" in body else cfg.get("proxy", "")
            base_url = str(body.get("base_url")).strip().rstrip("/") if "base_url" in body else default_base
            if base_url and not re.match(r"^https?://", base_url, re.IGNORECASE):
                raise ValueError("آدرس پایه API باید با http:// یا https:// شروع شود.")
            client = _make_client(
                provider, api_key, model, proxy=proxy, base_url=base_url,
                fallback_models=fallback_models,
                on_model_used=_remember_model if provider == active_provider else None,
            )
            reply = client.test_connection()
            label = PROVIDER_LABELS.get(provider, provider)
            self._json(200, {"ok": True, "message": f"اتصال به {label} برقرار شد.", "reply": reply[:120]})
            return

        m = re.fullmatch(r"/api/sessions/(\d+)/rename", path)
        if m:
            body = self._read_json()
            sid = int(m.group(1))
            title = re.sub(r"\s+", " ", str(body.get("title") or "")).strip()
            if not title:
                raise ValueError("عنوان گفتگو خالی است.")
            title = title[:120]
            session = self.db.rename_session(sid, title)
            if not session:
                self._error(404, "گفتگو پیدا نشد.")
                return
            self._json(200, {"ok": True, "session": session})
            return

        m = re.fullmatch(r"/api/sessions/(\d+)/summarize", path)
        if m:
            sid = int(m.group(1))
            session = self.db.get_session(sid)
            if not session:
                self._error(404, "گفتگو پیدا نشد.")
                return
            messages = self.db.get_messages(sid)
            if len(messages) < 4:
                raise ValueError("برای خلاصه‌سازی، گفتگو باید حداقل ۴ پیام داشته باشد.")
            client = _client_from_config()
            parts = []
            for msg in messages[-60:]:
                role = "کاربر" if msg.get("role") == "user" else "LeCat"
                content = re.sub(r"\s+", " ", str(msg.get("content") or "")).strip()
                if content:
                    parts.append(f"{role}: {content[:2000]}")
            transcript = "\n".join(parts)
            summary = client.generate_content(
                [{"role": "user", "parts": [{"text": "این گفتگوی درسی را خلاصه کن:\n\n" + transcript}]}],
                system_prompt=SESSION_SUMMARY_SYSTEM,
                temperature=0.3,
                max_tokens=700,
            ).strip()
            if not summary:
                raise GeminiError("خلاصه خالی از مدل دریافت شد. دوباره تلاش کن.")
            self.db.update_session_summary(sid, summary, len(messages))
            self._json(200, {
                "ok": True,
                "summary": summary,
                "summary_count": len(messages),
                "session": self.db.get_session(sid),
            })
            return

        if path == "/api/sources/upload":
            body = self._read_json()
            filename = str(body.get("filename") or "").strip()
            content_b64 = body.get("content_base64") or ""
            if not filename or not content_b64:
                raise ValueError("فایل نامعتبر است.")
            safe_name = Path(filename).name
            ext = Path(safe_name).suffix.lower()
            if ext not in SUPPORTED_EXTENSIONS:
                raise ValueError(f"فرمت «{ext or 'ناشناس'}» پشتیبانی نمی‌شود.")
            try:
                raw = base64.b64decode(content_b64, validate=False)
            except Exception as exc:
                raise ValueError("محتوای فایل قابل رمزگشایی نیست.") from exc
            if not raw:
                raise ValueError("فایل خالی است.")
            if len(raw) > MAX_UPLOAD_BYTES:
                raise ValueError("حجم فایل بیشتر از ۲۰۰ مگابایت است.")
            stored_name = f"{uuid.uuid4().hex}{ext}"
            stored_path = data_dir() / "uploads" / stored_name
            stored_path.write_bytes(raw)
            try:
                extracted = extract_file(stored_path)
            except Exception:
                try:
                    stored_path.unlink(missing_ok=True)
                except OSError:
                    pass
                raise
            title = Path(safe_name).stem.strip() or safe_name
            meta = {
                "title": title,
                "filename": safe_name,
                "stored_path": str(stored_path),
                "kind": extracted["kind"],
                "pages_count": extracted["pages_count"],
                "ok_pages": extracted["ok_pages"],
                "unreadable_pages": extracted["unreadable_pages"],
                "chars": extracted["chars"],
            }
            src = self.db.add_source(meta, extracted["pages"])
            self._json(200, {"ok": True, "source": src})
            return

        if path == "/api/chat":
            self._handle_chat()
            return

        if path == "/api/voice/transcribe":
            self._handle_voice_transcribe()
            return

        if path == "/api/voice/stt/download":
            cfg = load_config()
            status = start_local_model_download(proxy=str(cfg.get("proxy") or ""))
            self._json(200, {"ok": True, "local": status})
            return

        if path == "/api/voice/stt/cancel":
            self._json(200, {"ok": True, "local": cancel_local_model_download()})
            return

        if path == "/api/voice/stt/delete":
            status = delete_local_model()
            try:
                cfg = load_config()
                cfg["voice_stt_engine"] = "local"
                save_config(cfg)
            except Exception:
                pass
            self._json(200, {"ok": True, "local": status})
            return

        if path == "/api/voice/stt/release":
            release_local_model()
            self._json(200, {"ok": True})
            return

        m_ocr = re.fullmatch(r"/api/sources/(\d+)/ocr", path)
        if m_ocr:
            self._handle_ocr(int(m_ocr.group(1)))
            return

        m_ocr_page = re.fullmatch(r"/api/sources/(\d+)/pages/(\d+)/ocr", path)
        if m_ocr_page:
            self._handle_ocr_page_result(int(m_ocr_page.group(1)), int(m_ocr_page.group(2)))
            return

        if path == "/api/system/open-mic-settings":
            if os.name != "nt":
                raise ValueError("باز کردن تنظیمات میکروفون فقط در ویندوز پشتیبانی می‌شود.")
            try:
                os.startfile("ms-settings:privacy-microphone")  # type: ignore[attr-defined]
            except Exception:
                subprocess.Popen(["cmd", "/c", "start", "", "ms-settings:privacy-microphone"])
            self._json(200, {"ok": True})
            return

        if path == "/api/generate":
            self._handle_generate()
            return

        if path == "/api/export":
            body = self._read_json()
            markdown = str(body.get("markdown") or "")
            title = str(body.get("title") or "جزوه LeCat").strip()
            fmt = str(body.get("format") or "md").lower()
            category = str(body.get("category") or "other").strip().lower()
            source_title = str(body.get("source_title") or "").strip()
            if not markdown.strip():
                raise ValueError("محتوایی برای خروجی وجود ندارد.")
            target_dir = resolve_export_dir(category, source_title)
            saved = export_markdown(markdown, title, fmt, out_dir=target_dir)
            self._json(200, {
                "ok": True, "path": str(saved), "filename": saved.name,
                "folder": str(saved.parent),
            })
            return

        if path == "/api/podcast/export":
            body = self._read_json()
            title = str(body.get("title") or "پادکست درسی").strip() or "پادکست درسی"
            source_title = str(body.get("source_title") or "").strip()
            speakers = _normalize_podcast_speakers(body.get("speakers"))
            raw_lines = body.get("lines") if isinstance(body.get("lines"), list) else []
            lines = []
            for item in raw_lines:
                if not isinstance(item, dict):
                    continue
                text = str(item.get("text") or "").strip()
                if not text:
                    continue
                speaker = "B" if str(item.get("speaker") or "A").strip().upper() == "B" else "A"
                lines.append({"speaker": speaker, "text": text[:700]})
            if not lines:
                raise ValueError("خطی برای ساخت فایل صوتی وجود ندارد.")
            cfg = load_config()
            proxy = cfg.get("proxy", "")
            chunks: list[bytes] = []
            for line in lines[:60]:
                sp = speakers[line["speaker"]]
                spoken = podcast_line_speech(sp["name"], line["text"])
                result = synthesize_edge_tts(spoken, voice=sp["voice"], proxy=proxy)
                chunks.append(result["audio"])
            audio = b"".join(chunks)
            if not audio:
                raise GeminiError("فایل صوتی پادکست ساخته نشد. دوباره تلاش کن.")
            target_dir = resolve_export_dir("podcast", source_title)
            saved = unique_path(target_dir, slugify(title, "podcast"), ".mp3")
            saved.write_bytes(audio)
            self._json(200, {
                "ok": True, "path": str(saved), "filename": saved.name,
                "folder": str(saved.parent), "bytes": len(audio), "lines": len(lines[:60]),
                "speakers": speakers,
            })
            return

        if path == "/api/open-folder":
            body = self._read_json()
            file_path = str(body.get("file") or "").strip()
            if file_path:
                target = _validate_output_path(Path(file_path))
                if not target.exists():
                    raise ValueError("فایل مورد نظر پیدا نشد.")
                folder = target if target.is_dir() else target.parent
                _open_folder_in_explorer(folder, select_file=False)
                self._json(200, {"ok": True, "path": str(folder)})
                return
            folder_key = str(body.get("folder") or "").strip()
            source_title = str(body.get("source_title") or "").strip()
            if folder_key:
                if folder_key in ("quiz", "flashcards", "summary", "translation", "study_guide", "presentation", "podcast", "plan", "other"):
                    target = resolve_export_dir(folder_key, source_title)
                else:
                    target = _validate_output_path(Path(folder_key))
                    if not target.exists():
                        raise ValueError("پوشه مورد نظر پیدا نشد.")
            else:
                target = ensure_output_structure()
            _open_folder_in_explorer(target, select_file=False)
            self._json(200, {"ok": True, "path": str(target)})
            return

        if path == "/api/cards/import":
            body = self._read_json()
            filename = str(body.get("filename") or "").strip()
            content_b64 = body.get("content_base64") or ""
            if not filename or not content_b64:
                raise ValueError("فایل وارد شده نامعتبر است.")
            try:
                raw = base64.b64decode(content_b64, validate=False)
            except Exception as exc:
                raise ValueError("محتوای فایل قابل رمزگشایی نیست.") from exc
            if len(raw) > MAX_UPLOAD_BYTES:
                raise ValueError("حجم فایل بیشتر از ۲۰۰ مگابایت است.")
            try:
                items = parse_cards_file(filename, raw)
            except CardImportError as exc:
                raise ValueError(str(exc)) from exc
            existing = {(c["front"].strip(), c["back"].strip()) for c in self.db.list_cards()}
            to_add = []
            skipped = 0
            for item in items:
                key = (item["front"].strip(), item["back"].strip())
                if key in existing:
                    skipped += 1
                    continue
                existing.add(key)
                to_add.append(item)
            created = self.db.add_cards(to_add)
            self._json(200, {
                "ok": True, "imported": len(created), "skipped": skipped,
                "total_in_file": len(items), "stats": self.db.cards_stats(),
            })
            return

        if path == "/api/quiz/results":
            body = self._read_json()
            try:
                total = int(body.get("total") or 0)
                correct = int(body.get("correct") or 0)
            except (TypeError, ValueError):
                raise ValueError("اطلاعات نتیجه آزمون نامعتبر است.")
            if total <= 0:
                raise ValueError("تعداد سوالات آزمون نامعتبر است.")
            wrong_questions = body.get("wrong_questions") if isinstance(body.get("wrong_questions"), list) else []
            correct_questions = body.get("correct_questions") if isinstance(body.get("correct_questions"), list) else []
            details = body.get("details") if isinstance(body.get("details"), list) else []
            source_title = str(body.get("source_title") or "").strip()
            result = self.db.add_quiz_result(
                str(body.get("title") or "آزمون"), total, correct,
                wrong_questions=wrong_questions,
                correct_questions=correct_questions,
                details=details,
                source_title=source_title,
            )
            self._json(200, {
                "ok": True, "result": result,
                "quizzes": self.db.quiz_stats(),
                "wrong_questions": len(self.db.list_wrong_questions()),
            })
            return

        if path == "/api/quiz/grade":
            body = self._read_json()
            question = str(body.get("question") or "").strip()
            qtype = _clean_question_type(body.get("type") or "short_answer")
            if qtype in ("mcq", "true_false"):
                qtype = "short_answer"
            reference = str(body.get("reference_answer") or body.get("answer") or "").strip()
            user_answer = str(body.get("user_answer") or "").strip()
            explanation = str(body.get("explanation") or "").strip()
            if not question or not reference:
                raise ValueError("اطلاعات سوال برای تصحیح کامل نیست.")
            if not user_answer:
                raise ValueError("اول پاسخت را بنویس.")
            if qtype == "fill_blank" and _normalize_answer_text(user_answer) == _normalize_answer_text(reference):
                self._json(200, {
                    "ok": True, "correct": True, "score": 100,
                    "feedback": "پاسخ درست است.", "method": "local",
                })
                return
            client = _client_from_config()
            user_prompt = prompts.GRADE_ANSWER_USER.format(
                question=question, qtype=qtype, reference=reference,
                explanation=explanation or "—", user_answer=user_answer,
            )
            raw = client.generate_json(prompts.GRADE_ANSWER_SYSTEM, user_prompt, prompts.GRADE_ANSWER_SCHEMA)
            if not isinstance(raw, dict):
                raise GeminiError("نتیجه ارزیابی قابل خواندن نبود. دوباره تلاش کن.")
            correct = bool(raw.get("correct"))
            score = _clamp_int(raw.get("score"), 0, 100, 100 if correct else 0)
            feedback = str(raw.get("feedback") or "").strip()
            if not feedback:
                feedback = "پاسخ درست است." if correct else "پاسخ کامل نیست؛ پاسخ درست را ببین و دوباره تلاش کن."
            self._json(200, {
                "ok": True, "correct": correct, "score": score,
                "feedback": feedback, "method": "ai",
            })
            return

        if path == "/api/notes":
            body = self._read_json()
            title = str(body.get("title") or "").strip() or "یادداشت"
            content = str(body.get("content") or "")
            tags = str(body.get("tags") or "").strip()
            source_title = str(body.get("source_title") or "").strip()
            source_id = None
            try:
                if body.get("source_id"):
                    source_id = int(body.get("source_id"))
            except (TypeError, ValueError):
                source_id = None
            if source_id:
                src = self.db.get_source(source_id)
                if src:
                    if not source_title:
                        source_title = src.get("title") or ""
                else:
                    source_id = None
            note_id = None
            try:
                if body.get("id"):
                    note_id = int(body.get("id"))
            except (TypeError, ValueError):
                note_id = None
            if note_id:
                note = self.db.update_note(note_id, title, content, tags, source_id, source_title)
                if not note:
                    self._error(404, "یادداشت پیدا نشد.")
                    return
            else:
                note = self.db.add_note(title, content, tags, source_id, source_title)
            self._json(200, {"ok": True, "note": note, "notes": self.db.list_notes()})
            return

        if path == "/api/cards":
            body = self._read_json()
            front = str(body.get("front") or "").strip()
            back = str(body.get("back") or "").strip()
            if not front or not back:
                raise ValueError("روی و پشت کارت را کامل کنید.")
            tags = str(body.get("tags") or "").strip()
            card = self.db.add_card(front, back, tags)
            self._json(200, {"ok": True, "card": card, "stats": self.db.cards_stats()})
            return

        if path == "/api/cards/export":
            body = self._read_json()
            fmt = str(body.get("format") or "apkg").lower()
            deck_name = str(body.get("deck_name") or "LeCat").strip() or "LeCat"
            cards = self.db.list_cards()
            ids = body.get("ids")
            if isinstance(ids, list) and ids:
                wanted = set()
                for i in ids:
                    try:
                        wanted.add(int(i))
                    except (TypeError, ValueError):
                        pass
                cards = [c for c in cards if c["id"] in wanted]
            category = str(body.get("category") or "flashcards").strip().lower()
            source_title = str(body.get("source_title") or "").strip()
            target_dir = resolve_export_dir(category, source_title)
            saved = export_cards(cards, fmt, out_dir=target_dir, deck_name=deck_name)
            self._json(200, {
                "ok": True, "path": str(saved), "filename": saved.name,
                "folder": str(saved.parent), "count": len(cards),
            })
            return

        m = re.fullmatch(r"/api/cards/(\d+)/review", path)
        if m:
            card_id = int(m.group(1))
            card = self.db.get_card(card_id)
            if not card:
                self._error(404, "کارت پیدا نشد.")
                return
            body = self._read_json()
            try:
                fields = review_card(card, body.get("rating"))
            except ValueError:
                raise ValueError("امتیاز مرور نامعتبر است.") from None
            updated = self.db.update_card(card_id, fields)
            try:
                self.db.record_review(card_id, str(body.get("rating")))
            except Exception:
                pass
            self._json(200, {"ok": True, "card": updated, "stats": self.db.cards_stats()})
            return

        self._error(404, "مسیر API پیدا نشد.")

    # ---------------- chat streaming ----------------
    def _handle_chat(self) -> None:
        body = self._read_json()
        message = str(body.get("message") or "").strip()
        if not message:
            raise ValueError("پیام خالی است.")
        source_ids = body.get("source_ids") or []
        session_id = body.get("session_id")
        cfg = load_config()
        if normalize_provider(cfg.get("provider")) != "ollama" and not cfg.get("api_key"):
            self._json(400, {
                "ok": False,
                "error": "برای شروع گفتگو ابتدا کلید API خود را در بخش تنظیمات وارد کنید.",
                "needs_key": True,
            })
            return

        raw_sources = _load_sources_with_pages(self.db, source_ids)

        session = None
        if session_id is not None:
            try:
                session = self.db.get_session(int(session_id))
            except (TypeError, ValueError):
                session = None
        if not session:
            title = re.sub(r"\s+", " ", message)[:60]
            session = self.db.create_session(title)
        sid = session["id"]

        self.db.add_message(sid, "user", message)
        history = self.db.get_messages(sid)[-24:]
        contents = history_to_contents(history)
        if not contents:
            contents = [{"role": "user", "parts": [{"text": message}]}]

        system_prompt = prompts.INTERACTIVE_TEACHER_SYSTEM if bool(body.get("interactive")) else prompts.TUTOR_SYSTEM
        system_prompt += "\n\n" + prompts.NO_SPONSOR_NOTE
        if bool(body.get("voice")):
            system_prompt += "\n\n" + prompts.VOICE_CHAT_NOTE
        user_name = str(cfg.get("user_name") or "").strip()
        if user_name:
            system_prompt += f"\n\nنام کاربر «{user_name}» است؛ در صورت مناسب او را با نامش صدا بزن."
        citations: list[dict] = []
        if raw_sources:
            query_text = " ".join(
                (m.get("content") or "") for m in history[-4:]
            ) or message
            context_text, ctx_info = build_chat_context(raw_sources, query_text)
            citations = ctx_info.get("citations") or []
            system_prompt += "\n\n" + prompts.SOURCE_GROUNDING_NOTE + "\n\n" + context_text

        client = _client_from_config()

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache, no-transform")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()

        def send_event(data: dict) -> None:
            chunk = ("data: " + json.dumps(data, ensure_ascii=False) + "\n\n").encode("utf-8")
            self.wfile.write(chunk)
            self.wfile.flush()

        def on_status(text: str) -> None:
            send_event({"type": "status", "text": text})

        try:
            send_event({"type": "start", "session_id": sid})
            if citations:
                send_event({"type": "citations", "citations": citations})
            accumulated: list[str] = []
            for piece in client.stream_content(contents, system_prompt=system_prompt, on_status=on_status):
                accumulated.append(piece)
                send_event({"type": "delta", "text": piece})
            full_text = "".join(accumulated).strip()
            if full_text:
                saved = self.db.add_message(sid, "assistant", full_text, citations=citations)
                send_event({"type": "done", "session_id": sid, "message_id": saved["id"], "citations": citations})
            else:
                send_event({"type": "error", "error": "پاسخ خالی از مدل دریافت شد. دوباره تلاش کنید."})
        except (GeminiError, BrokenPipeError, ConnectionResetError) as exc:
            try:
                send_event({"type": "error", "error": str(exc) or "خطا در دریافت پاسخ"})
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
        except Exception as exc:  # pragma: no cover
            _log_error("chat stream", exc)
            try:
                send_event({"type": "error", "error": f"خطای غیرمنتظره: {exc}"})
            except Exception:
                pass

    # ---------------- Voice chat speech-to-text ----------------
    def _handle_voice_transcribe(self) -> None:
        body = self._read_json()
        audio_b64 = str(body.get("audio_base64") or "").strip()
        if not audio_b64:
            raise ValueError("صدایی دریافت نشد؛ دوباره صحبت کن.")
        if audio_b64.startswith("data:") and "," in audio_b64:
            audio_b64 = audio_b64.split(",", 1)[1]
        try:
            raw = base64.b64decode(audio_b64, validate=False)
        except Exception as exc:
            raise ValueError("فایل صوتی ارسالی نامعتبر است.") from exc
        if len(raw) < 300:
            raise ValueError("صدای ضبط‌شده خیلی کوتاه است؛ کمی واضح‌تر صحبت کن.")
        if len(raw) > 25 * 1024 * 1024:
            raise ValueError("حجم صدای ارسالی بیش از حد مجاز است.")
        mime = str(body.get("mime") or "audio/wav").split(";")[0].strip().lower() or "audio/wav"
        if mime not in ("audio/wav", "audio/x-wav", "audio/wave", "audio/mpeg", "audio/mp3",
                        "audio/webm", "audio/ogg", "audio/flac"):
            mime = "audio/wav"
        language = str(body.get("language") or "fa").strip() or "fa"
        text = transcribe_audio(raw, mime, load_config(), language)
        if not text:
            raise ValueError("چیزی شنیده نشد؛ لطفاً واضح‌تر و نزدیک‌تر به میکروفون صحبت کن.")
        self._json(200, {"ok": True, "text": text})

    # ---------------- OCR for scanned PDF pages ----------------
    def _handle_ocr(self, source_id: int) -> None:
        """Optional Gemini OCR fallback, only run manually from inside a source."""
        body = self._read_json()
        src = self.db.get_source(source_id)
        if not src:
            self._error(404, "منبع پیدا نشد.")
            return
        if src.get("kind") != "pdf":
            raise ValueError("OCR فقط برای فایل‌های PDF اسکن‌شده و تصویری پشتیبانی می‌شود.")
        pages_count = int(src.get("pages_count") or 0)
        scope = str(body.get("scope") or "").strip().lower()
        requested = body.get("pages")
        pages: list[dict] = []
        if isinstance(requested, list) and requested:
            clean_pages: list[int] = []
            for value in requested:
                try:
                    page_no = int(value)
                except (TypeError, ValueError):
                    continue
                if 1 <= page_no <= pages_count and page_no not in clean_pages:
                    clean_pages.append(page_no)
            pages = [{"page": n} for n in sorted(clean_pages)]
        elif scope == "all":
            pages = [{"page": n} for n in range(1, pages_count + 1)]
        else:
            pages = [
                {"page": p["page"]}
                for p in self.db.get_pages(source_id)
                if p.get("status") in ("needs_ocr", "unclear")
            ]
        if not pages:
            raise ValueError("این منبع صفحه ناخوانا یا مشکوکی برای OCR ندارد.")
        cfg = load_config()
        if normalize_provider(cfg.get("provider")) == "gemini":
            has_gemini_key = bool(cfg.get("api_key"))
        else:
            has_gemini_key = bool((cfg.get("provider_keys") or {}).get("gemini"))
        if not has_gemini_key:
            self._json(400, {
                "ok": False,
                "error": "برای OCR با Gemini ابتدا کلید Gemini خود را در بخش تنظیمات وارد کنید.",
                "needs_key": True,
            })
            return
        client = _gemini_client_from_config(cfg)

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache, no-transform")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()

        def send_event(data: dict) -> None:
            chunk = ("data: " + json.dumps(data, ensure_ascii=False) + "\n\n").encode("utf-8")
            self.wfile.write(chunk)
            self.wfile.flush()

        succeeded = 0
        unclear_count = 0
        errors: list[dict] = []
        try:
            total = len(pages)
            send_event({"type": "start", "total": total, "pages": [p["page"] for p in pages]})
            for index, page in enumerate(pages, start=1):
                page_no = page["page"]
                send_event({"type": "progress", "index": index, "total": total, "page": page_no})
                try:
                    png = render_pdf_page(src["stored_path"], page_no)
                    text = client.transcribe_image(png, "image/png")
                    text = clean_text(text or "")
                    if len(text) < 2:
                        raise GeminiError("متنی از این صفحه استخراج نشد.")
                    quality = assess_text_quality(text)
                    page_status = "ok" if quality["ok"] else "unclear"
                    if page_status == "unclear":
                        unclear_count += 1
                    self.db.update_page_text(source_id, page_no, text, page_status, ocr_version=OCR_PIPELINE_VERSION)
                    succeeded += 1
                    send_event({
                        "type": "page_done", "index": index, "total": total,
                        "page": page_no, "status": "ok", "page_status": page_status,
                        "quality": quality, "chars": len(text),
                    })
                except (GeminiError, ExtractionError, Exception) as exc:
                    msg = str(exc) or "خطا در خواندن این صفحه"
                    errors.append({"page": page_no, "error": msg})
                    send_event({
                        "type": "page_done", "index": index, "total": total,
                        "page": page_no, "status": "error", "error": msg,
                    })
                    if isinstance(exc, GeminiError) and (exc.region_blocked or exc.status in (400, 401, 403)):
                        break
                    if isinstance(exc, GeminiError) and exc.rate_limited and exc.daily:
                        break
            updated = self.db.refresh_source_stats(source_id)
            send_event({
                "type": "done", "source": updated, "succeeded": succeeded,
                "unclear": unclear_count, "failed": len(errors), "errors": errors,
            })
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:  # pragma: no cover - safety net
            _log_error(f"OCR source={source_id}", exc)
            try:
                send_event({"type": "error", "error": f"خطای غیرمنتظره در OCR: {exc}"})
            except Exception:
                pass

    def _handle_ocr_page_result(self, source_id: int, page_no: int) -> None:
        """Store one page's text produced by the local in-app (WebView2) OCR engine."""
        body = self._read_json()
        src = self.db.get_source(source_id)
        if not src:
            self._error(404, "منبع پیدا نشد.")
            return
        if src.get("kind") != "pdf":
            raise ValueError("ذخیره نتیجه OCR فقط برای منابع PDF ممکن است.")
        if page_no < 1 or page_no > int(src.get("pages_count") or 0):
            raise ValueError("شماره صفحه نامعتبر است.")
        text = clean_text(str(body.get("text") or ""))
        try:
            confidence = float(body.get("confidence") or 0)
        except (TypeError, ValueError):
            confidence = 0.0
        quality = assess_text_quality(text)
        if len(text) < 2:
            status = "empty"
            stored_text = ""
            quality = {"ok": False, "score": 0.0, "reason": "empty"}
        elif not quality["ok"]:
            status = "unclear"
            stored_text = text
        elif confidence and confidence < 0.38:
            status = "unclear"
            stored_text = text
            quality = {**quality, "ok": False, "reason": "low_confidence"}
        else:
            status = "ok"
            stored_text = text
        self.db.update_page_text(source_id, page_no, stored_text, status, ocr_version=OCR_PIPELINE_VERSION)
        updated = self.db.refresh_source_stats(source_id)
        self._json(200, {
            "ok": True,
            "page": {
                "page": page_no,
                "status": status,
                "quality": quality,
                "confidence": round(confidence, 4),
            },
            "source": updated,
        })

    # ---------------- study generation ----------------
    def _handle_generate(self) -> None:
        body = self._read_json()
        action = str(body.get("action") or "").strip().lower()
        instruction = str(body.get("instruction") or "").strip()
        sources = _load_sources_for_prompt(self.db, body.get("source_ids") or [], require=True)
        context = prompts.build_source_context(sources)
        client = _client_from_config()
        source_title = sources[0]["title"] if len(sources) == 1 else "چند-منبع"

        if action == "summary":
            user_prompt = prompts.SUMMARY_USER.format(
                sources=context,
                instruction=instruction or "یک خلاصه کامل، ساخت‌یافته و قابل مرور بنویس.",
            )
            text = client.generate_content(
                [{"role": "user", "parts": [{"text": user_prompt}]}],
                system_prompt=prompts.SUMMARY_SYSTEM,
                temperature=0.4,
                max_tokens=8192,
            ).strip()
            if not text:
                raise GeminiError("پاسخ خالی از مدل دریافت شد.")
            title = f"خلاصه - {sources[0]['title']}"
            saved_history = self.db.add_studio_result("summary", title, source_title, text, {"category": "summary"})
            self._json(200, {"ok": True, "type": "markdown", "title": title, "content": text,
                             "source_ids": [s["id"] for s in sources], "source_title": source_title,
                             "category": "summary", "history_id": saved_history["id"]})
            return

        if action == "plan":
            user_prompt = prompts.PLAN_USER.format(
                sources=context,
                instruction=instruction or "یک برنامه مطالعه دو هفته‌ای برای یادگیری این منبع بنویس.",
            )
            text = client.generate_content(
                [{"role": "user", "parts": [{"text": user_prompt}]}],
                system_prompt=prompts.PLAN_SYSTEM,
                temperature=0.5,
                max_tokens=6144,
            ).strip()
            if not text:
                raise GeminiError("پاسخ خالی از مدل دریافت شد.")
            title = f"برنامه مطالعه - {sources[0]['title']}"
            self._json(200, {"ok": True, "type": "markdown", "title": title, "content": text,
                             "source_title": source_title, "category": "plan"})
            return

        if action == "translate":
            target_code = str(body.get("target_language") or "fa").strip().lower()
            language_names = {
                "fa": "فارسی", "en": "انگلیسی", "ar": "عربی",
                "fr": "فرانسوی", "de": "آلمانی", "es": "اسپانیایی", "tr": "ترکی",
            }
            target_language = language_names.get(target_code, "انگلیسی")
            user_prompt = prompts.TRANSLATE_USER.format(
                sources=context,
                target_language=target_language,
                instruction=instruction or "ترجمه‌ای دقیق، روان و وفادار به متن اصلی بنویس.",
            )
            text = client.generate_content(
                [{"role": "user", "parts": [{"text": user_prompt}]}],
                system_prompt=prompts.TRANSLATE_SYSTEM,
                temperature=0.2,
                max_tokens=8192,
            ).strip()
            if not text:
                raise GeminiError("پاسخ خالی از مدل دریافت شد.")
            title = f"ترجمه {target_language} - {sources[0]['title']}"
            saved_history = self.db.add_studio_result(
                "translation", title, source_title, text,
                {"category": "translation", "language": target_language, "target_code": target_code},
            )
            self._json(200, {
                "ok": True, "type": "markdown", "title": title, "content": text,
                "source_title": source_title, "category": "translation",
                "target_language": target_language, "history_id": saved_history["id"],
            })
            return

        if action in ("study_guide", "guide"):
            user_prompt = prompts.STUDY_GUIDE_USER.format(
                sources=context,
                instruction=instruction or "یک کمک آموزشی کامل با مثال، نکات مهم و تمرین بساز.",
            )
            text = client.generate_content(
                [{"role": "user", "parts": [{"text": user_prompt}]}],
                system_prompt=prompts.STUDY_GUIDE_SYSTEM,
                temperature=0.45,
                max_tokens=8192,
            ).strip()
            if not text:
                raise GeminiError("پاسخ خالی از مدل دریافت شد.")
            title = f"کمک آموزشی - {sources[0]['title']}"
            saved_history = self.db.add_studio_result("study_guide", title, source_title, text, {"category": "study_guide"})
            self._json(200, {
                "ok": True, "type": "markdown", "title": title, "content": text,
                "source_title": source_title, "category": "study_guide",
                "history_id": saved_history["id"],
            })
            return

        if action in ("presentation", "powerpoint", "pptx"):
            count = _resolve_count(body.get("count"), "presentation", sources, 3, 20, 8)
            user_prompt = prompts.PRESENTATION_USER.format(
                sources=context,
                instruction=instruction or "یک ارائه جذاب و خلاصه برای مرور یا ارائه کلاسی بساز.",
                count=count,
            )
            raw = client.generate_json(prompts.PRESENTATION_SYSTEM, user_prompt, prompts.PRESENTATION_SCHEMA)
            deck = presentation.normalize_slides(
                raw if isinstance(raw, dict) else {},
                fallback_title=f"پاورپوینت - {sources[0]['title']}",
            )
            if not deck.get("slides"):
                raise GeminiError("اسلاید معتبری تولید نشد. دوباره تلاش کن.")
            saved_history = self.db.add_studio_result(
                "presentation", deck["title"], source_title, deck,
                {"category": "presentation", "slide_count": len(deck.get("slides") or [])},
            )
            self._json(200, {
                "ok": True, "type": "presentation", "presentation": deck,
                "title": deck["title"], "source_title": source_title, "category": "presentation",
                "history_id": saved_history["id"],
            })
            return

        if action in ("exam_plan", "exam"):
            exam_title = re.sub(r"\s+", " ", str(body.get("exam_title") or "")).strip() or f"امتحان {sources[0]['title']}"
            raw_date = str(body.get("exam_date") or "").strip()
            try:
                exam_day = date.fromisoformat(raw_date)
            except ValueError as exc:
                raise ValueError("تاریخ امتحان باید به شکل YYYY-MM-DD باشد.") from exc
            today = today_iran()
            if exam_day < today:
                raise ValueError("تاریخ امتحان نمی‌تواند قبل از امروز باشد.")
            daily_minutes = _clamp_int(body.get("daily_minutes"), 10, 720, 60)
            days_to_exam = (exam_day - today).days
            user_prompt = prompts.EXAM_PLAN_USER.format(
                today=today.isoformat(),
                exam_date=exam_day.isoformat(),
                exam_title=exam_title,
                daily_minutes=daily_minutes,
                instruction=instruction or f"برنامه‌ای برای آمادگی در امتحان {exam_title} با حدود {daily_minutes} دقیقه مطالعه در روز بچین.",
                sources=context,
            )
            raw = client.generate_json(prompts.EXAM_PLAN_SYSTEM, user_prompt, prompts.EXAM_PLAN_SCHEMA)
            plan_data = raw if isinstance(raw, dict) else {}
            days = []
            for item in (plan_data.get("days") if isinstance(plan_data.get("days"), list) else []):
                if not isinstance(item, dict):
                    continue
                tasks = item.get("tasks") if isinstance(item.get("tasks"), list) else []
                tasks = [str(t).strip() for t in tasks if str(t).strip()]
                if not tasks and not item.get("title"):
                    continue
                days.append({
                    "date": str(item.get("date") or "").strip(),
                    "title": str(item.get("title") or "").strip(),
                    "minutes": _clamp_int(item.get("minutes"), 5, 720, daily_minutes),
                    "tasks": tasks[:10],
                })
            if not days:
                raise GeminiError("برنامه مطالعه معتبری تولید نشد. دوباره تلاش کن.")
            tips = plan_data.get("tips") if isinstance(plan_data.get("tips"), list) else []
            normalized = {
                "title": str(plan_data.get("title") or exam_title).strip(),
                "exam_date": exam_day.isoformat(),
                "days_to_exam": days_to_exam,
                "daily_minutes": daily_minutes,
                "days": days,
                "tips": [str(t).strip() for t in tips if str(t).strip()][:8],
            }
            saved = self.db.add_exam_plan(exam_title, exam_day.isoformat(), normalized, source_title=source_title)
            self._json(200, {"ok": True, "type": "exam_plan", "plan": saved, "source_title": source_title})
            return

        if action == "flashcards":
            count = _resolve_count(body.get("count"), "flashcards", sources, 3, 50, 12)
            user_prompt = prompts.FLASHCARDS_USER.format(
                sources=context,
                instruction=instruction or "مفاهیم کلیدی، تعریف‌ها و نکات مهم منبع را پوشش بده.",
                count=count,
            )
            raw = client.generate_json(prompts.FLASHCARDS_SYSTEM, user_prompt, prompts.FLASHCARDS_SCHEMA)
            items = _validate_flashcards(raw)
            if not items:
                raise GeminiError("کارت معتبری تولید نشد. دوباره تلاش کنید.")
            items = items[:count]
            source_id = sources[0]["id"] if len(sources) == 1 else None
            saved = self.db.add_cards(items, source_id=source_id)
            self._json(200, {
                "ok": True, "type": "flashcards", "cards": saved,
                "count": len(saved), "stats": self.db.cards_stats(),
                "source_title": source_title,
            })
            return

        if action == "quiz":
            count = _resolve_count(body.get("count"), "quiz", sources, 3, 40, 8)
            quiz_mode = str(body.get("quiz_mode") or body.get("mode") or "mcq").strip().lower()
            if quiz_mode not in ("mcq", "mixed", "recall"):
                quiz_mode = "mcq"
            instruction_text = instruction or "مفاهیم اصلی و نکات مهم منبع را بسنج."
            if quiz_mode == "mixed":
                user_prompt = prompts.QUIZ_MIXED_USER.format(
                    sources=context, instruction=instruction_text, count=count,
                )
                raw = client.generate_json(prompts.QUIZ_MIXED_SYSTEM, user_prompt, prompts.QUIZ_MIXED_SCHEMA)
            elif quiz_mode == "recall":
                user_prompt = prompts.QUIZ_RECALL_USER.format(
                    sources=context, instruction=instruction_text, count=count,
                )
                raw = client.generate_json(prompts.QUIZ_RECALL_SYSTEM, user_prompt, prompts.QUIZ_MIXED_SCHEMA)
            else:
                user_prompt = prompts.QUIZ_USER.format(
                    sources=context, instruction=instruction_text, count=count,
                )
                raw = client.generate_json(prompts.QUIZ_SYSTEM, user_prompt, prompts.QUIZ_SCHEMA)
            try:
                quiz = _validate_quiz(raw, mode=quiz_mode)
            except ValueError as exc:
                raise GeminiError(str(exc)) from None
            quiz["source_title"] = source_title
            quiz["quiz_mode"] = quiz_mode
            self._json(200, {"ok": True, "type": "quiz", "quiz": quiz, "source_title": source_title})
            return

        if action == "podcast":
            instruction_text = instruction or "یک گفتگوی کوتاه و جذاب برای مرور منبع بساز."
            user_prompt = prompts.PODCAST_USER.format(sources=context, instruction=instruction_text)
            raw = client.generate_json(prompts.PODCAST_SYSTEM, user_prompt, prompts.PODCAST_SCHEMA)
            lines = []
            if isinstance(raw, dict):
                for item in raw.get("lines") or []:
                    if not isinstance(item, dict):
                        continue
                    text = str(item.get("text") or "").strip()
                    if not text:
                        continue
                    sp = str(item.get("speaker") or "A").strip().upper()
                    speaker = "B" if sp in ("B", "2", "HOST2", "SECOND") else "A"
                    lines.append({"speaker": speaker, "text": text[:700]})
            if len(lines) < 2:
                raise GeminiError("گفتگوی پادکست ساخته نشد. دوباره تلاش کن.")
            lines = lines[:24]
            title = str((raw or {}).get("title") or f"پادکست - {sources[0]['title']}").strip() if isinstance(raw, dict) else f"پادکست - {sources[0]['title']}"
            speakers = podcast_speakers(_selected_podcast_voice())
            podcast_data = {
                "title": title,
                "source_title": source_title,
                "source_id": sources[0].get("id"),
                "lines": lines,
                "speakers": speakers,
            }
            saved_history = self.db.add_studio_result(
                "podcast", title, source_title, podcast_data,
                {
                    "category": "podcast",
                    "source_id": sources[0].get("id"),
                    "line_count": len(lines),
                    "speaker_names": [speakers["A"]["name"], speakers["B"]["name"]],
                },
            )
            self._json(200, {
                "ok": True, "type": "podcast", "title": title,
                "source_title": source_title, "source_id": sources[0].get("id"),
                "lines": lines, "speakers": speakers,
                "history_id": saved_history["id"],
            })
            return

        raise ValueError("عملیات خواسته‌شده پشتیبانی نمی‌شود.")

    # ---------------- DELETE API ----------------
    def _handle_delete(self, path: str) -> None:
        if path == "/api/output-files":
            try:
                body = self._read_json()
                raw_path = str(body.get("path") or "").strip()
                if not raw_path:
                    raise ValueError("مسیر فایل مشخص نشده است.")
                target = _validate_output_path(Path(raw_path))
                if not target.exists() or not target.is_file():
                    raise ValueError("فایل خروجی پیدا نشد یا قبلاً حذف شده است.")
                try:
                    target.unlink()
                except OSError as exc:
                    raise ValueError(f"حذف فایل ناموفق بود: {exc}") from exc
                base = output_dir().resolve()
                removed_folders = []
                current = target.parent
                while current != base and base in current.parents:
                    try:
                        current.rmdir()
                    except OSError:
                        break
                    removed_folders.append(str(current))
                    current = current.parent
            except ValueError as exc:
                self._error(400, str(exc))
                return
            self._json(200, {"ok": True, "removed": True, "path": str(target), "removed_folders": len(removed_folders)})
            return
        m_plan = re.fullmatch(r"/api/exam-plans/(\d+)", path)
        if m_plan:
            removed = self.db.delete_exam_plan(int(m_plan.group(1)))
            self._json(200, {"ok": True, "removed": removed})
            return
        m_studio = re.fullmatch(r"/api/studio-results/(\d+)", path)
        if m_studio:
            removed = self.db.delete_studio_result(int(m_studio.group(1)))
            self._json(200, {"ok": True, "removed": removed})
            return
        m_quiz = re.fullmatch(r"/api/quiz/results/(\d+)", path)
        if m_quiz:
            removed = self.db.delete_quiz_result(int(m_quiz.group(1)))
            self._json(200, {"ok": True, "removed": removed})
            return
        m_note = re.fullmatch(r"/api/notes/(\d+)", path)
        if m_note:
            removed = self.db.delete_note(int(m_note.group(1)))
            self._json(200, {"ok": True, "removed": removed})
            return
        m = re.fullmatch(r"/api/sources/(\d+)", path)
        if m:
            sid = int(m.group(1))
            src = self.db.get_source(sid)
            if not src:
                self._error(404, "منبع پیدا نشد.")
                return
            self.db.delete_source(sid)
            try:
                Path(src["stored_path"]).unlink(missing_ok=True)
            except OSError:
                pass
            self._json(200, {"ok": True})
            return
        m = re.fullmatch(r"/api/sessions/(\d+)", path)
        if m:
            self.db.delete_session(int(m.group(1)))
            self._json(200, {"ok": True})
            return
        m = re.fullmatch(r"/api/cards/(\d+)", path)
        if m:
            self.db.delete_card(int(m.group(1)))
            self._json(200, {"ok": True, "stats": self.db.cards_stats()})
            return
        m = re.fullmatch(r"/api/wrong-questions/(\d+)", path)
        if m:
            self.db.delete_wrong_question(int(m.group(1)))
            self._json(200, {"ok": True, "questions": self.db.list_wrong_questions()})
            return
        self._error(404, "مسیر API پیدا نشد.")


def make_server(host: str = "127.0.0.1", port: int = 0, web_dir: Path | None = None,
                db_path: Path | None = None, debug: bool = False) -> ThreadingHTTPServer:
    web_dir = Path(web_dir) if web_dir else app_root() / "web"
    server = ThreadingHTTPServer((host, port), LeCatHandler)
    server.daemon_threads = True
    server.bind_host = str(host or "127.0.0.1")  # type: ignore[attr-defined]
    server.db = Database(db_path)  # type: ignore[attr-defined]
    server.web_dir = web_dir  # type: ignore[attr-defined]
    server.debug = debug  # type: ignore[attr-defined]
    try:
        ensure_output_structure()
    except Exception:
        pass
    try:
        cleanup_tts_cache_dir()
    except Exception:
        pass
    try:
        updater.cleanup_installed_update(retry_seconds=2.0)
    except Exception:
        pass
    # The TinyASR model is loaded lazily by the frontend worker and released
    # when voice chat closes, so idle RAM stays low.
    return server
