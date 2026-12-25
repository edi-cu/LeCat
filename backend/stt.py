"""Speech-to-text helpers for LeCat's voice chat mode.

Online mode (default) uses the browser's Web Speech API on the frontend.
Offline mode downloads the optional Vosk Persian small model into the user's
data folder and transcribes WAV clips fully offline with no API key.
"""

from __future__ import annotations

import io
import json
import re
import secrets
import shutil
import sys
import threading
import time
import urllib.request
import wave
import zipfile
from array import array
from pathlib import Path

from .config import DEFAULT_MODEL, data_dir, normalize_provider
from .gemini import GeminiClient, GeminiError
from .providers import OpenAICompatClient

VOSK_MODEL_NAME = "vosk-model-small-fa-0.5"
VOSK_MODEL_URL = "https://alphacephei.com/vosk/models/vosk-model-small-fa-0.5.zip"
VOSK_MODEL_SIZE_HINT = 62153530

_VOSK_MODEL = None
_VOSK_FAILED = False
_VOSK_LOCK = threading.Lock()

_DL_LOCK = threading.RLock()
_DL_CANCEL = False
_DL_THREAD: threading.Thread | None = None
_DL: dict = {
    "state": "not_downloaded",
    "percent": 0.0,
    "downloaded_bytes": 0,
    "total_bytes": VOSK_MODEL_SIZE_HINT,
    "speed_bps": 0.0,
    "current_file": "",
    "error": "",
}


class _DownloadCancelled(Exception):
    pass


def clean_transcript(text: str) -> str:
    """Normalize a raw speech-to-text result into a single clean line."""
    value = str(text or "").strip()
    if not value:
        return ""
    value = re.sub(r"^```[a-zA-Z]*\s*", "", value)
    value = re.sub(r"\s*```$", "", value)
    value = value.strip().strip('"').strip("'").strip("«»").strip()
    value = re.sub(r"^(?:متن|رونویس|رونویسی|Transcript)\s*[:：]\s*", "", value, flags=re.IGNORECASE)
    value = re.sub(r"\s+", " ", value).strip()
    return value


# --------------------------- local Vosk model ---------------------------

def stt_model_root() -> Path:
    return data_dir() / "stt_model"


def local_model_dir() -> Path | None:
    folder = stt_model_root() / VOSK_MODEL_NAME
    try:
        if (folder / "am" / "final.mdl").is_file():
            return folder
    except OSError:
        return None
    return None


def _get_vosk_model():
    global _VOSK_MODEL, _VOSK_FAILED
    if _VOSK_MODEL is not None:
        return _VOSK_MODEL
    if _VOSK_FAILED:
        return None
    with _VOSK_LOCK:
        if _VOSK_MODEL is not None:
            return _VOSK_MODEL
        if _VOSK_FAILED:
            return None
        folder = local_model_dir()
        if folder is None:
            _VOSK_FAILED = True
            return None
        try:
            from vosk import Model, SetLogLevel  # type: ignore

            try:
                SetLogLevel(-1)
            except Exception:
                pass
            _VOSK_MODEL = Model(str(folder))
            return _VOSK_MODEL
        except Exception:
            _VOSK_FAILED = True
            return None


def _reset_vosk_cache() -> None:
    global _VOSK_MODEL, _VOSK_FAILED
    with _VOSK_LOCK:
        _VOSK_MODEL = None
        _VOSK_FAILED = False


def warmup_local_model() -> None:
    """Load the local model in the background when it is already installed."""
    try:
        if local_model_dir() is not None:
            _get_vosk_model()
    except Exception:
        pass


def release_local_model() -> None:
    """Unload the local Vosk model to free its RAM when voice chat closes."""
    _reset_vosk_cache()
    try:
        import gc
        gc.collect()
    except Exception:
        pass


def local_model_status() -> dict:
    installed = local_model_dir() is not None
    with _DL_LOCK:
        snapshot = dict(_DL)
    if installed:
        snapshot.update({
            "state": "ready", "installed": True, "percent": 100.0, "error": "",
            "total_bytes": snapshot.get("total_bytes") or VOSK_MODEL_SIZE_HINT,
            "downloaded_bytes": snapshot.get("downloaded_bytes") or VOSK_MODEL_SIZE_HINT,
        })
    else:
        snapshot["installed"] = False
        if snapshot.get("state") == "ready":
            snapshot["state"] = "not_downloaded"
    snapshot["model"] = VOSK_MODEL_NAME
    snapshot["size_hint"] = VOSK_MODEL_SIZE_HINT
    return snapshot


def _opener_for(proxy: str):
    proxy = (proxy or "").strip()
    if not proxy:
        return urllib.request.build_opener()
    if "://" not in proxy:
        proxy = "http://" + proxy
    return urllib.request.build_opener(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))


