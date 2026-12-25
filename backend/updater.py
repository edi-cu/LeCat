"""In-app update check and download from GitHub Releases (edi-cu/LeCat)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from .config import APP_VERSION, data_dir

UPDATE_REPO = "edi-cu/LeCat"
RELEASES_API = f"https://api.github.com/repos/{UPDATE_REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{UPDATE_REPO}/releases"
RELEASE_DOWNLOAD_PREFIX = f"https://github.com/{UPDATE_REPO}/releases/download/"

_CHECK_TTL = 300.0
_check_lock = threading.Lock()
_last_check: dict = {}

_dl_lock = threading.RLock()
_dl_thread: threading.Thread | None = None
_dl_cancel = threading.Event()
_dl_state = {
    "state": "idle",
    "filename": "",
    "downloaded_bytes": 0,
    "total_bytes": 0,
    "percent": 0.0,
    "speed_bps": 0.0,
    "error": "",
    "path": "",
    "sha256": "",
    "expected_sha256": "",
}
CHUNK_SIZE = 128 * 1024


def _version_tuple(value: str) -> tuple:
    text = str(value or "").strip().lower()
    if text.startswith("v"):
        text = text[1:]
    parts = re.findall(r"\d+", text)
    nums = [int(p) for p in parts[:4]]
    while len(nums) < 4:
        nums.append(0)
    return tuple(nums)


def is_newer(latest: str, current: str = APP_VERSION) -> bool:
    return _version_tuple(latest) > _version_tuple(current)


def _github_get(url: str, proxy: str = "", timeout: int = 12) -> dict:
    headers = {
        "User-Agent": "LeCat-Updater",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    req = urllib.request.Request(url, headers=headers)
    opener = urllib.request.build_opener()
    if proxy:
        p = proxy if "://" in proxy else "http://" + proxy
        if not p.lower().startswith("socks"):
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({"http": p, "https": p}))
    with opener.open(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _recommended_asset(assets: list[dict]) -> dict | None:
    def rank(asset: dict) -> tuple:
        name = str(asset.get("name") or "").lower()
        score = 8
        if name.endswith(".exe") and ("setup" in name or "installer" in name):
            score = 0
        elif name.endswith(".exe"):
            score = 1
        elif name.endswith(".msi"):
            score = 2
        elif name.endswith(".zip") and ("win" in name or "windows" in name):
            score = 3
        elif name.endswith(".zip"):
            score = 4
        return (score, name)

    cleaned = [
        a for a in assets
        if isinstance(a, dict) and (a.get("download_url") or a.get("browser_download_url"))
    ]
    if not cleaned:
        return None
    return sorted(cleaned, key=rank)[0]


def check_updates(proxy: str = "", force: bool = False) -> dict:
    """Return update information from the latest GitHub Release."""
    base = {
        "current_version": APP_VERSION,
        "latest_version": "",
        "update_available": False,
        "no_release": False,
        "release_name": "",
        "release_notes": "",
        "release_url": RELEASES_PAGE,
        "published_at": "",
        "assets": [],
        "recommended_asset": None,
        "error": "",
        "checked_at": time.time(),
    }
    with _check_lock:
        cached = dict(_last_check) if _last_check else None
    if cached and not force and time.time() - float(cached.get("cached_at", 0)) < _CHECK_TTL:
        cached.pop("cached_at", None)
        return cached
    result = dict(base)
    try:
        release = _github_get(RELEASES_API, proxy=proxy)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            result["no_release"] = True
            result["error"] = "هنوز نسخه جدیدی منتشر نشده است."
        elif exc.code in (403, 429):
            result["error"] = "بررسی آپدیت فعلاً ممکن نیست؛ کمی بعد دوباره تلاش کن."
        else:
            result["error"] = f"بررسی آپدیت ناموفق بود (HTTP {exc.code})."
        result["checked_at"] = time.time()
        with _check_lock:
            _last_check.clear()
            _last_check.update(result)
            _last_check["cached_at"] = time.time()
        return result
    except Exception:
        result["error"] = "اتصال برقرار نشد. اینترنت را بررسی کن و دوباره تلاش کن."
        result["checked_at"] = time.time()
        with _check_lock:
            _last_check.clear()
            _last_check.update(result)
            _last_check["cached_at"] = time.time()
        return result

    if not isinstance(release, dict):
        result["error"] = "پاسخ نامعتبر از سرور آپدیت دریافت شد."
        return result
    tag = str(release.get("tag_name") or "").strip()
    assets_raw = release.get("assets") if isinstance(release.get("assets"), list) else []
    assets = []
    for asset in assets_raw:
        if not isinstance(asset, dict):
            continue
        assets.append({
            "id": asset.get("id"),
            "name": str(asset.get("name") or "update-file"),
            "size": int(asset.get("size") or 0),
            "download_url": str(asset.get("browser_download_url") or ""),
            "digest": str(asset.get("digest") or ""),
        })
    result.update({
        "latest_version": tag.lstrip("vV"),
        "tag_name": tag,
        "update_available": bool(tag) and is_newer(tag, APP_VERSION),
        "release_name": str(release.get("name") or tag or ""),
        "release_notes": str(release.get("body") or "")[:6000],
        "release_url": str(release.get("html_url") or RELEASES_PAGE),
        "published_at": str(release.get("published_at") or ""),
        "assets": assets,
        "recommended_asset": _recommended_asset(assets),
        "checked_at": time.time(),
    })
    cache_copy = dict(result)
    with _check_lock:
        _last_check.clear()
        _last_check.update(result)
        _last_check["cached_at"] = time.time()
    return cache_copy


# --------------------------- download ---------------------------

def updates_dir() -> Path:
    folder = data_dir() / "updates"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _safe_filename(name: str) -> str:
    base = Path(str(name or "LeCat-Update.zip")).name
    base = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", base).strip(" .")
    return base or "LeCat-Update.zip"


def _safe_download_url(url: str) -> str:
    raw = str(url or "").strip()
    parsed = urllib.parse.urlparse(raw)
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("آدرس دانلود آپدیت معتبر نیست.") from exc
    host = (parsed.hostname or "").lower()
    path = urllib.parse.unquote(parsed.path or "")
    if (
        not raw.startswith(RELEASE_DOWNLOAD_PREFIX)
        or parsed.scheme.lower() != "https"
        or host != "github.com"
        or parsed.username
        or parsed.password
        or port not in (None, 443)
        or not path.startswith(f"/{UPDATE_REPO}/releases/download/")
        or ".." in path.split("/")
    ):
        raise ValueError("آدرس دانلود آپدیت معتبر نیست.")
    return raw


def _safe_redirect_url(url: str) -> str:
    raw = str(url or "").strip()
    parsed = urllib.parse.urlparse(raw)
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("آدرس هدایت دانلود آپدیت معتبر نیست.") from exc
    host = (parsed.hostname or "").lower()
    allowed_host = host == "github.com" or host.endswith(".githubusercontent.com")
    if (
        parsed.scheme.lower() != "https"
        or not allowed_host
        or parsed.username
        or parsed.password
        or port not in (None, 443)
    ):
        raise ValueError("آدرس هدایت دانلود آپدیت معتبر نیست.")
    return raw


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urllib.parse.urljoin(req.full_url, newurl)
        _safe_redirect_url(target)
        return super().redirect_request(req, fp, code, msg, headers, target)


def _parse_sha256(digest: str) -> str:
    text = str(digest or "").strip().lower()
    if text.startswith("sha256:"):
        text = text[len("sha256:"):]
    return text if re.fullmatch(r"[0-9a-f]{64}", text) else ""


def _status_copy() -> dict:
    with _dl_lock:
        state = dict(_dl_state)
    state["total_bytes"] = int(state.get("total_bytes") or 0)
    state["downloaded_bytes"] = int(state.get("downloaded_bytes") or 0)
    total = state["total_bytes"]
    state["percent"] = round(min(100.0, state["downloaded_bytes"] * 100.0 / total), 2) if total > 0 else 0.0
    return state


def download_status() -> dict:
    return _status_copy()


def _run_update_download(url: str, filename: str, expected_size: int = 0,
                         expected_sha256: str = "", proxy: str = "") -> None:
    global _dl_thread
    cancel = _dl_cancel
    dest = updates_dir() / filename
    part = updates_dir() / (filename + ".part")
    try:
        download_url = _safe_download_url(url)
        sha_expected = _parse_sha256(expected_sha256)
        if not sha_expected:
            raise RuntimeError("کد بررسی سلامت (sha256) برای این آپدیت در دسترس نیست؛ لطفاً فایل نصبی را دستی دانلود کن.")
        headers = {"User-Agent": "LeCat-Updater"}
        pos = part.stat().st_size if part.exists() else 0
        if expected_size and pos >= expected_size:
            pos = 0
            part.unlink(missing_ok=True)
        if pos > 0:
            headers["Range"] = f"bytes={pos}-"
        req = urllib.request.Request(download_url, headers=headers)
        opener = urllib.request.build_opener(_SafeRedirectHandler())
        if proxy:
            p = proxy if "://" in proxy else "http://" + proxy
            if not p.lower().startswith("socks"):
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({"http": p, "https": p}), _SafeRedirectHandler())
        with opener.open(req, timeout=60) as resp:
            final_url = getattr(resp, "geturl", lambda: "")()
            if final_url and final_url != download_url:
                _safe_redirect_url(final_url)
            append = bool(pos and getattr(resp, "status", 200) == 206)
            if not append:
                pos = 0
            total = int(resp.headers.get("Content-Length") or 0)
            total = expected_size or (total + pos if append else total)
            with _dl_lock:
                _dl_state.update(state="downloading", total_bytes=total, downloaded_bytes=pos)
            last_time = time.monotonic()
            last_pos = pos
            with open(part, "ab" if append else "wb") as fh:
                while True:
                    if cancel.is_set():
                        with _dl_lock:
                            _dl_state.update(state="idle", speed_bps=0.0)
                        return
                    chunk = resp.read(CHUNK_SIZE)
                    if not chunk:
                        break
                    fh.write(chunk)
                    pos += len(chunk)
                    now = time.monotonic()
                    if now - last_time >= 0.4:
                        speed = max(0.0, (pos - last_pos) / (now - last_time))
                        last_time, last_pos = now, pos
                        with _dl_lock:
                            _dl_state.update(downloaded_bytes=pos, speed_bps=speed,
                                             total_bytes=total or pos)
        if cancel.is_set():
            with _dl_lock:
                _dl_state.update(state="idle", speed_bps=0.0)
            return
        if not part.exists():
            raise RuntimeError("فایل آپدیت دریافت نشد.")
        if expected_size and part.stat().st_size != expected_size:
            raise RuntimeError("حجم فایل دانلودشده با نسخه رسمی یکسان نیست.")
        file_sha = ""
        digest = hashlib.sha256()
        with open(part, "rb") as fh:
            for block in iter(lambda: fh.read(1024 * 1024), b""):
                digest.update(block)
        file_sha = digest.hexdigest()
        if not sha_expected or file_sha.lower() != sha_expected.lower():
            part.unlink(missing_ok=True)
            raise RuntimeError("بررسی سلامت فایل آپدیت ناموفق بود.")
        os.replace(part, dest)
        with _dl_lock:
            _dl_state.update(state="done", downloaded_bytes=dest.stat().st_size,
                             total_bytes=dest.stat().st_size, percent=100.0,
                             speed_bps=0.0, error="", path=str(dest), sha256=file_sha,
                             expected_sha256=sha_expected)
    except Exception as exc:
        with _dl_lock:
            _dl_state.update(state="error", error=str(exc) or "دانلود آپدیت ناموفق بود.", speed_bps=0.0)
    finally:
        with _dl_lock:
            _dl_thread = None


def start_download(url: str, filename: str = "LeCat-Update.zip", expected_size: int = 0,
                   digest: str = "", proxy: str = "") -> dict:
    global _dl_thread, _dl_cancel
    safe_url = _safe_download_url(url)
    name = _safe_filename(filename)
    sha = _parse_sha256(digest)
    if not sha:
        raise ValueError("کد بررسی سلامت (sha256) برای این آپدیت در دسترس نیست؛ لطفاً فایل نصبی را دستی دانلود کن.")
    with _dl_lock:
        if _dl_thread is not None and _dl_thread.is_alive():
            return _status_copy()
        _dl_state.update(state="downloading", filename=name, downloaded_bytes=0,
                         total_bytes=max(0, int(expected_size or 0)), percent=0.0,
                         speed_bps=0.0, error="", path="", sha256="", expected_sha256=sha)
        try:
            part = updates_dir() / (name + ".part")
            if part.exists():
                existing = part.stat().st_size
                _dl_state["downloaded_bytes"] = existing
        except OSError:
            pass
        _dl_cancel = threading.Event()
        _dl_thread = threading.Thread(
            target=_run_update_download,
            args=(safe_url, name, max(0, int(expected_size or 0)), sha, proxy),
            name="lecat-update-download", daemon=True,
        )
        _dl_thread.start()
        return _status_copy()


def cancel_download() -> dict:
    with _dl_lock:
        _dl_cancel.set()
    return _status_copy()


def reset_download() -> dict:
    with _dl_lock:
        if _dl_state.get("state") not in ("downloading", "starting"):
            _dl_state.update(state="idle", filename="", downloaded_bytes=0, total_bytes=0,
                             percent=0.0, speed_bps=0.0, error="", path="", sha256="",
                             expected_sha256="")
    return _status_copy()


# --------------------------- install & cleanup ---------------------------

def _pending_marker_path() -> Path:
    return updates_dir() / "install_pending.json"


def _try_cleanup_pending_install() -> bool:
    marker = _pending_marker_path()
    if not marker.exists():
        return True
    try:
        info = json.loads(marker.read_text(encoding="utf-8"))
    except Exception:
        info = {}
    ok = True
    for key in ("runner_path", "downloaded_path"):
        raw = str(info.get(key) or "").strip()
        if not raw:
            continue
        p = Path(raw)
        try:
            if p.exists():
                p.unlink()
        except OSError:
            ok = False
    if ok:
        try:
            marker.unlink(missing_ok=True)
        except OSError:
            ok = False
    return ok


def cleanup_installed_update(retry_seconds: float = 0.0) -> None:
    """Delete leftover installer runner/download files after an update install."""
    try:
        if _try_cleanup_pending_install() or retry_seconds <= 0:
            return
    except Exception:
        return

    def worker() -> None:
        for _ in range(10):
            time.sleep(max(0.5, float(retry_seconds)))
            try:
                if _try_cleanup_pending_install():
                    return
            except Exception:
                return

    threading.Thread(target=worker, name="lecat-update-cleanup", daemon=True).start()


def install_downloaded_update() -> dict:
    """Run the downloaded installer detached and remove the downloaded update file."""
    with _dl_lock:
        state = str(_dl_state.get("state") or "")
        path_text = str(_dl_state.get("path") or "")
        expected_sha = _parse_sha256(_dl_state.get("expected_sha256") or _dl_state.get("sha256") or "")
    if state != "done" or not path_text:
        raise ValueError("فایل آپدیت هنوز کامل دانلود نشده است.")
    if not expected_sha:
        raise ValueError("کد بررسی سلامت (sha256) برای این آپدیت در دسترس نیست؛ لطفاً فایل نصبی را دستی دانلود کن.")
    src = Path(path_text)
    try:
        src_resolved = src.resolve()
        updates_root = updates_dir().resolve()
    except OSError as exc:
        raise ValueError("مسیر فایل آپدیت معتبر نیست.") from exc
    if src_resolved.parent != updates_root or not src_resolved.exists():
        raise ValueError("فایل آپدیت پیدا نشد یا کامل دانلود نشده است.")
    actual = hashlib.sha256()
    try:
        with open(src_resolved, "rb") as fh:
            for block in iter(lambda: fh.read(1024 * 1024), b""):
                actual.update(block)
    except OSError as exc:
        raise ValueError("خواندن فایل آپدیت برای بررسی سلامت ناموفق بود.") from exc
    if actual.hexdigest().lower() != expected_sha.lower():
        raise ValueError("بررسی سلامت فایل آپدیت پیش از نصب ناموفق بود؛ لطفاً فایل را دوباره دانلود کن.")
    suffix = src_resolved.suffix.lower()
    if suffix not in (".exe", ".msi"):
        raise ValueError("فایل دانلودی قابل نصب خودکار نیست؛ لطفاً فایل Setup نسخه جدید را دانلود کن.")

    runner = Path(tempfile.gettempdir()) / f"LeCat-Installer-{uuid.uuid4().hex[:10]}{suffix}"
    try:
        shutil.copy2(src_resolved, runner)
    except OSError as exc:
        raise ValueError(f"آماده‌سازی فایل نصب ناموفق بود: {exc}") from exc

    marker = _pending_marker_path()
    try:
        marker.write_text(json.dumps({
            "runner_path": str(runner),
            "downloaded_path": str(src_resolved),
            "created_at": time.time(),
        }, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass

    if suffix == ".exe":
        cmd = [str(runner), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
               "/CLOSEAPPLICATIONS", "/RESTARTAPPLICATIONS"]
    else:
        cmd = ["msiexec.exe", "/i", str(runner), "/qn", "/norestart"]
    flags = 0
    if os.name == "nt":
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    try:
        subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            creationflags=flags,
        )
    except Exception as exc:
        try:
            runner.unlink(missing_ok=True)
        except OSError:
            pass
        try:
            marker.unlink(missing_ok=True)
        except OSError:
            pass
        raise ValueError(f"اجرای نصب‌کننده ناموفق بود: {exc}") from exc

    # The detached temp copy is used for installation; the downloaded file is no longer needed.
    downloaded_removed = True
    try:
        src_resolved.unlink()
    except OSError:
        downloaded_removed = False
    with _dl_lock:
        _dl_state.update(state="installing", speed_bps=0.0, error="")
    return {"installing": True, "downloaded_removed": downloaded_removed}
