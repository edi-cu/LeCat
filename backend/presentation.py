"""PowerPoint (.pptx) generation and optional Gamma.app API integration for LeCat."""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from .config import output_dir, resolve_export_dir, safe_folder_name
from .exporter import ExportError, slugify, unique_path

GAMMA_API_BASE = "https://public-api.gamma.app/v1.0"
GAMMA_MAX_CARDS = 10


def _fa_digits(text: str) -> str:
    return str(text).translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))


def _has_persian(text: str) -> bool:
    return bool(re.search(r"[\u0600-\u06FF]", str(text or "")))


def normalize_slides(presentation: dict, fallback_title: str = "پاورپوینت LeCat") -> dict:
    """Normalize AI/JSON output into {title, subtitle, slides:[{title, bullets, notes}]}."""
    data = presentation if isinstance(presentation, dict) else {}
    slides_in = data.get("slides") if isinstance(data.get("slides"), list) else []
    slides = []
    for item in slides_in:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        bullets_raw = item.get("bullets") if isinstance(item.get("bullets"), list) else []
        bullets = [str(b).strip() for b in bullets_raw if str(b).strip()]
        notes = str(item.get("notes") or "").strip()
        if not title and not bullets:
            continue
        slides.append({"title": title or "اسلاید", "bullets": bullets[:8], "notes": notes})
    return {
        "title": str(data.get("title") or fallback_title).strip() or fallback_title,
        "subtitle": str(data.get("subtitle") or "").strip(),
        "slides": slides[:40],
    }


