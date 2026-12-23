"""Document extraction for LeCat study sources."""

from __future__ import annotations

import html as html_lib
import re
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


def _extract_pdf(path: Path) -> list[dict]:
    errors: list[str] = []
    try:
        import fitz  # PyMuPDF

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
                if len(cleaned) >= 15:
                    pages.append({"page": index, "text": cleaned, "status": "ok"})
                else:
                    has_images = False
                    try:
                        has_images = len(page.get_images(full=True)) > 0
                    except Exception:
                        pass
                    status = "needs_ocr" if has_images else "empty"
                    pages.append({"page": index, "text": cleaned, "status": status})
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
            if len(cleaned) >= 15:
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
        import fitz  # PyMuPDF
    except ImportError as exc:
        raise ExtractionError("برای تصویرسازی صفحات PDF کتابخانه PyMuPDF لازم است.") from exc
    doc = fitz.open(str(path))
    try:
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
        doc.close()
