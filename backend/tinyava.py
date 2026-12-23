"""Optional offline tiny-ava voice model downloader for LeCat.

The model is never downloaded automatically: the user starts the download
explicitly from Settings.  Files are stored under
``<data_dir>/models/tiny-ava-v2/`` and served back to the WebView through
``/tinyava-assets/<name>``.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from .config import data_dir

TINYAVA_VERSION = "v2"
TINYAVA_COMMIT = "188fd27c7df8a3672f06ccc172885916256b87e6"
MODEL_DIR_NAME = "tiny-ava-v2"
RAW_BASE = f"https://raw.githubusercontent.com/mallahyari/tiny-ava/{TINYAVA_COMMIT}"
GITHUB_BASE = f"https://github.com/mallahyari/tiny-ava/raw/{TINYAVA_COMMIT}"

# name, repo path, exact size in bytes, SHA-256
MODEL_FILES = [
    {
        "name": "tiny-ava-v2.onnx",
        "path": "demo/assets/tiny-ava-v2.onnx",
        "size": 36034045,
        "sha256": "ee49d4f51882cd7acbcd28ce7ace570e47897018d03db410b6b883bcc818bed2",
        "mirrors": [
            "https://huggingface.co/mehdi-hf/tiny-ava/resolve/main/onnx/tiny-ava-v2.onnx",
        ],
    },
    {
        "name": "g2p_encoder.onnx",
        "path": "demo/assets/g2p/g2p_encoder.onnx",
        "size": 3459754,
        "sha256": "aa22db88525e657f1c1d44ba55ebb1e7e08d8693dcc6a5a22a5c053b518a600f",
        "mirrors": [],
    },
    {
        "name": "g2p_decoder.onnx",
        "path": "demo/assets/g2p/g2p_decoder.onnx",
        "size": 5305604,
        "sha256": "8d6635098a78d9c3c6af4fb0d01f7b6a5f3d4396fc10b0e61959b384c237a4bc",
        "mirrors": [],
    },
    {
        "name": "lexicon_en.tsv",
        "path": "demo/assets/lexicon_en.tsv",
        "size": 3454357,
        "sha256": "3fc930345c6b3cabc533981c4b212fa309eec83913fcdbd42919338270d64b06",
        "mirrors": [],
    },
]

TOTAL_BYTES = sum(int(item["size"]) for item in MODEL_FILES)
ALLOWED_NAMES = {item["name"] for item in MODEL_FILES}
CHUNK_SIZE = 128 * 1024
MAX_ATTEMPTS_PER_FILE = 5

_lock = threading.RLock()
_thread: threading.Thread | None = None
_cancel = threading.Event()
_state = {
    "state": "idle",
    "error": "",
    "current_file": "",
    "file_index": 0,
    "file_count": len(MODEL_FILES),
    "downloaded_bytes": 0,
    "total_bytes": TOTAL_BYTES,
    "percent": 0.0,
    "speed_bps": 0.0,
}


def model_dir() -> Path:
    return data_dir() / "models" / MODEL_DIR_NAME


def _manifest_path() -> Path:
    return model_dir() / "manifest.json"


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_installed() -> bool:
    """Cheap installation check (manifest + exact sizes) used on every status call."""
    folder = model_dir()
    manifest = _manifest_path()
    if not manifest.is_file():
        return False
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
    except Exception:
        return False
    if not isinstance(data, dict) or not data.get("complete") or data.get("version") != TINYAVA_VERSION:
        return False
    for item in MODEL_FILES:
        path = folder / item["name"]
        try:
            if path.stat().st_size != int(item["size"]):
                return False
        except OSError:
            return False
    return True


def verify_files_deep() -> bool:
    """Full size + SHA-256 verification of every model file."""
    folder = model_dir()
    for item in MODEL_FILES:
        path = folder / item["name"]
        try:
            if path.stat().st_size != int(item["size"]):
                return False
            if _sha256_file(path) != item["sha256"]:
                return False
        except OSError:
            return False
    return True


def _urls_for(item: dict) -> list[str]:
    urls = [f"{RAW_BASE}/{item['path']}", f"{GITHUB_BASE}/{item['path']}"]
    urls.extend(item.get("mirrors") or [])
    return urls


def _set_progress(**values) -> None:
    with _lock:
        _state.update(values)


def _current_status() -> dict:
    with _lock:
        state = dict(_state)
        state["state"] = _state["state"]
    installed = verify_installed()
    if installed and state.get("state") != "downloading":
        state["state"] = "idle"
        state["error"] = ""
    state["installed"] = installed
    state["total_bytes"] = TOTAL_BYTES
    state["files"] = [item["name"] for item in MODEL_FILES]
    state["path"] = str(model_dir())
    state["version"] = TINYAVA_VERSION
    if state["state"] == "downloading":
        done = state.get("downloaded_bytes", 0)
        state["percent"] = round(max(0.0, min(100.0, done * 100.0 / max(1, TOTAL_BYTES))), 2)
    elif installed:
        state["downloaded_bytes"] = TOTAL_BYTES
        state["percent"] = 100.0
    else:
        state["percent"] = round(max(0.0, min(100.0, state.get("downloaded_bytes", 0) * 100.0 / max(1, TOTAL_BYTES))), 2)
    return state


def status() -> dict:
    return _current_status()


def _download_one(url: str, dest: Path, expected_size: int, base_done: int, cancel: threading.Event) -> None:
    """Download one file with Range-resume into dest (a .part file)."""
    for attempt in range(1, MAX_ATTEMPTS_PER_FILE + 1):
        if cancel.is_set():
            return
        pos = dest.stat().st_size if dest.exists() else 0
        if pos >= expected_size:
            return
        headers = {"User-Agent": "LeCat/1.0 (offline voice downloader)"}
        if pos > 0:
            headers["Range"] = f"bytes={pos}-"
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=45) as resp:
                append = bool(pos and getattr(resp, "status", 200) == 206)
                mode = "ab" if append else "wb"
                if not append:
                    pos = 0
                last_t = time.monotonic()
                last_pos = pos
                with open(dest, mode) as fh:
                    while True:
                        if cancel.is_set():
                            return
                        chunk = resp.read(CHUNK_SIZE)
                        if not chunk:
                            break
                        fh.write(chunk)
                        pos += len(chunk)
                        now = time.monotonic()
                        if now - last_t >= 0.4:
                            speed = max(0.0, (pos - last_pos) / (now - last_t))
                            last_t, last_pos = now, pos
                            with _lock:
                                _state["downloaded_bytes"] = min(TOTAL_BYTES, base_done + pos)
                                _state["percent"] = round(min(100.0, (base_done + pos) * 100.0 / max(1, TOTAL_BYTES)), 2)
                                _state["speed_bps"] = speed
            with _lock:
                _state["downloaded_bytes"] = min(TOTAL_BYTES, base_done + pos)
                _state["percent"] = round(min(100.0, (base_done + pos) * 100.0 / max(1, TOTAL_BYTES)), 2)
            if dest.exists() and dest.stat().st_size >= expected_size:
                return
        except Exception:
            if cancel.is_set():
                return
            time.sleep(min(3.0, 0.5 * attempt))
    raise RuntimeError("دریافت فایل پس از چند تلاش ناموفق بود")


def _download_file(item: dict, file_index: int, base_done: int, cancel: threading.Event) -> None:
    folder = model_dir()
    folder.mkdir(parents=True, exist_ok=True)
    final = folder / item["name"]
    expected = int(item["size"])
    if final.exists():
        try:
            if final.stat().st_size == expected and _sha256_file(final) == item["sha256"]:
                _set_progress(current_file=item["name"], file_index=file_index + 1,
                              downloaded_bytes=base_done + expected)
                return
        except OSError:
            pass
        try:
            final.unlink()
        except OSError:
            pass
    part = folder / (item["name"] + ".part")
    last_error: Exception | None = None
    for url in _urls_for(item):
        if cancel.is_set():
            return
        try:
            _set_progress(current_file=item["name"], file_index=file_index + 1, error="")
            _download_one(url, part, expected, base_done, cancel)
        except Exception as exc:  # try next mirror
            last_error = exc
            continue
        if cancel.is_set():
            return
        if not part.exists() or part.stat().st_size != expected:
            last_error = RuntimeError("حجم فایل دانلودشده با نسخه موردانتظار یکسان نیست")
            continue
        if _sha256_file(part) != item["sha256"]:
            try:
                part.unlink()
            except OSError:
                pass
            last_error = RuntimeError("بررسی سلامت فایل ناموفق بود")
            continue
        os.replace(part, final)
        _set_progress(downloaded_bytes=base_done + expected)
        return
    raise RuntimeError(str(last_error) if last_error else "دریافت فایل ناموفق بود")


def _run_download() -> None:
    cancel = _cancel
    try:
        folder = model_dir()
        folder.mkdir(parents=True, exist_ok=True)
        # Clean any manifest so a half-finished update is never treated as installed.
        try:
            _manifest_path().unlink(missing_ok=True)
        except OSError:
            pass
        base_done = 0
        for index, item in enumerate(MODEL_FILES):
            if cancel.is_set():
                with _lock:
                    _state.update(state="idle", current_file="", speed_bps=0.0)
                return
            _download_file(item, index, base_done, cancel)
            base_done += int(item["size"])
        if cancel.is_set():
            with _lock:
                _state.update(state="idle", current_file="", speed_bps=0.0)
            return
        if not verify_files_deep():
            raise RuntimeError("بررسی نهایی فایل‌های مدل ناموفق بود")
        manifest = {
            "version": TINYAVA_VERSION,
            "commit": TINYAVA_COMMIT,
            "complete": True,
            "total_bytes": TOTAL_BYTES,
            "files": {
                item["name"]: {"size": int(item["size"]), "sha256": item["sha256"]}
                for item in MODEL_FILES
            },
        }
        tmp = _manifest_path().with_suffix(".tmp")
        tmp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, _manifest_path())
        with _lock:
            _state.update(state="idle", error="", current_file="", speed_bps=0.0,
                          downloaded_bytes=TOTAL_BYTES, percent=100.0, file_index=len(MODEL_FILES))
    except Exception as exc:
        with _lock:
            _state.update(state="error", error=str(exc) or "دانلود مدل ناموفق بود", speed_bps=0.0)
    finally:
        with _lock:
            global _thread
            _thread = None


def start_download() -> dict:
    global _thread, _cancel
    with _lock:
        if _thread is not None and _thread.is_alive():
            return _current_status()
        if verify_installed():
            _state.update(state="idle", error="", downloaded_bytes=TOTAL_BYTES, percent=100.0)
            return _current_status()
        _cancel = threading.Event()
        _state.update(state="downloading", error="", current_file="", file_index=0,
                      downloaded_bytes=0, total_bytes=TOTAL_BYTES, percent=0.0, speed_bps=0.0)
        # Show any already-downloaded partial files as progress.
        try:
            existing = 0
            for item in MODEL_FILES:
                p = model_dir() / item["name"]
                if p.exists() and p.stat().st_size == int(item["size"]):
                    existing += int(item["size"])
                part = model_dir() / (item["name"] + ".part")
                if part.exists():
                    existing += min(part.stat().st_size, int(item["size"]))
                    break
            _state["downloaded_bytes"] = min(TOTAL_BYTES, existing)
        except OSError:
            pass
        _thread = threading.Thread(target=_run_download, name="lecat-tinyava-download", daemon=True)
        _thread.start()
        return _current_status()


def cancel_download() -> dict:
    with _lock:
        _cancel.set()
    return _current_status()


def delete_model() -> dict:
    global _thread
    with _lock:
        _cancel.set()
        thread = _thread
    if thread is not None and thread.is_alive():
        thread.join(timeout=3.0)
        if thread.is_alive():
            raise RuntimeError("دانلود در حال انجام است؛ اول آن را لغو کن و دوباره تلاش کن.")
    folder = model_dir()
    if folder.exists():
        shutil.rmtree(folder, ignore_errors=True)
    with _lock:
        _state.update(state="idle", error="", current_file="", file_index=0,
                      downloaded_bytes=0, total_bytes=TOTAL_BYTES, percent=0.0, speed_bps=0.0)
    return _current_status()


def asset_path(name: str) -> Path | None:
    """Return the path of an installed model asset (served to the WebView)."""
    if name not in {item["name"] for item in MODEL_FILES}:
        return None
    path = model_dir() / name
    return path if path.is_file() else None
