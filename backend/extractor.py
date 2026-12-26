"""Document extraction for LeCat study sources."""

from __future__ import annotations

import html as html_lib
import re
import unicodedata
from html.parser import HTMLParser
from pathlib import Path


class ExtractionError(Exception):
    pass


SUPPORTED_EXTENSIONS = {
    ".pdf", ".docx", ".pptx", ".txt", ".md", ".markdown",
    ".html", ".htm", ".csv", ".json",
}


class _TextHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._skip = 0
        self._block_tags = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section"}

    def handle_starttag(self, tag: str, attrs) -> None:
        t = tag.lower()
        if t in ("script", "style", "noscript"):
            self._skip += 1
        elif t in self._block_tags:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("script", "style", "noscript") and self._skip:
            self._skip -= 1
        elif t in self._block_tags:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)

    def text(self) -> str:
        raw = "".join(self.parts)
        raw = re.sub(r"[ \t]+", " ", raw)
        raw = re.sub(r"\n\s*\n+", "\n\n", raw)
        return raw.strip()


def _decode_text(data: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "utf-16", "cp1256", "windows-1252", "latin-1"):
        try:
            return data.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return data.decode("utf-8", errors="replace")


def clean_text(text: str) -> str:
    if not text:
        return ""
    text = text.replace("\x00", "")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return text.strip()


def _page_entry(page: int, text: str, status: str | None = None) -> dict:
    text = clean_text(text)
    if status is None:
        status = "ok" if len(text) >= 2 else "empty"
    return {"page": page, "text": text, "status": status}


_GOOD_PUNCT = set(".,:;!?؟،؛«»()[]{}%+-=/\\'\"…—–_*#@&•·<>|~^$")
_PERSIAN_PRESENTATION_RANGE = ((0xFB50, 0xFDFF), (0xFE70, 0xFEFF))
_INVISIBLE_MARKS = set("\u200b\u200c\u200d\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069\ufeff")