def build_pptx(presentation: dict, path: Path, subtitle: str = "") -> Path:
    """Render a normalized presentation to a styled RTL PowerPoint file."""
    try:
        from pptx import Presentation
        from pptx.util import Inches, Pt, Emu
        from pptx.dml.color import RGBColor
        from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
        from pptx.enum.shapes import MSO_SHAPE
        from pptx.oxml.ns import qn
    except ImportError as exc:
        raise ExportError("کتابخانه python-pptx نصب نیست؛ ساخت پاورپوینت در دسترس نیست.") from exc

    data = normalize_slides(presentation)
    slides_data = data["slides"] or [{"title": data["title"], "bullets": [], "notes": ""}]
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank = prs.slide_layouts[6]

    CREAM = RGBColor(0xFF, 0xFD, 0xF8)
    DARK = RGBColor(0x1F, 0x2A, 0x44)
    INK = RGBColor(0x2B, 0x2B, 0x2B)
    GOLD = RGBColor(0xF5, 0xB8, 0x2E)
    MUTED = RGBColor(0x7A, 0x70, 0x60)
    FONT = "Tahoma"

    def set_rtl(paragraph, rtl: bool = True) -> None:
        pPr = paragraph._p.get_or_add_pPr()
        if rtl:
            pPr.set("rtl", "1")
            pPr.set("algn", "r")
            paragraph.alignment = PP_ALIGN.RIGHT
        else:
            pPr.set("rtl", "0")
            pPr.set("algn", "l")
            paragraph.alignment = PP_ALIGN.LEFT

    def add_textbox(slide, left, top, width, height, text, *, size=20, bold=False,
                    color=DARK, align="right", anchor=None):
        box = slide.shapes.add_textbox(left, top, width, height)
        tf = box.text_frame
        tf.word_wrap = True
        tf.margin_left = Inches(0.05)
        tf.margin_right = Inches(0.05)
        tf.margin_top = Inches(0.03)
        tf.margin_bottom = Inches(0.03)
        if anchor is not None:
            tf.vertical_anchor = anchor
        p = tf.paragraphs[0]
        rtl = _has_persian(text)
        set_rtl(p, rtl)
        if align == "center":
            p.alignment = PP_ALIGN.CENTER
            p._p.get_or_add_pPr().set("algn", "ctr")
        run = p.add_run()
        run.text = text
        run.font.name = FONT
        run.font.size = Pt(size)
        run.font.bold = bold
        run.font.color.rgb = color
        try:
            rPr = run._r.get_or_add_rPr()
            rPr.set("lang", "fa-IR" if rtl else "en-US")
            ea = rPr.find(qn("a:ea"))
            if ea is None:
                ea = rPr.makeelement(qn("a:ea"), {})
                rPr.append(ea)
            ea.set("typeface", FONT)
        except Exception:
            pass
        return box

    def paint_bg(slide, color) -> None:
        bg = slide.background
        fill = bg.fill
        fill.solid()
        fill.fore_color.rgb = color

    def add_rect(slide, left, top, width, height, color):
        shape = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, left, top, width, height)
        shape.fill.solid()
        shape.fill.fore_color.rgb = color
        shape.line.fill.background()
        return shape

    # Title slide
    title_slide = prs.slides.add_slide(blank)
    paint_bg(title_slide, CREAM)
    add_rect(title_slide, Inches(0), Inches(0), Inches(0.32), prs.slide_height, GOLD)
    add_rect(title_slide, Inches(0.32), Inches(0), Inches(0.08), prs.slide_height, DARK)
    add_textbox(title_slide, Inches(0.9), Inches(1.7), Inches(11.6), Inches(1.9),
                data["title"], size=40, bold=True, color=DARK, align="center")
    sub = data["subtitle"] or subtitle
    if sub:
        add_textbox(title_slide, Inches(1.2), Inches(3.75), Inches(11.0), Inches(0.9),
                    sub, size=20, color=MUTED, align="center")
    add_rect(title_slide, Inches(5.67), Inches(4.9), Inches(2.0), Inches(0.07), GOLD)
    add_textbox(title_slide, Inches(1.2), Inches(6.45), Inches(11.0), Inches(0.5),
                "ساخته‌شده با LeCat", size=13, color=MUTED, align="center")

    for slide_info in slides_data:
        slide = prs.slides.add_slide(blank)
        paint_bg(slide, CREAM)
        add_rect(slide, Inches(0), Inches(0), Inches(0.20), prs.slide_height, GOLD)
        add_textbox(slide, Inches(0.65), Inches(0.38), Inches(12.0), Inches(0.95),
                    slide_info.get("title") or "—", size=28, bold=True, color=DARK)
        add_rect(slide, Inches(0.65), Inches(1.32), Inches(11.8), Inches(0.045), GOLD)
        bullets = slide_info.get("bullets") or []
        top = Inches(1.75)
        height = Inches(5.25)
        if bullets:
            box = slide.shapes.add_textbox(Inches(0.75), top, Inches(11.8), height)
            tf = box.text_frame
            tf.word_wrap = True
            tf.margin_left = Inches(0.05)
            tf.margin_right = Inches(0.05)
            n = len(bullets)
            size = 22 if n <= 4 else (19 if n <= 6 else 16)
            if max(len(b) for b in bullets) > 110:
                size = max(14, size - 2)
            for idx, bullet in enumerate(bullets):
                p = tf.paragraphs[0] if idx == 0 else tf.add_paragraph()
                rtl = _has_persian(bullet)
                set_rtl(p, rtl)
                p.space_after = Pt(10)
                marker = "◆ " if rtl else "◆ "
                run = p.add_run()
                run.text = marker + str(bullet)
                run.font.name = FONT
                run.font.size = Pt(size)
                run.font.color.rgb = INK
                try:
                    rPr = run._r.get_or_add_rPr()
                    rPr.set("lang", "fa-IR" if rtl else "en-US")
                    ea = rPr.find(qn("a:ea"))
                    if ea is None:
                        ea = rPr.makeelement(qn("a:ea"), {})
                        rPr.append(ea)
                    ea.set("typeface", FONT)
                except Exception:
                    pass
            # Color the bullet marker separately is complex; keep text uniform.
        else:
            add_textbox(slide, Inches(0.9), Inches(2.2), Inches(11.5), Inches(2.0),
                        "—", size=22, color=MUTED)
        notes = slide_info.get("notes")
        if notes:
            try:
                slide.notes_slide.notes_text_frame.text = notes
            except Exception:
                pass

    path.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(path))
    return path