def _download_worker(proxy: str) -> None:
    global _DL_CANCEL
    root = stt_model_root()
    root.mkdir(parents=True, exist_ok=True)
    zip_path = root / (VOSK_MODEL_NAME + ".zip")
    part_path = root / (VOSK_MODEL_NAME + ".part")
    extract_dir = root / ("_extract_" + secrets.token_hex(6))
    try:
        req = urllib.request.Request(
            VOSK_MODEL_URL,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 LeCat"},
        )
        started = time.time()
        downloaded = 0
        with _opener_for(proxy).open(req, timeout=120) as resp, open(part_path, "wb") as out:
            total = 0
            try:
                total = int(resp.headers.get("Content-Length") or 0)
            except Exception:
                total = 0
            if total <= 0:
                total = VOSK_MODEL_SIZE_HINT
            with _DL_LOCK:
                _DL.update({"total_bytes": total, "downloaded_bytes": 0, "percent": 0.0})
            while True:
                if _DL_CANCEL:
                    raise _DownloadCancelled()
                chunk = resp.read(65536)
                if not chunk:
                    break
                out.write(chunk)
                downloaded += len(chunk)
                elapsed = max(0.001, time.time() - started)
                with _DL_LOCK:
                    _DL.update({
                        "downloaded_bytes": downloaded,
                        "percent": round(min(99.0, downloaded * 100.0 / max(1, total)), 1),
                        "speed_bps": downloaded / elapsed,
                    })
        if _DL_CANCEL:
            raise _DownloadCancelled()
        try:
            part_path.replace(zip_path)
        except OSError:
            shutil.move(str(part_path), str(zip_path))
        with _DL_LOCK:
            _DL.update({"percent": 99.5, "current_file": "استخراج مدل…"})
        if extract_dir.exists():
            shutil.rmtree(extract_dir, ignore_errors=True)
        extract_dir.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(zip_path) as zf:
            zf.extractall(extract_dir)
        inner = extract_dir / VOSK_MODEL_NAME
        if not (inner / "am" / "final.mdl").is_file():
            found = None
            for candidate in extract_dir.iterdir():
                if candidate.is_dir() and (candidate / "am" / "final.mdl").is_file():
                    found = candidate
                    break
            if found is None:
                raise RuntimeError("ساختار فایل مدل آفلاین معتبر نیست.")
            inner = found
        final = root / VOSK_MODEL_NAME
        if final.exists():
            shutil.rmtree(final, ignore_errors=True)
        shutil.move(str(inner), str(final))
        _reset_vosk_cache()
        try:
            zip_path.unlink(missing_ok=True)
        except OSError:
            pass
        with _DL_LOCK:
            _DL.update({
                "state": "ready",
                "installed": True,
                "percent": 100.0,
                "downloaded_bytes": downloaded,
                "total_bytes": downloaded,
                "current_file": "",
                "error": "",
            })
    except _DownloadCancelled:
        try:
            part_path.unlink(missing_ok=True)
        except OSError:
            pass
        with _DL_LOCK:
            _DL.update({"state": "not_downloaded", "percent": 0.0, "downloaded_bytes": 0,
                        "speed_bps": 0.0, "current_file": "", "error": ""})
    except Exception as exc:  # noqa: BLE001
        try:
            part_path.unlink(missing_ok=True)
        except OSError:
            pass
        with _DL_LOCK:
            _DL.update({"state": "error", "error": str(exc) or "دانلود مدل آفلاین ناموفق بود.",
                        "speed_bps": 0.0, "current_file": ""})
    finally:
        try:
            if extract_dir.exists():
                shutil.rmtree(extract_dir, ignore_errors=True)
        except OSError:
            pass
        _DL_CANCEL = False


def start_local_model_download(proxy: str = "") -> dict:
    global _DL_CANCEL, _DL_THREAD
    if local_model_dir() is not None:
        return local_model_status()
    with _DL_LOCK:
        if _DL_THREAD is not None and _DL_THREAD.is_alive():
            return local_model_status()
        _DL_CANCEL = False
        _DL.update({
            "state": "downloading", "percent": 0.0, "downloaded_bytes": 0,
            "total_bytes": VOSK_MODEL_SIZE_HINT, "speed_bps": 0.0,
            "current_file": "", "error": "",
        })
        _DL_THREAD = threading.Thread(
            target=_download_worker, args=(proxy,), name="lecat-stt-download", daemon=True,
        )
        _DL_THREAD.start()
    return local_model_status()


def cancel_local_model_download() -> dict:
    global _DL_CANCEL
    with _DL_LOCK:
        if _DL_THREAD is not None and _DL_THREAD.is_alive():
            _DL_CANCEL = True
    return local_model_status()


def delete_local_model() -> dict:
    global _DL_CANCEL
    with _DL_LOCK:
        _DL_CANCEL = True
        thread = _DL_THREAD
    if thread is not None and thread.is_alive():
        thread.join(timeout=3)
    root = stt_model_root()
    folder = root / VOSK_MODEL_NAME
    if folder.exists():
        shutil.rmtree(folder, ignore_errors=True)
    for pattern in (VOSK_MODEL_NAME + ".zip", VOSK_MODEL_NAME + ".part"):
        try:
            (root / pattern).unlink(missing_ok=True)
        except OSError:
            pass
    _reset_vosk_cache()
    with _DL_LOCK:
        _DL.update({
            "state": "not_downloaded", "percent": 0.0, "downloaded_bytes": 0,
            "total_bytes": VOSK_MODEL_SIZE_HINT, "speed_bps": 0.0,
            "current_file": "", "error": "",
        })
    return local_model_status()