def assess_text_quality(text: str) -> dict:
    """Flag extracted/OCR text that looks empty, garbled or otherwise unreadable.

    This is a heuristic: it catches common failures of PDF text layers and OCR
    (replacement characters, presentation forms, symbol noise, broken words,
    too few letters) without claiming to understand the content.
    """
    cleaned = clean_text(text)
    if not cleaned:
        return {"ok": False, "score": 0.0, "reason": "empty"}
    visible = [c for c in cleaned if not c.isspace() and c not in _INVISIBLE_MARKS]
    total = len(visible)
    if total == 0:
        return {"ok": False, "score": 0.0, "reason": "empty"}
    if total < 2:
        return {"ok": False, "score": 0.1, "reason": "too_short"}

    letters = 0
    persian_letters = 0
    digits = 0
    good_punct = 0
    bad_chars = 0
    presentation = 0
    symbols = 0
    cats: dict[str, int] = {}
    for c in visible:
        cat = unicodedata.category(c)
        cats[cat] = cats.get(cat, 0) + 1
        code = ord(c)
        if c == "\ufffd" or cat in ("Co", "Cn", "Cs", "Cc", "Cf"):
            bad_chars += 1
            continue
        if any(lo <= code <= hi for lo, hi in _PERSIAN_PRESENTATION_RANGE):
            presentation += 1
            letters += 1
            continue
        if c.isalpha():
            letters += 1
            if "\u0600" <= c <= "\u06FF":
                persian_letters += 1
        elif c.isdigit():
            digits += 1
        elif c in _GOOD_PUNCT:
            good_punct += 1
        else:
            # symbols, emoji, math operators, etc.
            if cat.startswith("S") or cat.startswith("P"):
                symbols += 1
            else:
                symbols += 1

    issues: list[str] = []
    penalties = 0.0
    letter_ratio = letters / total
    bad_ratio = bad_chars / total
    presentation_ratio = presentation / total
    symbol_ratio = symbols / total
    if letters < 2:
        issues.append("no_letters")
        penalties += 0.7
    elif letter_ratio < 0.42:
        issues.append("low_letter_ratio")
        penalties += min(0.6, (0.42 - letter_ratio) * 1.6 + 0.2)
    if bad_ratio > 0.005:
        issues.append("bad_chars")
        penalties += min(0.7, 0.3 + bad_ratio * 4)
    if presentation_ratio > 0.22:
        issues.append("presentation_forms")
        penalties += min(0.5, 0.25 + presentation_ratio * 0.5)
    if symbol_ratio > 0.30:
        issues.append("symbol_noise")
        penalties += min(0.5, (symbol_ratio - 0.30) * 2 + 0.2)

    # Garbage OCR text layers often keep a normal-looking share of letters but
    # are full of punctuation noise and random Latin fragments with no vowels.
    punct_total = sum(v for k, v in cats.items() if k.startswith("P") or k.startswith("S"))
    punctuation_ratio = punct_total / total
    latin_ratio = sum(1 for c in visible if c.isascii() and c.isalpha()) / total
    if punctuation_ratio >= 0.26:
        issues.append("punctuation_noise")
        penalties += min(0.6, 0.3 + (punctuation_ratio - 0.26) * 2)
    edge_chars = ".,:;!?؟،؛«»()[]{}<>\"'“”‘’…—–-*#"
    strange_chars = set("|{}[]^~*#$&<>\\=+_`")
    latin_tokens: list[str] = []
    strange_tokens = 0
    for token in re.split(r"\s+", cleaned):
        core = token.strip(edge_chars)
        if not core:
            continue
        if any(ch in strange_chars for ch in core):
            strange_tokens += 1
        if re.search(r"[A-Za-z]", core):
            latin_tokens.append(core)
    if total and len(latin_tokens) >= 6 and latin_ratio >= 0.25:
        no_vowel = sum(1 for w in latin_tokens if not re.search(r"[aeiouyAEIOUY]", w)) / len(latin_tokens)
        long_cons = sum(1 for w in latin_tokens if re.search(r"[^aeiouyAEIOUY]{4,}", w)) / len(latin_tokens)
        strange_ratio = strange_tokens / max(1, len(re.split(r"\s+", cleaned)))
        if ((no_vowel >= 0.35 or long_cons >= 0.12) and (punctuation_ratio >= 0.15 or strange_ratio >= 0.10)) or strange_ratio >= 0.15:
            issues.append("gibberish_latin")
            penalties += 0.55

    # Repeated-character noise (e.g. "ااااااااااااا" or "##########").
    for run in re.findall(r"(.)\1{11,}", cleaned, flags=re.DOTALL):
        if run not in ("\n", " "):
            issues.append("repeated_chars")
            penalties += 0.45
            break

    words = [w for w in re.split(r"\s+", cleaned) if w]
    if len(words) >= 4:
        avg_len = sum(len(w) for w in words) / len(words)
        singles = sum(1 for w in words if len(w) == 1)
        if avg_len > 17:
            issues.append("garbled_words")
            penalties += 0.35
        if singles / len(words) > 0.55 and avg_len < 4:
            issues.append("fragmented")
            penalties += 0.25
    if len(cleaned) >= 80 and not re.search(r"\s", cleaned):
        issues.append("no_spaces")
        penalties += 0.45

    # A page full of unusual symbols (box drawing, dingbats, etc.) is suspicious.
    weird = sum(v for k, v in cats.items() if k in ("So", "Sk", "Sm", "No") and k not in ("Po",))
    if total and weird / total > 0.34 and letter_ratio < 0.55:
        if "symbol_noise" not in issues:
            issues.append("symbol_noise")
        penalties += 0.2

    score = max(0.0, min(1.0, 1.0 - penalties))
    return {"ok": not issues, "score": round(score, 2), "reason": issues[0] if issues else ""}