def export_presentation(presentation: dict, title: str, source_title: str = "",
                        out_dir: Path | None = None) -> Path:
    """Save a presentation into outputs/پاورپوینت‌ها/<source>/."""
    data = normalize_slides(presentation, fallback_title=title or "پاورپوینت LeCat")
    if out_dir is not None:
        folder = Path(out_dir)
        folder.mkdir(parents=True, exist_ok=True)
    else:
        folder = resolve_export_dir("presentation", source_title)
    stem = slugify(title or data["title"], "presentation")
    path = unique_path(folder, stem, ".pptx")
    build_pptx(data, path, subtitle=source_title)
    return path


# --------------------------- Gamma.app API ---------------------------

class GammaError(Exception):
    pass


def _gamma_headers(api_key: str) -> dict:
    return {
        "Content-Type": "application/json",
        "X-API-KEY": (api_key or "").strip(),
        "Accept": "application/json",
        "User-Agent": "LeCat/1.0",
    }


def _gamma_request(method: str, url: str, api_key: str, payload: dict | None = None,
                   timeout: int = 30, proxy: str = "") -> dict:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, headers=_gamma_headers(api_key), method=method)
    opener = urllib.request.build_opener()
    if proxy:
        p = proxy if "://" in proxy else "http://" + proxy
        if p.lower().startswith("socks"):
            raise GammaError("پروکسی SOCKS برای Gamma پشتیبانی نمی‌شود؛ از پروکسی HTTP استفاده کن.")
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({"http": p, "https": p}))
    try:
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        body = ""
        try:
            body = exc.read().decode("utf-8", errors="replace")
        except Exception:
            pass
        message = ""
        try:
            parsed = json.loads(body)
            err = parsed.get("error") if isinstance(parsed, dict) else None
            message = str((err.get("message") if isinstance(err, dict) else err) or parsed.get("message") or "")
        except Exception:
            message = body
        if exc.code == 401:
            raise GammaError("کلید API گاما معتبر نیست. کلید را از gamma.app/settings/api-keys بگیر و دوباره وارد کن.") from exc
        if exc.code == 403:
            raise GammaError("اعتبار (Credits) حساب گاما کافی نیست یا دسترسی این کلید محدود است.") from exc
        if exc.code == 429:
            raise GammaError("Gamma الان شلوغ است یا تعداد کارهای هم‌زمان مجاز پر شده؛ کمی بعد دوباره تلاش کن.") from exc
        raise GammaError(f"خطای Gamma: {message or ('HTTP ' + str(exc.code))}"[:300]) from exc
    except urllib.error.URLError as exc:
        raise GammaError("اتصال به Gamma.app برقرار نشد. اینترنت و پروکسی را بررسی کن.") from exc
    except TimeoutError as exc:
        raise GammaError("درخواست به Gamma.app بیش از حد طول کشید.") from exc
    try:
        return json.loads(raw) if raw else {}
    except json.JSONDecodeError as exc:
        raise GammaError("پاسخ نامعتبر از Gamma.app دریافت شد.") from exc


def start_gamma_generation(api_key: str, prompt: str, title: str, num_cards: int = 8,
                           proxy: str = "", base_url: str = "") -> dict:
    cards = max(1, min(GAMMA_MAX_CARDS, int(num_cards or 8)))
    base = (base_url or GAMMA_API_BASE).rstrip("/")
    payload = {
        "prompt": prompt,
        "format": "presentation",
        "numCards": cards,
        "exportAs": "pptx",
        "additionalInstructions": (
            "The presentation must be in Persian (Farsi), right-to-left layout, "
            "clean and educational, matching the source content. Keep slide text concise."
        ),
    }
    if title:
        payload["title"] = title[:500]
    data = _gamma_request("POST", f"{base}/agent/generations", api_key, payload, timeout=40, proxy=proxy)
    generation_id = str(data.get("generationId") or "")
    if not generation_id:
        raise GammaError("شناسه تولید از Gamma دریافت نشد.")
    return {"generation_id": generation_id, "warnings": data.get("warnings") or []}