def _wav_pcm_mono(audio_bytes: bytes) -> tuple[bytes, int]:
    """Return little-endian 16-bit mono PCM bytes and the sample rate."""
    with wave.open(io.BytesIO(audio_bytes), "rb") as reader:
        channels = reader.getnchannels()
        width = reader.getsampwidth()
        rate = reader.getframerate()
        frames = reader.readframes(reader.getnframes())
    if width != 2:
        raise ValueError("فرمت صدای ضبط‌شده پشتیبانی نمی‌شود.")
    samples = array("h")
    samples.frombytes(frames)
    if sys.byteorder == "big":
        samples.byteswap()
    if channels > 1:
        mono = array("h")
        for i in range(0, len(samples), channels):
            chunk = samples[i:i + channels]
            mono.append(int(sum(chunk) / len(chunk)))
        samples = mono
    return samples.tobytes(), rate


def transcribe_local_audio(audio_bytes: bytes) -> str:
    """Transcribe a WAV clip with the downloaded Vosk Persian model."""
    model = _get_vosk_model()
    if model is None:
        raise ValueError(
            "مدل تشخیص گفتار آفلاین هنوز دانلود نشده است؛ از تنظیمات، بخش «مدیریت صداها»، مدل Vosk را دانلود کن."
        )
    if not audio_bytes:
        raise ValueError("فایل صوتی خالی است.")
    try:
        pcm, rate = _wav_pcm_mono(audio_bytes)
    except wave.Error as exc:
        raise ValueError("فایل صوتی ضبط‌شده معتبر نیست.") from exc
    from vosk import KaldiRecognizer  # type: ignore

    recognizer = KaldiRecognizer(model, rate)
    try:
        recognizer.SetWords(False)
    except Exception:
        pass
    chunk_size = 4000
    for index in range(0, len(pcm), chunk_size):
        recognizer.AcceptWaveform(pcm[index:index + chunk_size])
    try:
        final = json.loads(recognizer.FinalResult() or "{}")
    except Exception:
        final = {}
    text = clean_transcript(final.get("text") or "")
    if not text:
        raise ValueError("چیزی شنیده نشد؛ لطفاً واضح‌تر و نزدیک‌تر به میکروفون صحبت کن.")
    return text


# --------------------------- remote fallback helpers ---------------------------

def _gemini_key(cfg: dict, provider: str) -> str:
    if provider == "gemini":
        return str(cfg.get("api_key") or "").strip()
    keys = cfg.get("provider_keys") if isinstance(cfg.get("provider_keys"), dict) else {}
    return str(keys.get("gemini") or "").strip()


def transcribe_audio(audio_bytes: bytes, mime: str, cfg: dict | None = None,
                     language: str = "fa") -> str:
    """Compatibility helper: local model first, then Gemini / Whisper."""
    cfg = cfg or {}
    if not audio_bytes:
        raise ValueError("فایل صوتی خالی است.")
    provider = normalize_provider(cfg.get("provider"))
    proxy = str(cfg.get("proxy") or "").strip()
    errors: list[Exception] = []

    if local_model_dir() is not None:
        try:
            return transcribe_local_audio(audio_bytes)
        except ValueError:
            raise
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    gemini_key = _gemini_key(cfg, provider)
    if gemini_key:
        gemini_models = (cfg.get("provider_models") or {}).get("gemini") or {}
        model = str(gemini_models.get("model") or DEFAULT_MODEL)
        base_url = str(cfg.get("base_url") or "").strip() if provider == "gemini" else ""
        try:
            client = GeminiClient(
                gemini_key, model, timeout=90, proxy=proxy, base_url=base_url,
            )
            text = clean_transcript(client.transcribe_audio(audio_bytes, mime or "audio/wav", language))
            if text:
                return text
            errors.append(GeminiError("متنی از صدای ضبط‌شده تشخیص داده نشد."))
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    api_key = str(cfg.get("api_key") or "").strip()
    if provider not in ("gemini", "anthropic", "ollama") and api_key:
        try:
            client = OpenAICompatClient(
                provider, api_key, "whisper-1", timeout=90,
                proxy=proxy, base_url=str(cfg.get("base_url") or "").strip(),
            )
            text = clean_transcript(client.transcribe_audio(
                audio_bytes, mime or "audio/wav", filename="speech.wav",
                model="whisper-1", language=language,
            ))
            if text:
                return text
            errors.append(GeminiError("متنی از صدای ضبط‌شده تشخیص داده نشد."))
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    if not errors:
        raise GeminiError("موتور تشخیص گفتار در دسترس نیست.")
    last = errors[-1]
    if isinstance(last, GeminiError):
        raise GeminiError(str(last)) from last
    raise GeminiError(f"تشخیص گفتار ناموفق بود: {last}") from last