def _page_with_quality(page: int, text: str, has_images: bool = False) -> dict:
    cleaned = clean_text(text)
    quality = assess_text_quality(cleaned)
    if has_images and len(cleaned) < 60:
        # Image-based pages with only a watermark/URL or a tiny snippet still need OCR.
        return {"page": page, "text": cleaned, "status": "needs_ocr"}
    if len(cleaned) >= 2 and quality["ok"]:
        return {"page": page, "text": cleaned, "status": "ok"}
    if has_images:
        return {"page": page, "text": cleaned, "status": "needs_ocr"}
    if len(cleaned) >= 2:
        return {"page": page, "text": cleaned, "status": "unclear"}
    return {"page": page, "text": cleaned, "status": "empty"}


def _extract_pdf(path: Path) -> list[dict]:
    errors: list[str] = []
    try:
        try:
            import pymupdf as fitz  # PyMuPDF
        except ImportError:
            import fitz  # type: ignore[no-redef]  # older PyMuPDF
        doc = fitz.open(str(path))
        pages: list[dict] = []
        try:
            if doc.is_encrypted:
                raise ExtractionError("فایل PDF رمزگذاری شده است و قابل خواندن نیست.")
            for index, page in enumerate(doc, start=1):
                text = ""
                try:
                    text = page.get_text("text") or ""
                except Exception as exc:  # pragma: no cover - runtime dependent
                    errors.append(str(exc))
                cleaned = clean_text(text)
                has_images = False
                try:
                    has_images = len(page.get_images(full=True)) > 0
                except Exception:
                    pass
                pages.append(_page_with_quality(index, cleaned, has_images=has_images))
            return pages
        finally:
            doc.close()
    except ExtractionError:
        raise
    except ImportError:
        pass
    except Exception as exc:
        errors.append(str(exc))

    try:
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        pages = []
        for index, page in enumerate(reader.pages, start=1):
            try:
                text = page.extract_text() or ""
            except Exception:
                text = ""
            cleaned = clean_text(text)
            if len(cleaned) >= 15 and assess_text_quality(cleaned)["ok"]:
                pages.append({"page": index, "text": cleaned, "status": "ok"})
            else:
                pages.append({"page": index, "text": cleaned, "status": "needs_ocr"})
        return pages
    except Exception as exc:
        errors.append(str(exc))

    raise ExtractionError("خواندن فایل PDF ناموفق بود: " + "; ".join(errors[-2:]))


def _extract_docx(path: Path) -> list[dict]:
    try:
        from docx import Document
    except ImportError as exc:
        raise ExtractionError("کتابخانه python-docx نصب نیست.") from exc
    try:
        doc = Document(str(path))
    except Exception as exc:
        raise ExtractionError(f"خواندن فایل Word ناموفق بود: {exc}") from exc
    blocks: list[str] = []
    for para in doc.paragraphs:
        t = clean_text(para.text)
        if t:
            style = (para.style.name if para.style is not None else "") or ""
            if style.lower().startswith("heading"):
                blocks.append(f"## {t}")
            else:
                blocks.append(t)
    for table in doc.tables:
        for row in table.rows:
            cells = [clean_text(c.text) for c in row.cells]
            if any(cells):
                blocks.append(" | ".join(cells))
    text = "\n\n".join(blocks)
    pages: list[dict] = []
    # Split long documents into readable pseudo-pages (~3500 chars).
    if len(text) > 4000:
        chunks = re.split(r"\n\n", text)
        buf: list[str] = []
        size = 0
        page_no = 1
        for chunk in chunks:
            buf.append(chunk)
            size += len(chunk)
            if size >= 3500:
                pages.append(_page_entry(page_no, "\n\n".join(buf)))
                page_no += 1
                buf, size = [], 0
        if buf:
            pages.append(_page_entry(page_no, "\n\n".join(buf)))
    else:
        pages.append(_page_entry(1, text))
    return pages