def get_gamma_generation(api_key: str, generation_id: str, proxy: str = "", base_url: str = "") -> dict:
    base = (base_url or GAMMA_API_BASE).rstrip("/")
    return _gamma_request("GET", f"{base}/agent/generations/{urllib.parse.quote(generation_id)}",
                          api_key, timeout=30, proxy=proxy)


# Background job tracking (only one Gamma job at a time)
_gamma_lock = threading.RLock()
_gamma_cancel = threading.Event()
_gamma_thread: threading.Thread | None = None
_gamma_state: dict = {
    "state": "idle",
    "generation_id": "",
    "progress": None,
    "gamma_url": "",
    "export_url": "",
    "error": "",
    "warnings": [],
    "credits": None,
    "title": "",
    "source_title": "",
    "history_id": None,
    "started_at": 0,
    "finished_at": 0,
}


def gamma_status() -> dict:
    with _gamma_lock:
        return dict(_gamma_state)


def _set_gamma(**values) -> None:
    with _gamma_lock:
        _gamma_state.update(values)


def set_gamma_history_id(history_id) -> None:
    with _gamma_lock:
        _gamma_state["history_id"] = history_id


def _gamma_worker(api_key: str, prompt: str, title: str, num_cards: int,
                  source_title: str, proxy: str, base_url: str,
                  on_complete=None) -> None:
    global _gamma_thread
    cancel = _gamma_cancel
    try:
        started = start_gamma_generation(api_key, prompt, title, num_cards, proxy=proxy, base_url=base_url)
        gen_id = started["generation_id"]
        _set_gamma(generation_id=gen_id, state="running", warnings=started.get("warnings") or [])
        deadline = time.time() + 22 * 60
        while time.time() < deadline and not cancel.is_set():
            result = get_gamma_generation(api_key, gen_id, proxy=proxy, base_url=base_url)
            status = str(result.get("status") or "").lower()
            progress = result.get("progress") if isinstance(result.get("progress"), dict) else None
            if status == "completed":
                gamma = result.get("gamma") if isinstance(result.get("gamma"), dict) else {}
                warnings = result.get("warnings") or []
                _set_gamma(
                    state="completed",
                    gamma_url=str(gamma.get("gammaUrl") or ""),
                    export_url=str(result.get("exportUrl") or ""),
                    warnings=warnings,
                    credits=result.get("credits"),
                    progress=None,
                    finished_at=time.time(),
                )
                if on_complete is not None:
                    try:
                        on_complete(gamma_status())
                    except Exception:
                        pass
                return
            if status == "failed":
                err = result.get("error")
                if isinstance(err, dict):
                    msg = str(err.get("message") or err.get("reason") or err)
                else:
                    msg = str(err or "ساخت پاورپوینت در Gamma ناموفق بود.")
                _set_gamma(state="error", error=msg[:400], progress=None, finished_at=time.time())
                return
            _set_gamma(state="running", progress=progress)
            for _ in range(50):
                if cancel.is_set():
                    break
                time.sleep(0.1)
        if cancel.is_set():
            _set_gamma(state="idle", progress=None, finished_at=time.time())
        else:
            _set_gamma(state="error", error="زمان انتظار برای Gamma تمام شد. می‌توانی بعداً نتیجه را در حساب گاما ببینی.",
                       progress=None, finished_at=time.time())
    except GammaError as exc:
        _set_gamma(state="error", error=str(exc), progress=None, finished_at=time.time())
    except Exception as exc:
        _set_gamma(state="error", error=f"خطای غیرمنتظره در ارتباط با Gamma: {exc}", progress=None, finished_at=time.time())
    finally:
        with _gamma_lock:
            _gamma_thread = None


