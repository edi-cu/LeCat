"""Import flashcards from JSON, CSV/TSV or Anki .apkg files."""

from __future__ import annotations

import csv
import html
import io
import json
import os
import re
import sqlite3
import tempfile
import zipfile
from pathlib import Path


class CardImportError(ValueError):
    pass


def _decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "utf-16", "cp1256", "windows-1252", "latin-1"):
        try:
            return data.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return data.decode("utf-8", errors="replace")


def _clean_anki_field(text: str) -> str:
    text = str(text or "")
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"</(div|p|li|tr)>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text)
    return text.strip()


def _normalize_item(item: dict) -> dict | None:
    if not isinstance(item, dict):
        return None
    front = item.get("front") or item.get("question") or item.get("term") or item.get("q") or ""
    back = item.get("back") or item.get("answer") or item.get("definition") or item.get("a") or ""
    front = _clean_anki_field(front)
    back = _clean_anki_field(back)
    if not front or not back:
        return None
    tags = item.get("tags") or item.get("tag") or ""
    if isinstance(tags, (list, tuple)):
        tags = ", ".join(str(t).strip() for t in tags if str(t).strip())
    return {"front": front, "back": back, "tags": str(tags).strip()}


def _parse_json(data: bytes) -> list[dict]:
    try:
        parsed = json.loads(_decode(data))
    except json.JSONDecodeError as exc:
        raise CardImportError(f"فایل JSON معتبر نیست: {exc}") from exc
    if isinstance(parsed, dict):
        items = parsed.get("cards") or parsed.get("items") or parsed.get("flashcards") or []
    elif isinstance(parsed, list):
        items = parsed
    else:
        items = []
    result = []
    for item in items:
        norm = _normalize_item(item)
        if norm:
            result.append(norm)
    return result


def _parse_csv(data: bytes, filename: str) -> list[dict]:
    text = _decode(data)
    delimiter = "\t" if filename.lower().endswith(".tsv") else ","
    if not filename.lower().endswith(".tsv"):
        sample = text[:4096]
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
            delimiter = dialect.delimiter
        except csv.Error:
            delimiter = ","
    reader = list(csv.reader(io.StringIO(text), delimiter=delimiter))
    reader = [row for row in reader if any(cell.strip() for cell in row)]
    if not reader:
        return []
    header = [cell.strip().lower() for cell in reader[0]]
    front_idx, back_idx, tags_idx = None, None, None
    aliases_front = {"front", "question", "term", "q", "سوال", "پرسش", "روی"}
    aliases_back = {"back", "answer", "definition", "a", "جواب", "پاسخ", "پشت"}
    aliases_tags = {"tags", "tag", "برچسب", "برچسب‌ها"}
    if any(cell in aliases_front for cell in header) and any(cell in aliases_back for cell in header):
        for i, cell in enumerate(header):
            if cell in aliases_front and front_idx is None:
                front_idx = i
            elif cell in aliases_back and back_idx is None:
                back_idx = i
            elif cell in aliases_tags and tags_idx is None:
                tags_idx = i
        rows = reader[1:]
    else:
        front_idx, back_idx, tags_idx = 0, 1, 2 if len(header) > 2 else None
        rows = reader
    result = []
    for row in rows:
        if front_idx is None or back_idx is None or max(front_idx, back_idx) >= len(row):
            continue
        front = _clean_anki_field(row[front_idx])
        back = _clean_anki_field(row[back_idx])
        if not front or not back:
            continue
        tags = row[tags_idx].strip() if tags_idx is not None and tags_idx < len(row) else ""
        result.append({"front": front, "back": back, "tags": tags})
    return result


def _parse_apkg(data: bytes) -> list[dict]:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise CardImportError("فایل .apkg معتبر نیست.") from exc
    with archive:
        names = set(archive.namelist())
        candidate = None
        for name in ("collection.anki2", "collection.anki21", "collection.anki21b"):
            if name in names:
                candidate = name
                break
        if not candidate:
            raise CardImportError("ساختار فایل Anki شناسایی نشد.")
        raw = archive.read(candidate)
    temp_path = None
    try:
        fd, temp_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        Path(temp_path).write_bytes(raw)
        conn = sqlite3.connect(temp_path)
        try:
            rows = conn.execute("SELECT flds, tags FROM notes ORDER BY id").fetchall()
        except sqlite3.DatabaseError:
            # Some newer packages store a zstd-compressed collection; try python-zstandard if available.
            try:
                import zstandard  # type: ignore
            except ImportError as exc:
                raise CardImportError(
                    "این فایل Anki با فشرده‌سازی جدید ساخته شده است. لطفاً هنگام خروجی گرفتن از Anki گزینه Support older Anki versions را فعال کن."
                ) from exc
            data_decomp = zstandard.ZstdDecompressor().decompress(raw, max_output_size=200 * 1024 * 1024)
            conn.close()
            Path(temp_path).write_bytes(data_decomp)
            conn = sqlite3.connect(temp_path)
            rows = conn.execute("SELECT flds, tags FROM notes ORDER BY id").fetchall()
        result = []
        for flds, tags in rows:
            fields = str(flds or "").split("\x1f")
            front = _clean_anki_field(fields[0]) if fields else ""
            back = _clean_anki_field(fields[1]) if len(fields) > 1 else ""
            if not front or not back:
                continue
            tag_text = ", ".join(str(tags or "").replace(",", " ").split())
            result.append({"front": front, "back": back, "tags": tag_text})
        return result
    finally:
        try:
            conn.close()  # type: ignore[possibly-undefined]
        except Exception:
            pass
        if temp_path:
            try:
                os.unlink(temp_path)
            except OSError:
                pass


def parse_cards_file(filename: str, data: bytes) -> list[dict]:
    name = (filename or "").strip()
    ext = Path(name).suffix.lower()
    if not data:
        raise CardImportError("فایل خالی است.")
    if ext in (".json",):
        items = _parse_json(data)
    elif ext in (".csv", ".tsv", ".txt"):
        items = _parse_csv(data, name)
    elif ext in (".apkg", ".zip"):
        items = _parse_apkg(data)
    else:
        raise CardImportError("فرمت پشتیبانی نمی‌شود. فایل‌های مجاز: CSV، TSV، JSON و Anki (.apkg)")
    if not items:
        raise CardImportError("هیچ کارت معتبری در فایل پیدا نشد.")
    return items
