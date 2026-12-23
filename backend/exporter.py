"""Export study material (PDF, HTML, Word DOCX, Anki decks) for LeCat."""

from __future__ import annotations

import csv
import html as html_lib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from datetime import datetime
from pathlib import Path


class ExportError(Exception):
    pass


def slugify(title: str, fallback: str = "lecat") -> str:
    text = (title or "").strip().lower()
    text = re.sub(r"\s+", "-", text)
    text = re.sub(r"[^\w\u0600-\u06FF\-]+", "", text, flags=re.UNICODE)
    text = re.sub(r"-{2,}", "-", text).strip("-")
    return (text or fallback)[:60]


def unique_path(out_dir: Path, stem: str, suffix: str) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    path = out_dir / f"{stem}-{stamp}{suffix}"
    counter = 2
    while path.exists():
        path = out_dir / f"{stem}-{stamp}-{counter}{suffix}"
        counter += 1
    return path


# --------------------------- Markdown -> HTML ---------------------------

def _inline_md(text: str) -> str:
    tokens: list[str] = []

    def stash(match: re.Match) -> str:
        tokens.append(match.group(1))
        return f"\x00CODE{len(tokens) - 1}\x00"

    text = re.sub(r"`([^`]+)`", stash, text)
    escaped = html_lib.escape(text)
    escaped = re.sub(
        r"\[([^\]]+)\]\((https?://[^)\s]+)\)",
        lambda m: f'<a href="{html_lib.escape(m.group(2), quote=True)}" target="_blank" rel="noopener">{m.group(1)}</a>',
        escaped,
    )
    escaped = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", escaped)
    escaped = re.sub(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*", r"<em>\1</em>", escaped)
    for idx, code in enumerate(tokens):
        escaped = escaped.replace(f"\x00CODE{idx}\x00", f"<code>{html_lib.escape(code)}</code>")
    return escaped


def _is_table_sep(line: str) -> bool:
    return bool(re.match(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$", line))


def _split_table_row(line: str) -> list[str]:
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|"):
        line = line[:-1]
    return [c.strip() for c in line.split("|")]


def md_to_html_body(md: str) -> str:
    lines = (md or "").replace("\r\n", "\n").split("\n")
    out: list[str] = []
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        stripped = line.strip()
        if not stripped:
            i += 1
            continue
        if stripped.startswith("```"):
            lang = stripped[3:].strip()
            code_lines = []
            i += 1
            while i < n and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            i += 1
            cls = f' class="lang-{html_lib.escape(lang)}"' if lang else ""
            out.append(f"<pre><code{cls}>{html_lib.escape(chr(10).join(code_lines))}</code></pre>")
            continue
        m = re.match(r"^(#{1,4})\s+(.*)$", stripped)
        if m:
            level = len(m.group(1))
            out.append(f"<h{level}>{_inline_md(m.group(2).strip())}</h{level}>")
            i += 1
            continue
        if re.match(r"^([-*_])\s*\1\s*\1[\s\-*_]*$", stripped):
            out.append("<hr>")
            i += 1
            continue
        if stripped.startswith(">"):
            quote_lines = []
            while i < n and lines[i].strip().startswith(">"):
                quote_lines.append(re.sub(r"^\s*>\s?", "", lines[i]))
                i += 1
            out.append(f"<blockquote><p>{'<br>'.join(_inline_md(l) for l in quote_lines)}</p></blockquote>")
            continue
        if "|" in stripped and i + 1 < n and _is_table_sep(lines[i + 1]):
            headers = _split_table_row(line)
            i += 2
            rows = []
            while i < n and "|" in lines[i] and lines[i].strip():
                rows.append(_split_table_row(lines[i]))
                i += 1
            thead = "".join(f"<th>{_inline_md(h)}</th>" for h in headers)
            tbody = "".join(
                "<tr>" + "".join(f"<td>{_inline_md(c)}</td>" for c in row) + "</tr>"
                for row in rows
            )
            out.append(f"<table><thead><tr>{thead}</tr></thead><tbody>{tbody}</tbody></table>")
            continue
        if re.match(r"^\s*[-*+]\s+", line):
            items = []
            while i < n and re.match(r"^\s*[-*+]\s+", lines[i]):
                items.append(re.sub(r"^\s*[-*+]\s+", "", lines[i]))
                i += 1
            out.append("<ul>" + "".join(f"<li>{_inline_md(it)}</li>" for it in items) + "</ul>")
            continue
        if re.match(r"^\s*\d+[.)]\s+", line):
            items = []
            while i < n and re.match(r"^\s*\d+[.)]\s+", lines[i]):
                items.append(re.sub(r"^\s*\d+[.)]\s+", "", lines[i]))
                i += 1
            out.append("<ol>" + "".join(f"<li>{_inline_md(it)}</li>" for it in items) + "</ol>")
            continue
        para = [stripped]
        i += 1
        while i < n:
            nxt = lines[i].strip()
            if not nxt or nxt.startswith(("#", ">", "```")) or re.match(r"^[-*+]\s+", lines[i]):
                break
            if re.match(r"^\s*\d+[.)]\s+", lines[i]) or ("|" in nxt and i + 1 < n and _is_table_sep(lines[i + 1])):
                break
            para.append(nxt)
            i += 1
        out.append("<p>" + "<br>".join(_inline_md(p) for p in para) + "</p>")
    return "\n".join(out)


HTML_TEMPLATE = """<!doctype html>
<html lang="fa" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
  :root {{ color-scheme: light; }}
  body {{ margin: 0; padding: 48px 20px; background: #f6f1e7; color: #222;
          font-family: Tahoma, "Segoe UI", "Vazirmatn", sans-serif; line-height: 1.95; }}
  main {{ max-width: 860px; margin: 0 auto; background: #fffdf8; border: 1px solid #eadfcd;
          border-radius: 22px; padding: 38px 42px; box-shadow: 0 18px 45px rgba(60,45,25,.08); }}
  h1 {{ color: #1d1d1f; border-bottom: 4px solid #f5b82e; padding-bottom: 12px; }}
  h2 {{ margin-top: 1.8em; color: #1d1d1f; border-right: 5px solid #ff7a98; padding-right: 10px; }}
  h3 {{ color: #3a3a3f; }}
  a {{ color: #1264a3; }}
  code {{ background: #f1ebe0; padding: 2px 6px; border-radius: 6px; font-family: Consolas, monospace;
          direction: ltr; display: inline-block; }}
  pre {{ background: #1e1e22; color: #f4f1ea; padding: 16px 18px; border-radius: 14px; overflow-x: auto;
         direction: ltr; text-align: left; }}
  pre code {{ background: transparent; padding: 0; color: inherit; }}
  blockquote {{ margin: 1em 0; padding: 10px 18px; border-right: 4px solid #f5b82e;
                background: #fff6dd; border-radius: 10px; }}
  table {{ width: 100%; border-collapse: collapse; margin: 1em 0; }}
  th, td {{ border: 1px solid #e5d8c4; padding: 8px 12px; text-align: right; }}
  th {{ background: #fbf1dc; }}
  ul, ol {{ padding-right: 24px; }}
  footer {{ text-align: center; color: #8c8275; font-size: 12px; margin-top: 26px; }}
  @media print {{ body {{ background: #fff; padding: 0; }} main {{ border: 0; box-shadow: none; }} }}
</style>
</head>
<body>
<main>
{body}
</main>
<footer>ساخته‌شده با LeCat</footer>
</body>
</html>
"""


def export_markdown(markdown: str, title: str, fmt: str = "html", out_dir: Path | None = None) -> Path:
    from .config import output_dir as get_output_dir

    out_dir = Path(out_dir) if out_dir else get_output_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    fmt = (fmt or "html").lower().lstrip(".")
    stem = slugify(title, "study")
    body_title = html_lib.escape(title or "جزوه LeCat")
    if fmt == "html":
        path = unique_path(out_dir, stem, ".html")
        body = md_to_html_body(markdown or "")
        path.write_text(HTML_TEMPLATE.format(title=body_title, body=body), encoding="utf-8")
        return path
    if fmt == "pdf":
        path = unique_path(out_dir, stem, ".pdf")
        _write_pdf(markdown or "", title or "LeCat", path)
        return path
    if fmt in ("docx", "word"):
        path = unique_path(out_dir, stem, ".docx")
        _write_docx(markdown or "", title or "جزوه LeCat", path)
        return path
    if fmt in ("pptx", "powerpoint", "power-point"):
        from .presentation import export_presentation
        deck = markdown_to_deck(markdown or "", title or "پاورپوینت LeCat")
        return export_presentation(deck, title or deck["title"], out_dir=out_dir)
    raise ExportError("من نمی‌توانم این نوع فایل را بسازم. خروجی‌های پشتیبانی‌شده: PDF، Word، HTML و PowerPoint هستند.")


def _clean_md_inline(text: str) -> str:
    s = str(text or "").strip()
    s = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", s)
    s = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", s)
    s = re.sub(r"[*_`~]+", "", s)
    return re.sub(r"\s+", " ", s).strip()


def markdown_to_deck(markdown: str, title: str = "") -> dict:
    """Build a simple slide deck from Markdown headings, bullets and paragraphs."""
    deck_title = (title or "پاورپوینت LeCat").strip()
    lines = (markdown or "").replace("\r\n", "\n").split("\n")
    slides: list[dict] = []
    current: dict | None = None
    seen_heading = False

    def push_current():
        nonlocal current
        if current and (current.get("title") or current.get("bullets")):
            bullets = [b for b in current.get("bullets") or [] if b]
            if current.get("title") == deck_title and not bullets and not slides:
                return
            slides.append({"title": current.get("title") or deck_title, "bullets": bullets[:10]})
        current = None

    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        m = re.match(r"^(#{1,4})\s+(.*)$", line)
        if m:
            heading = _clean_md_inline(m.group(2))
            seen_heading = True
            if len(m.group(1)) == 1 and not slides and current is None and heading and heading in (deck_title, ""):
                continue
            push_current()
            current = {"title": heading or deck_title, "bullets": []}
            continue
        if re.match(r"^([-*_])\s*\1\s*\1[\s\-*_]*$", line):
            continue
        if re.match(r"^\s*[-*+]\s+", raw):
            item = _clean_md_inline(re.sub(r"^\s*[-*+]\s+", "", raw))
            if item:
                if current is None:
                    current = {"title": deck_title, "bullets": []}
                current["bullets"].append(item)
            continue
        if re.match(r"^\s*\d+[.)]\s+", raw):
            item = _clean_md_inline(re.sub(r"^\s*\d+[.)]\s+", "", raw))
            if item:
                if current is None:
                    current = {"title": deck_title, "bullets": []}
                current["bullets"].append(item)
            continue
        if line.startswith(">"):
            line = line.lstrip(">").strip()
        if line.startswith("|") and re.match(r"^\s*\|?[\s:|-]+\|?\s*$", line):
            continue
        item = _clean_md_inline(line)
        if item:
            if current is None:
                current = {"title": deck_title, "bullets": []}
            current["bullets"].append(item)
    push_current()
    if not slides:
        slides = [{"title": deck_title, "bullets": [deck_title]}]
    # Keep slides readable: cap each slide's bullets and total slides.
    cleaned = []
    for slide in slides[:40]:
        bullets = [b for b in slide.get("bullets") or [] if b][:10]
        cleaned.append({"title": slide.get("title") or deck_title, "bullets": bullets})
    return {"title": deck_title, "slides": cleaned}


# --------------------------- Markdown -> DOCX ---------------------------

_PERSIAN_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]")


def _has_persian(text: str) -> bool:
    return bool(_PERSIAN_RE.search(str(text or "")))


def _fa_digits(text: str) -> str:
    return str(text).translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))