def start_gamma_job(api_key: str, prompt: str, title: str, num_cards: int = 8,
                    source_title: str = "", proxy: str = "", base_url: str = "",
                    on_complete=None) -> dict:
    global _gamma_thread, _gamma_cancel
    with _gamma_lock:
        if _gamma_thread is not None and _gamma_thread.is_alive():
            raise GammaError("یک درخواست پاورپوینت Gamma در حال انجام است؛ تا تمام شدن آن صبر کن.")
        if not (api_key or "").strip():
            raise GammaError("برای استفاده از Gamma.app اول کلید API گاما را وارد و ذخیره کن.")
        _gamma_cancel = threading.Event()
        _gamma_state.update(
            state="starting", generation_id="", progress=None, gamma_url="", export_url="",
            error="", warnings=[], credits=None, title=title, source_title=source_title,
            history_id=None, started_at=time.time(), finished_at=0,
        )
        _gamma_thread = threading.Thread(
            target=_gamma_worker,
            args=(api_key.strip(), prompt, title, num_cards, source_title, proxy, base_url, on_complete),
            name="lecat-gamma-job", daemon=True,
        )
        _gamma_thread.start()
        return dict(_gamma_state)


def cancel_gamma_job() -> dict:
    with _gamma_lock:
        _gamma_cancel.set()
        if _gamma_state.get("state") in ("starting", "running"):
            _gamma_state.update(state="idle", progress=None, finished_at=time.time())
    return gamma_status()


def reset_gamma_job() -> dict:
    with _gamma_lock:
        _gamma_cancel.set()
        if _gamma_state.get("state") not in ("starting", "running"):
            _gamma_state.update(state="idle", generation_id="", progress=None, gamma_url="",
                                export_url="", error="", warnings=[], credits=None,
                                title="", source_title="", history_id=None, finished_at=0)
    return gamma_status()


def _safe_gamma_export_url(url: str) -> str:
    parsed = urllib.parse.urlparse(str(url or "").strip())
    if parsed.scheme != "https" or not parsed.netloc:
        raise GammaError("آدرس دانلود خروجی Gamma معتبر نیست.")
    host = parsed.netloc.lower()
    if not (host == "gamma.app" or host.endswith(".gamma.app")):
        raise GammaError("آدرس دانلود خروجی Gamma از دامنه مورد انتظار نیست.")
    return parsed.geturl()


def download_gamma_export(url: str, title: str, source_title: str = "",
                          proxy: str = "") -> Path:
    """Download the exported PPTX/PDF from Gamma into the LeCat output folder."""
    safe_url = _safe_gamma_export_url(url)
    opener = urllib.request.build_opener()
    if proxy:
        p = proxy if "://" in proxy else "http://" + proxy
        if not p.lower().startswith("socks"):
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({"http": p, "https": p}))
    req = urllib.request.Request(safe_url, headers={"User-Agent": "LeCat/1.0"})
    try:
        with opener.open(req, timeout=120) as resp:
            data = resp.read()
            ctype = str(resp.headers.get("Content-Type") or "")
            path_name = urllib.parse.urlparse(resp.geturl()).path
    except Exception as exc:
        raise GammaError(f"دانلود فایل خروجی Gamma ناموفق بود: {exc}") from exc
    if not data:
        raise GammaError("فایل خروجی Gamma خالی بود.")
    suffix = ".pptx"
    lower_name = path_name.lower()
    if lower_name.endswith(".pdf") or ("pdf" in ctype.lower() and "presentation" not in ctype.lower()):
        suffix = ".pdf"
    elif lower_name.endswith(".png") or "image/png" in ctype.lower():
        suffix = ".png"
    elif lower_name.endswith(".zip"):
        suffix = ".zip"
    folder = resolve_export_dir("presentation", source_title)
    stem = slugify(title or "gamma-presentation", "gamma-presentation")
    path = unique_path(folder, stem + "-gamma", suffix)
    path.write_bytes(data)
    return path