def _extract_pptx(path: Path) -> list[dict]:
    try:
        from pptx import Presentation
    except ImportError as exc:
        raise ExtractionError("کتابخانه python-pptx نصب نیست.") from exc
    try:
        prs = Presentation(str(path))
    except Exception as exc:
        raise ExtractionError(f"خواندن فایل PowerPoint ناموفق بود: {exc}") from exc
    pages: list[dict] = []
    for index, slide in enumerate(prs.slides, start=1):
        parts: list[str] = []
        for shape in slide.shapes:
            try:
                if shape.has_text_frame:
                    t = clean_text(shape.text_frame.text)
                    if t:
                        parts.append(t)
                if getattr(shape, "has_table", False) and shape.has_table:
                    for row in shape.table.rows:
                        cells = [clean_text(c.text) for c in row.cells]
                        if any(cells):
                            parts.append(" | ".join(cells))
            except Exception:
                continue
        text = "\n".join(parts)
        if not text:
            try:
                if slide.has_notes_slide:
                    text = clean_text(slide.notes_slide.notes_text_frame.text)
            except Exception:
                text = ""
        pages.append(_page_entry(index, text, "ok" if len(clean_text(text)) >= 2 else "empty"))
    return pages


def _extract_html(path: Path) -> list[dict]:
    raw = _decode_text(path.read_bytes())
    parser = _TextHTMLParser()
    parser.feed(raw)
    return [_page_entry(1, parser.text())]


def extract_file(path: str | Path) -> dict:
    """Extract a source file into pages with per-page status."""
    path = Path(path)
    if not path.exists():
        raise ExtractionError("فایل پیدا نشد.")
    ext = path.suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise ExtractionError(
            f"فرمت «{ext or 'ناشناس'}» پشتیبانی نمی‌شود. فرمت‌های مجاز: "
            "PDF, DOCX, PPTX, TXT, MD, HTML, CSV, JSON"
        )
    if ext == ".pdf":
        pages = _extract_pdf(path)
        kind = "pdf"
    elif ext == ".docx":
        pages = _extract_docx(path)
        kind = "docx"
    elif ext == ".pptx":
        pages = _extract_pptx(path)
        kind = "pptx"
    elif ext in (".html", ".htm"):
        pages = _extract_html(path)
        kind = "html"
    else:
        text = clean_text(_decode_text(path.read_bytes()))
        pages = [_page_entry(1, text, "ok" if len(text) >= 2 else "empty")]
        kind = "text"

    if not pages:
        pages = [_page_entry(1, "", "empty")]
    for p in pages:
        if p.get("status") == "ok" and len(clean_text(p.get("text") or "")) >= 2:
            if not assess_text_quality(p["text"])["ok"]:
                p["status"] = "unclear"

    ok_pages = sum(1 for p in pages if p["status"] == "ok")
    unreadable = [
        {"page": p["page"], "status": p["status"]}
        for p in pages
        if p["status"] != "ok"
    ]
    chars = sum(len(p["text"]) for p in pages)
    return {
        "kind": kind,
        "pages": pages,
        "pages_count": len(pages),
        "ok_pages": ok_pages,
        "unreadable_pages": unreadable,
        "chars": chars,
    }


def render_pdf_page(path: str | Path, page_number: int, scale: float = 1.7) -> bytes:
    """Render a single PDF page to PNG bytes for OCR/vision models."""
    try:
        import pymupdf as fitz  # PyMuPDF (the legacy "fitz" alias prints a warning that fails in windowed builds)
    except ImportError:
        import fitz  # type: ignore[no-redef]
    doc = None
    try:
        doc = fitz.open(str(path))
        if page_number < 1 or page_number > len(doc):
            raise ExtractionError("شماره صفحه در PDF معتبر نیست.")
        page = doc.load_page(page_number - 1)
        pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
        return pix.tobytes("png")
    except ExtractionError:
        raise
    except Exception as exc:
        raise ExtractionError(f"تصویرسازی صفحه PDF ناموفق بود: {exc}") from exc
    finally:
        if doc is not None:
            doc.close()