class _DocxBuilder:
    """Build a clean, RTL-aware Word document from Markdown."""

    def __init__(self, title: str):
        try:
            from docx import Document
            from docx.shared import Pt, Cm, RGBColor
            from docx.enum.text import WD_ALIGN_PARAGRAPH
            from docx.enum.table import WD_TABLE_ALIGNMENT
            from docx.oxml.ns import qn
            from docx.oxml import OxmlElement
        except ImportError as exc:
            raise ExportError("کتابخانه python-docx نصب نیست؛ خروجی Word در دسترس نیست.") from exc
        self.Document = Document
        self.Pt = Pt
        self.Cm = Cm
        self.RGBColor = RGBColor
        self.WD_ALIGN_PARAGRAPH = WD_ALIGN_PARAGRAPH
        self.WD_TABLE_ALIGNMENT = WD_TABLE_ALIGNMENT
        self.qn = qn
        self.OxmlElement = OxmlElement
        self.title = title or "جزوه LeCat"
        self.doc = Document()
        self._setup_page_and_styles()

    def _setup_page_and_styles(self) -> None:
        qn = self.qn
        Pt, Cm = self.Pt, self.Cm
        sec = self.doc.sections[0]
        sec.page_width = Cm(21.0)
        sec.page_height = Cm(29.7)
        sec.top_margin = Cm(2.0)
        sec.bottom_margin = Cm(2.0)
        sec.left_margin = Cm(2.0)
        sec.right_margin = Cm(2.0)
        try:
            sectPr = sec._sectPr
            if sectPr.find(qn("w:bidi")) is None:
                bidi = self.OxmlElement("w:bidi")
                # Place near the end of sectPr (schema order tolerant in Word).
                sectPr.append(bidi)
        except Exception:
            pass
        normal = self.doc.styles["Normal"]
        normal.font.name = "Calibri"
        normal.font.size = Pt(11)
        rpr = normal.element.find(qn("w:rPr"))
        if rpr is None:
            rpr = self.OxmlElement("w:rPr")
            normal.element.append(rpr)
        rfonts = rpr.find(qn("w:rFonts"))
        if rfonts is None:
            rfonts = self.OxmlElement("w:rFonts")
            rpr.insert(0, rfonts)
        rfonts.set(qn("w:ascii"), "Calibri")
        rfonts.set(qn("w:hAnsi"), "Calibri")
        rfonts.set(qn("w:cs"), "Tahoma")
        pf = normal.paragraph_format
        pf.space_after = Pt(6)
        pf.line_spacing = 1.5

    # ---------- low-level helpers ----------
    def _apply_run_style(self, run, *, bold=False, italic=False, code=False, size=11, color=None,
                         rtl=False) -> None:
        qn = self.qn
        Pt, RGBColor = self.Pt, self.RGBColor
        rPr = run._element.get_or_add_rPr()
        rFonts = rPr.get_or_add_rFonts()
        if code:
            ascii_font = cs_font = "Consolas"
        else:
            ascii_font, cs_font = "Calibri", "Tahoma"
        rFonts.set(qn("w:ascii"), ascii_font)
        rFonts.set(qn("w:hAnsi"), ascii_font)
        rFonts.set(qn("w:cs"), cs_font)
        run.font.size = Pt(size)
        run.bold = bool(bold)
        run.italic = bool(italic)
        if color is not None:
            run.font.color.rgb = RGBColor(*color)
        szcs = self.OxmlElement("w:szCs")
        szcs.set(qn("w:val"), str(int(round(size * 2))))
        rPr.append(szcs)
        if bold:
            bcs = self.OxmlElement("w:bCs")
            bcs.set(qn("w:val"), "1")
            rPr.append(bcs)
        if code:
            shd = self.OxmlElement("w:shd")
            shd.set(qn("w:val"), "clear")
            shd.set(qn("w:color"), "auto")
            shd.set(qn("w:fill"), "F1F1EE")
            rPr.append(shd)
        if rtl and rPr.find(qn("w:rtl")) is None:
            rtl_el = self.OxmlElement("w:rtl")
            rPr.append(rtl_el)

    def _set_rtl_paragraph(self, paragraph, rtl: bool, align_override=None) -> None:
        qn = self.qn
        pPr = paragraph._p.get_or_add_pPr()
        if rtl and align_override is None:
            # In Word, a bidi paragraph with <w:jc w:val="right"/> becomes
            # left-aligned; omitting w:jc makes the paragraph flow from the
            # right (the correct RTL start) automatically.
            jc = pPr.find(qn("w:jc"))
            if jc is not None:
                pPr.remove(jc)
            if pPr.find(qn("w:bidi")) is None:
                bidi = self.OxmlElement("w:bidi")
                try:
                    pPr.insert_element_before(
                        bidi,
                        "w:adjustRightInd", "w:snapToGrid", "w:spacing", "w:ind",
                        "w:contextualSpacing", "w:mirrorIndents", "w:suppressOverlap",
                        "w:jc", "w:textDirection", "w:textAlignment", "w:textboxTightWrap",
                        "w:outlineLvl", "w:divId", "w:cnfStyle", "w:rPr", "w:sectPr", "w:pPrChange",
                    )
                except Exception:
                    pPr.append(bidi)
            return
        if align_override is not None:
            paragraph.alignment = align_override
            return
        paragraph.alignment = self.WD_ALIGN_PARAGRAPH.RIGHT if rtl else self.WD_ALIGN_PARAGRAPH.LEFT

    def _shade_paragraph(self, paragraph, fill: str) -> None:
        qn = self.qn
        pPr = paragraph._p.get_or_add_pPr()
        shd = self.OxmlElement("w:shd")
        shd.set(qn("w:val"), "clear")
        shd.set(qn("w:color"), "auto")
        shd.set(qn("w:fill"), fill)
        bidi = pPr.find(qn("w:bidi"))
        jc = pPr.find(qn("w:jc"))
        if bidi is not None:
            bidi.addprevious(shd)
        elif jc is not None:
            jc.addprevious(shd)
        else:
            pPr.append(shd)

    def _add_paragraph_border(self, paragraph, side: str = "bottom", color: str = "C9A227", size: int = 8) -> None:
        qn = self.qn
        pPr = paragraph._p.get_or_add_pPr()
        pBdr = pPr.find(qn("w:pBdr"))
        if pBdr is None:
            pBdr = self.OxmlElement("w:pBdr")
            pPr.insert(0, pBdr)
        edge = self.OxmlElement(f"w:{side}")
        edge.set(qn("w:val"), "single")
        edge.set(qn("w:sz"), str(size))
        edge.set(qn("w:space"), "4")
        edge.set(qn("w:color"), color)
        pBdr.append(edge)

    @staticmethod
    def _parse_inline(text: str) -> list[tuple[str, bool, bool, bool, str | None]]:
        source = str(text or "")
        token_re = re.compile(r"(`[^`]+`|\*\*[^*]+\*\*|\*[^*]+\*|\[[^\]]+\]\(https?://[^)\s]+\))")
        parts: list[tuple[str, bool, bool, bool, str | None]] = []
        pos = 0
        for match in token_re.finditer(source):
            if match.start() > pos:
                parts.append((source[pos:match.start()], False, False, False, None))
            token = match.group(0)
            if token.startswith("`"):
                parts.append((token[1:-1], False, False, True, None))
            elif token.startswith("**") and token.endswith("**"):
                parts.append((token[2:-2], True, False, False, None))
            elif token.startswith("*") and token.endswith("*"):
                parts.append((token[1:-1], False, True, False, None))
            else:
                link = re.match(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", token)
                if link:
                    parts.append((link.group(1), False, False, False, link.group(2)))
            pos = match.end()
        if pos < len(source):
            parts.append((source[pos:], False, False, False, None))
        return parts or [(source, False, False, False, None)]

    def _add_inline_runs(self, paragraph, text: str, *, rtl: bool, bold=False, italic=False,
                         size=11, color=None) -> None:
        for chunk, is_bold, is_italic, is_code, url in self._parse_inline(text):
            if not chunk and not url:
                continue
            run = paragraph.add_run(chunk)
            self._apply_run_style(
                run,
                bold=bold or is_bold,
                italic=italic or is_italic,
                code=is_code,
                size=size,
                color=color,
                rtl=rtl,
            )
            if url:
                tail = paragraph.add_run(f" ({url})")
                self._apply_run_style(tail, bold=bold, italic=False, code=False, size=max(8, size - 1),
                                      color=(0x3B, 0x63, 0xA8), rtl=rtl)

    # ---------- block writers ----------
    def _add_heading(self, marks: str, text: str) -> None:
        Pt = self.Pt
        level = max(1, min(4, len(marks)))
        size = {1: 18, 2: 15, 3: 13, 4: 12}.get(level, 12)
        rtl = _has_persian(text)
        p = self.doc.add_paragraph()
        pf = p.paragraph_format
        pf.space_before = Pt(14 if level <= 2 else 10)
        pf.space_after = Pt(6)
        pf.keep_with_next = True
        pf.line_spacing = 1.3
        self._set_rtl_paragraph(p, rtl)
        self._add_inline_runs(p, text, rtl=rtl, bold=True, size=size, color=(0x1F, 0x2A, 0x44))
        if level == 1:
            self._add_paragraph_border(p, "bottom", "C9A227", 8)
        pPr = p._p.get_or_add_pPr()
        outline = self.OxmlElement("w:outlineLvl")
        outline.set(self.qn("w:val"), str(level - 1))
        pPr.append(outline)

    def _add_paragraph(self, text: str) -> None:
        rtl = _has_persian(text)
        p = self.doc.add_paragraph()
        self._set_rtl_paragraph(p, rtl)
        self._add_inline_runs(p, text, rtl=rtl)

    def _add_list_item(self, indent: str, marker: str, text: str) -> None:
        Cm = self.Cm
        level = min(4, len(indent.expandtabs(2)) // 2)
        rtl = _has_persian(text)
        p = self.doc.add_paragraph()
        self._set_rtl_paragraph(p, rtl)
        pf = p.paragraph_format
        pf.space_after = self.Pt(3)
        if rtl:
            pf.right_indent = Cm(0.55 * level)
        else:
            pf.left_indent = Cm(0.55 * level)
        if marker in ("-", "*", "+"):
            prefix = "• "
        else:
            prefix = (_fa_digits(marker) if rtl else marker) + " "
        run = p.add_run(prefix)
        self._apply_run_style(run, bold=False, size=11, color=(0x8A, 0x6A, 0x0A), rtl=rtl)
        self._add_inline_runs(p, text, rtl=rtl)

    def _add_blockquote(self, text: str) -> None:
        Cm = self.Cm
        rtl = _has_persian(text)
        p = self.doc.add_paragraph()
        self._set_rtl_paragraph(p, rtl)
        pf = p.paragraph_format
        pf.left_indent = Cm(0.6)
        pf.right_indent = Cm(0.6)
        pf.space_before = self.Pt(4)
        pf.space_after = self.Pt(6)
        self._shade_paragraph(p, "F8F6F0")
        self._add_paragraph_border(p, "right" if rtl else "left", "C9A227", 18)
        self._add_inline_runs(p, text, rtl=rtl, size=10.5, color=(0x4A, 0x44, 0x3A))

    def _add_code_block(self, code: str) -> None:
        Cm = self.Cm
        p = self.doc.add_paragraph()
        self._set_rtl_paragraph(p, False)
        pf = p.paragraph_format
        pf.left_indent = Cm(0.25)
        pf.right_indent = Cm(0.25)
        pf.space_before = self.Pt(4)
        pf.space_after = self.Pt(8)
        pf.line_spacing = 1.15
        self._shade_paragraph(p, "F4F4F1")
        run = p.add_run(code or " ")
        self._apply_run_style(run, code=True, size=9, color=(0x33, 0x33, 0x33))

    def _add_hr(self) -> None:
        p = self.doc.add_paragraph()
        p.paragraph_format.space_before = self.Pt(4)
        p.paragraph_format.space_after = self.Pt(6)
        self._add_paragraph_border(p, "bottom", "D8CCAE", 6)

    @staticmethod
    def _is_table_sep(line: str) -> bool:
        return bool(re.match(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$", line or ""))

    @staticmethod
    def _split_table_row(line: str) -> list[str]:
        row = line.strip()
        if row.startswith("|"):
            row = row[1:]
        if row.endswith("|") and not row.endswith("\\|"):
            row = row[:-1]
        cells = re.split(r"(?<!\\)\|", row)
        return [cell.replace("\\|", "|").strip() for cell in cells]

    def _shade_cell(self, cell, fill: str) -> None:
        qn = self.qn
        tcPr = cell._tc.get_or_add_tcPr()
        shd = self.OxmlElement("w:shd")
        shd.set(qn("w:val"), "clear")
        shd.set(qn("w:color"), "auto")
        shd.set(qn("w:fill"), fill)
        tcPr.append(shd)

    def _add_table(self, table_lines: list[str]) -> None:
        qn = self.qn
        rows = [self._split_table_row(line) for line in table_lines]
        cols = max((len(r) for r in rows), default=1) or 1
        table = self.doc.add_table(rows=len(rows), cols=cols)
        try:
            table.style = "Table Grid"
        except Exception:
            pass
        table.alignment = self.WD_TABLE_ALIGNMENT.CENTER
        table.autofit = True
        try:
            tblPr = table._tbl.tblPr
            bidi = self.OxmlElement("w:bidiVisual")
            tblPr.append(bidi)
        except Exception:
            pass
        for r_idx, row in enumerate(rows):
            tr = table.rows[r_idx]
            if r_idx == 0:
                try:
                    trPr = tr._tr.get_or_add_trPr()
                    header = self.OxmlElement("w:tblHeader")
                    trPr.append(header)
                except Exception:
                    pass
            for c_idx in range(cols):
                cell = table.cell(r_idx, c_idx)
                text = row[c_idx] if c_idx < len(row) else ""
                if r_idx == 0:
                    self._shade_cell(cell, "F3E7C9")
                p = cell.paragraphs[0]
                pf = p.paragraph_format
                pf.space_after = self.Pt(2)
                pf.space_before = self.Pt(1)
                pf.line_spacing = 1.3
                rtl = _has_persian(text)
                self._set_rtl_paragraph(p, rtl)
                self._add_inline_runs(p, text, rtl=rtl, bold=(r_idx == 0), size=10)
        spacer = self.doc.add_paragraph()
        spacer.paragraph_format.space_after = self.Pt(2)
        spacer.paragraph_format.line_spacing = 1.0

    # ---------- markdown parser ----------
    def build(self, markdown: str) -> None:
        lines = str(markdown or "").replace("\r\n", "\n").split("\n")
        i = 0
        while i < len(lines):
            line = lines[i]
            stripped = line.strip()
            if not stripped:
                i += 1
                continue
            if stripped.startswith("```"):
                code_lines: list[str] = []
                i += 1
                while i < len(lines) and not lines[i].strip().startswith("```"):
                    code_lines.append(lines[i])
                    i += 1
                if i < len(lines):
                    i += 1
                self._add_code_block("\n".join(code_lines))
                continue
            heading = re.match(r"^(#{1,4})\s+(.*)$", stripped)
            if heading:
                self._add_heading(heading.group(1), heading.group(2).strip())
                i += 1
                continue
            if re.match(r"^([-*_])(\s*\1){2,}\s*$", stripped):
                self._add_hr()
                i += 1
                continue
            if stripped.startswith("|") and i + 1 < len(lines) and self._is_table_sep(lines[i + 1]):
                table_lines = [stripped]
                i += 2
                while i < len(lines) and lines[i].strip().startswith("|"):
                    table_lines.append(lines[i].strip())
                    i += 1
                self._add_table(table_lines)
                continue
            if stripped.startswith(">"):
                quote_lines: list[str] = []
                while i < len(lines) and lines[i].strip().startswith(">"):
                    quote_lines.append(re.sub(r"^\s*>\s?", "", lines[i].strip()))
                    i += 1
                self._add_blockquote(" ".join(quote_lines))
                continue
            list_item = re.match(r"^(\s*)([-*+]|\d+[.)])\s+(.*)$", line)
            if list_item:
                self._add_list_item(list_item.group(1), list_item.group(2), list_item.group(3))
                i += 1
                continue
            para = [stripped]
            i += 1
            while i < len(lines):
                nxt = lines[i]
                ns = nxt.strip()
                if not ns:
                    break
                if (ns.startswith(("```", ">", "|")) or re.match(r"^(#{1,4})\s+", ns)
                        or re.match(r"^([-*_])(\s*\1){2,}\s*$", ns)
                        or re.match(r"^\s*([-*+]|\d+[.)])\s+", nxt)):
                    break
                para.append(ns)
                i += 1
            self._add_paragraph(" ".join(para))

    def save(self, path: Path) -> None:
        try:
            self.doc.core_properties.title = self.title
            self.doc.core_properties.author = "LeCat"
        except Exception:
            pass
        self.doc.save(str(path))


def _write_docx(markdown: str, title: str, path: Path) -> None:
    builder = _DocxBuilder(title)
    builder.build(markdown)
    builder.save(path)


def _find_pdf_browser() -> str | None:
    candidates = []
    env_x86 = os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")
    env_pf = os.environ.get("PROGRAMFILES", r"C:\Program Files")
    local = os.environ.get("LOCALAPPDATA", "")
    for base in (env_x86, env_pf):
        candidates.append(str(Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe"))
        candidates.append(str(Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe"))
    if local:
        candidates.append(str(Path(local) / "Microsoft" / "Edge" / "Application" / "msedge.exe"))
        candidates.append(str(Path(local) / "Google" / "Chrome" / "Application" / "chrome.exe"))
    for name in ("msedge", "msedge.exe", "chrome", "chrome.exe"):
        found = shutil.which(name)
        if found:
            candidates.append(found)
    for candidate in candidates:
        if candidate and Path(candidate).exists():
            return candidate
    return None


def _write_pdf(markdown: str, title: str, path: Path) -> None:
    """Render Markdown to a Persian-friendly PDF using headless Edge/Chrome (offline)."""
    browser = _find_pdf_browser()
    if not browser:
        raise ExportError("مرورگر Edge یا Chrome برای ساخت PDF پیدا نشد.")
    from .config import app_root

    font_path = app_root() / "web" / "assets" / "fonts" / "Vazirmatn-Regular.woff2"
    font_css = ""
    if font_path.exists():
        font_url = font_path.resolve().as_uri()
        font_css = (
            '@font-face { font-family: "Vazirmatn"; '
            f'src: url("{font_url}") format("woff2"); font-weight: 400; font-style: normal; }}'
        )
    body = md_to_html_body(markdown or "")
    html_doc = HTML_TEMPLATE.format(title=html_lib.escape(title or "LeCat"), body=body)
    print_css = (
        font_css
        + " @page { size: A4; margin: 16mm 14mm; }"
        + " html, body { background: #fff !important; }"
        + " body { padding: 0 !important; font-family: 'Vazirmatn', Tahoma, sans-serif !important;"
        + "   direction: rtl; text-align: right; line-height: 1.95; font-size: 11pt; }"
        + " main { max-width: none !important; margin: 0 !important; padding: 0 !important;"
        + "   border: 0 !important; border-radius: 0 !important; box-shadow: none !important; background: #fff !important; }"
        + " footer { display: none !important; }"
        + " pre { white-space: pre-wrap; word-break: break-word; }"
        + " tr, li, blockquote { break-inside: avoid; }"
    )
    html_doc = html_doc.replace("<style>", "<style>" + print_css, 1)
    with tempfile.TemporaryDirectory(prefix="lecat-pdf-", ignore_cleanup_errors=True) as tmp:
        tmp_dir = Path(tmp)
        html_path = tmp_dir / "doc.html"
        html_path.write_text(html_doc, encoding="utf-8")
        profile_dir = tmp_dir / "profile"
        args = [
            browser,
            "--headless=new",
            "--disable-gpu",
            "--no-first-run",
            "--disable-extensions",
            f"--user-data-dir={profile_dir}",
            "--no-pdf-header-footer",
            f"--print-to-pdf={path}",
            html_path.resolve().as_uri(),
        ]

        def _pdf_ready(p: Path) -> bool:
            try:
                if not p.exists() or p.stat().st_size <= 800:
                    return False
                with p.open("rb") as fh:
                    return fh.read(5).startswith(b"%PDF")
            except OSError:
                return False

        proc = None
        try:
            # Do not wait for the browser process to exit: Edge/Chrome helper
            # processes can keep running after writing the PDF and hold pipes
            # open, which previously caused a false "PDF failed" error even
            # when the output file was already complete.
            proc = subprocess.Popen(
                args,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            deadline = time.time() + 60.0
            last_size = -1
            stable_since = None
            while time.time() < deadline:
                if _pdf_ready(path):
                    size = path.stat().st_size
                    if size == last_size:
                        stable_since = stable_since or time.time()
                        if time.time() - stable_since >= 0.35:
                            break
                    else:
                        last_size = size
                        stable_since = None
                if proc.poll() is not None:
                    # The browser exited; give the file a brief moment to settle.
                    settle = time.time() + 1.5
                    while time.time() < settle and not _pdf_ready(path):
                        time.sleep(0.1)
                    break
                time.sleep(0.12)
        except Exception as exc:
            raise ExportError(f"ساخت PDF ناموفق بود: {exc}") from exc
        finally:
            if proc is not None and proc.poll() is None:
                try:
                    proc.terminate()
                    proc.wait(timeout=4)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
        if not _pdf_ready(path):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
            raise ExportError("ساخت PDF ناموفق بود. مطمئن شو Edge یا Chrome روی سیستم نصب است و دوباره تلاش کن.")


# --------------------------- Flashcards export ---------------------------

FLASHCARDS_HTML = """<!doctype html>
<html lang="fa" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
  body {{ margin: 0; min-height: 100vh; background: #1e1e22; color: #f5f1e8;
          font-family: Tahoma, "Segoe UI", "Vazirmatn", sans-serif;
          display: flex; flex-direction: column; align-items: center; justify-content: center; padding: 24px; box-sizing: border-box; }}
  h1 {{ font-size: 18px; color: #f5b82e; margin: 0 0 18px; }}
  .card {{ width: min(680px, 100%); min-height: 300px; background: #fffdf8; color: #222;
           border-radius: 24px; padding: 36px; box-sizing: border-box; cursor: pointer;
           display: flex; flex-direction: column; align-items: center; justify-content: center; text-align: center;
           box-shadow: 0 22px 60px rgba(0,0,0,.35); transition: transform .2s; }}
  .card:hover {{ transform: translateY(-3px); }}
  .label {{ font-size: 12px; color: #8b8173; margin-bottom: 12px; }}
  .content {{ font-size: 22px; line-height: 1.9; white-space: pre-wrap; }}
  .content.back {{ color: #161616; }}
  .hint {{ margin-top: 16px; color: #8b8173; font-size: 12px; }}
  .bar {{ margin-top: 18px; display: flex; gap: 10px; align-items: center; }}
  button {{ font-family: inherit; font-size: 14px; padding: 10px 18px; border-radius: 12px; border: 0;
            cursor: pointer; background: #f5b82e; color: #1d1d1f; font-weight: 700; }}
  button.ghost {{ background: #35353c; color: #eee; }}
  .counter {{ color: #b8b0a4; font-size: 13px; margin-top: 12px; }}
</style>
</head>
<body>
<h1>{title}</h1>
<div class="card" id="card" onclick="flip()">
  <div class="label" id="label">روی کارت بزن تا جواب را ببینی</div>
  <div class="content" id="content"></div>
  <div class="hint" id="hint"></div>
</div>
<div class="bar">
  <button class="ghost" onclick="go(-1)">قبلی</button>
  <button onclick="go(1)">بعدی</button>
</div>
<div class="counter" id="counter"></div>
<script>
const cards = {cards_json};
let index = 0, flipped = false;
function render() {{
  const c = cards[index];
  document.getElementById('content').textContent = flipped ? c.back : c.front;
  document.getElementById('content').className = 'content' + (flipped ? ' back' : '');
  document.getElementById('label').textContent = flipped ? 'پاسخ' : 'پرسش';
  document.getElementById('hint').textContent = flipped ? '' : 'برای دیدن پاسخ کلیک کن';
  document.getElementById('counter').textContent = (index + 1) + ' از ' + cards.length;
}}
function flip() {{ flipped = !flipped; render(); }}
function go(step) {{
  index = (index + step + cards.length) % cards.length;
  flipped = false; render();
}}
render();
</script>
</body>
</html>
"""


def cards_to_markdown(cards: list[dict], title: str) -> str:
    lines = [f"# {title}", ""]
    for idx, card in enumerate(cards, 1):
        lines.append(f"## کارت {idx}")
        lines.append("")
        lines.append(f"**پرسش:** {card.get('front', '')}")
        lines.append("")
        lines.append(f"**پاسخ:** {card.get('back', '')}")
        tags = str(card.get("tags") or "").strip()
        if tags:
            lines.append("")
            lines.append(f"**برچسب‌ها:** {tags}")
        lines.append("")
    return "\n".join(lines)


def export_cards(cards: list[dict], fmt: str = "apkg", out_dir: Path | None = None,
                 deck_name: str = "LeCat") -> Path:
    from .config import output_dir as get_output_dir

    out_dir = Path(out_dir) if out_dir else get_output_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    fmt = (fmt or "apkg").lower().lstrip(".")
    stem = slugify(deck_name, "lecat-deck")
    if not cards:
        raise ExportError("هیچ کارتی برای خروجی وجود ندارد.")

    if fmt in ("json",):
        path = unique_path(out_dir, stem, ".json")
        path.write_text(json.dumps(cards, ensure_ascii=False, indent=2), encoding="utf-8")
        return path
    if fmt == "pdf":
        path = unique_path(out_dir, stem, ".pdf")
        _write_pdf(cards_to_markdown(cards, deck_name), deck_name, path)
        return path
    if fmt in ("docx", "word"):
        path = unique_path(out_dir, stem, ".docx")
        _write_docx(cards_to_markdown(cards, deck_name), deck_name, path)
        return path
    if fmt in ("pptx", "powerpoint", "power-point"):
        from .presentation import export_presentation
        slides = [
            {"title": str(c.get("front", "")).strip() or "کارت", "bullets": [str(c.get("back", "")).strip()]}
            for c in cards[:80]
        ]
        return export_presentation({"title": deck_name, "slides": slides}, deck_name, out_dir=out_dir)
    if fmt in ("tsv", "csv"):
        delim = "\t" if fmt == "tsv" else ","
        path = unique_path(out_dir, stem, f".{fmt}")
        with path.open("w", encoding="utf-8-sig", newline="") as fh:
            writer = csv.writer(fh, delimiter=delim)
            if fmt == "csv":
                writer.writerow(["front", "back", "tags"])
            for c in cards:
                writer.writerow([c.get("front", ""), c.get("back", ""), c.get("tags", "")])
        return path
    if fmt == "html":
        path = unique_path(out_dir, stem, ".html")
        safe_cards = [{"front": c.get("front", ""), "back": c.get("back", "")} for c in cards]
        cards_json = json.dumps(safe_cards, ensure_ascii=False).replace("</", "<\\/")
        title = html_lib.escape(deck_name + f" ({len(cards)} کارت)")
        path.write_text(FLASHCARDS_HTML.format(title=title, cards_json=cards_json), encoding="utf-8")
        return path
    if fmt == "apkg":
        try:
            import genanki
        except ImportError as exc:
            raise ExportError("کتابخانه genanki نصب نیست؛ خروجی Anki (.apkg) در دسترس نیست.") from exc
        model = genanki.Model(
            1607392321,
            "LeCat Basic",
            fields=[{"name": "Front"}, {"name": "Back"}, {"name": "Tags"}],
            templates=[{
                "name": "Card 1",
                "qfmt": '<div class="front">{{Front}}</div>',
                "afmt": '<div class="front">{{Front}}</div><hr id="answer"><div class="back">{{Back}}</div>',
            }],
            css=".card{font-family:Tahoma,Vazirmatn,sans-serif;font-size:20px;text-align:right;"
                "direction:rtl;color:#222;background:#fffdf8;line-height:1.9;padding:16px}"
                ".front{font-weight:700}",
        )
        deck_id = int(time.time() * 1000) % 1_000_000_000 + 1_700_000_000
        deck = genanki.Deck(deck_id, deck_name)
        for c in cards:
            note = genanki.Note(
                model=model,
                fields=[str(c.get("front", "")), str(c.get("back", "")), str(c.get("tags", ""))],
            )
            deck.add_note(note)
        path = unique_path(out_dir, stem, ".apkg")
        genanki.Package(deck).write_to_file(str(path))
        return path
    raise ExportError("من نمی‌توانم این نوع فایل کارت‌ها را بسازم. خروجی‌های پشتیبانی‌شده: PDF، PowerPoint، Anki (apkg)، HTML، Word، TSV، CSV و JSON هستند.")
