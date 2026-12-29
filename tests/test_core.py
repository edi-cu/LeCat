"""Core tests for LeCat backend."""

from __future__ import annotations

import base64
import hashlib
import http.client
import io
import json
import os
import sys
import tempfile
import threading
import time
import types
import unittest
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from backend.app import _auto_count, _suggest_model, make_server
from backend.card_import import parse_cards_file
from backend.config import app_root, load_config, mask_key, output_dir, save_config
from backend.db import Database, OCR_PIPELINE_VERSION
from backend.exporter import ExportError, export_cards, export_markdown, md_to_html_body
from backend.extractor import extract_file
from backend.gemini import GeminiClient, GeminiError, make_http_error
from backend.providers import OpenAICompatClient
from backend.retrieval import build_chat_context, tokenize
from backend.srs import review_card
from backend.tts import (
    MAX_TTS_CHARS,
    PODCAST_FEMALE_NAMES,
    PODCAST_MALE_NAMES,
    detect_ai_tts,
    edge_english_voice_for,
    list_edge_voices,
    normalize_tts_text,
    pcm_to_wav,
    podcast_line_speech,
    podcast_speakers,
    podcast_voice_pair,
    split_edge_spans,
    synthesize_ai_tts,
    synthesize_edge_tts,
    synthesize_tts,
)


class TempDataMixin:
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_env = os.environ.get("LECAT_DATA_DIR")
        os.environ["LECAT_DATA_DIR"] = self._tmp.name

    def tearDown(self):
        if self._old_env is None:
            os.environ.pop("LECAT_DATA_DIR", None)
        else:
            os.environ["LECAT_DATA_DIR"] = self._old_env
        self._tmp.cleanup()


class SrsTests(unittest.TestCase):
    def test_good_progression(self):
        card = {"interval": 0, "ease": 2.5, "reps": 0, "lapses": 0}
        now = datetime(2026, 1, 1, tzinfo=timezone.utc)
        step1 = review_card(card, "good", now)
        self.assertEqual(step1["interval"], 1.0)
        self.assertEqual(step1["reps"], 1)
        self.assertTrue(step1["due_at"].startswith("2026-01-02"))
        card.update(step1)
        step2 = review_card(card, "good", now)
        self.assertEqual(step2["interval"], 3.0)
        card.update(step2)
        step3 = review_card(card, "good", now)
        self.assertEqual(step3["interval"], 7.5)
        self.assertEqual(step3["reps"], 3)

    def test_again_resets_and_increases_lapses(self):
        card = {"interval": 10, "ease": 2.5, "reps": 4, "lapses": 0}
        now = datetime(2026, 1, 1, tzinfo=timezone.utc)
        out = review_card(card, "again", now)
        self.assertEqual(out["reps"], 0)
        self.assertEqual(out["lapses"], 1)
        self.assertEqual(out["interval"], 0)
        self.assertLess(out["ease"], 2.5)

    def test_invalid_rating(self):
        with self.assertRaises(ValueError):
            review_card({}, "unknown")


class ExtractorTests(TempDataMixin, unittest.TestCase):
    def test_extract_text_and_html(self):
        txt = Path(self._tmp.name) / "note.md"
        txt.write_text("# عنوان\n\nمتن درس", encoding="utf-8")
        res = extract_file(txt)
        self.assertEqual(res["kind"], "text")
        self.assertEqual(res["ok_pages"], 1)
        self.assertIn("متن درس", res["pages"][0]["text"])

        html = Path(self._tmp.name) / "page.html"
        html.write_text("<html><body><h1>سلام</h1><script>bad()</script><p>دنیا</p></body></html>", encoding="utf-8")
        res_html = extract_file(html)
        self.assertIn("سلام", res_html["pages"][0]["text"])
        self.assertIn("دنیا", res_html["pages"][0]["text"])
        self.assertNotIn("bad()", res_html["pages"][0]["text"])

    def test_extract_docx(self):
        try:
            from docx import Document
        except ImportError:
            self.skipTest("python-docx not installed")
        path = Path(self._tmp.name) / "doc.docx"
        doc = Document()
        doc.add_heading("فصل اول", level=1)
        doc.add_paragraph("این یک متن آزمایشی است.")
        doc.save(str(path))
        res = extract_file(path)
        self.assertEqual(res["kind"], "docx")
        self.assertGreaterEqual(res["ok_pages"], 1)
        self.assertIn("متن آزمایشی", res["pages"][0]["text"])

    def test_text_quality_assessment_flags_gibberish(self):
        from backend.extractor import assess_text_quality

        good = "فتوسنتز فرایندی است که گیاهان با استفاده از نور خورشید قند تولید می‌کنند."
        self.assertTrue(assess_text_quality(good)["ok"])
        self.assertFalse(assess_text_quality("")["ok"])
        self.assertFalse(assess_text_quality("\ufffd\ufffd\ufffd ### @@@ !!! %%% ^^^ ***")["ok"])
        garbage = "\ufb51\ufb52\ufb53\ufb54" * 12
        self.assertFalse(assess_text_quality(garbage)["ok"])
        self.assertEqual(assess_text_quality("ا" * 30 + " " + "ب" * 30 + " ت")["ok"], False)

        # A file with unreadable text is marked unclear instead of silently accepted.
        bad = Path(self._tmp.name) / "bad.txt"
        bad.write_text("\ufffd\ufffd###@@@!!!$$$%%%", encoding="utf-8")
        res = extract_file(bad)
        self.assertEqual(res["ok_pages"], 0)
        self.assertEqual(res["unreadable_pages"][0]["status"], "unclear")

        # Garbage Latin OCR layers (e.g. scanned books with a bad embedded text layer)
        # look letter-heavy but are full of punctuation noise and unpronounceable tokens.
        garbage = (
            "ottarb g p--1Fl\n"
            "tu-tL* l;/s - ,r^Y; el.*l : Ol,ir;\n"
            ".1lJ{C ,l-FQt cS.rb .-,fut' a*'9 ,FU\n"
            "JIX/ .# Cf:+. : ot.l2iacrJ'o g egp\n"
            "Oloooo o?Q!e_r o uli5c il|f..er+erreFu'*rr\n"
        )
        self.assertFalse(assess_text_quality(garbage)["ok"])


class DatabaseTests(TempDataMixin, unittest.TestCase):
    def test_crud(self):
        db = Database(Path(self._tmp.name) / "test.db")
        src = db.add_source(
            {"title": "کتاب", "filename": "book.txt", "stored_path": "x", "kind": "text",
             "pages_count": 1, "ok_pages": 1, "unreadable_pages": [], "chars": 5},
            [{"page": 1, "text": "سلام", "status": "ok"}],
        )
        self.assertEqual(db.get_source_text(src["id"]), "--- صفحه/بخش 1 ---\nسلام")
        self.assertEqual(len(db.list_sources()), 1)

        sess = db.create_session("گفتگو")
        db.add_message(sess["id"], "user", "سلام")
        self.assertEqual(len(db.get_messages(sess["id"])), 1)
        self.assertEqual(db.list_sessions()[0]["message_count"], 1)

        card = db.add_card("سوال", "جواب", "تگ", src["id"])
        self.assertEqual(db.cards_stats()["total"], 1)
        updated = db.update_card(card["id"], {"reps": 1})
        self.assertEqual(updated["reps"], 1)
        db.delete_card(card["id"])
        self.assertEqual(db.cards_stats()["total"], 0)
        db.delete_source(src["id"])
        self.assertEqual(db.list_sources(), [])

    def test_old_ocr_empty_pages_are_requeued_once(self):
        path = Path(self._tmp.name) / "migrate.db"
        db = Database(path)
        pdf_src = db.add_source(
            {"title": "scan", "filename": "scan.pdf", "stored_path": "x", "kind": "pdf",
             "pages_count": 1, "ok_pages": 0, "unreadable_pages": [{"page": 1, "status": "empty"}], "chars": 0},
            [{"page": 1, "text": "", "status": "empty"}],
        )
        txt_src = db.add_source(
            {"title": "blank", "filename": "blank.txt", "stored_path": "y", "kind": "text",
             "pages_count": 1, "ok_pages": 0, "unreadable_pages": [{"page": 1, "status": "empty"}], "chars": 0},
            [{"page": 1, "text": "", "status": "empty"}],
        )
        # Reopening the database migrates old empty PDF pages back to the OCR queue.
        db2 = Database(path)
        self.assertEqual(db2.get_pages(pdf_src["id"])[0]["status"], "needs_ocr")
        migrated = next(s for s in db2.list_sources() if s["id"] == pdf_src["id"])
        self.assertEqual(migrated["unreadable_pages"][0]["status"], "needs_ocr")
        self.assertEqual(db2.get_pages(txt_src["id"])[0]["status"], "empty")
        # Once processed by the current pipeline, an empty result is not retried.
        db2.update_page_text(pdf_src["id"], 1, "", "empty", ocr_version=OCR_PIPELINE_VERSION)
        db3 = Database(path)
        self.assertEqual(db3.get_pages(pdf_src["id"])[0]["status"], "empty")

    def test_old_garbage_pdf_pages_are_requeued(self):
        import sqlite3
        path = Path(self._tmp.name) / "garb.db"
        db = Database(path)
        good = "فتوسنتز فرایندی است که گیاهان با استفاده از نور خورشید قند تولید می‌کنند و اکسیژن آزاد می‌کنند."
        garbage = (
            "ottarb g p--1Fl\n"
            "tu-tL* l;/s - ,r^Y; el.*l : Ol,ir;\n"
            ".1lJ{C ,l-FQt cS.rb .-,fut' a*'9 ,FU\n"
            "JIX/ .# Cf:+. : ot.l2iacrJ'o g egp\n"
            "Oloooo o?Q!e_r o uli5c il|f..er+erreFu'*rr\n"
        )
        src = db.add_source(
            {"title": "book", "filename": "book.pdf", "stored_path": "x", "kind": "pdf",
             "pages_count": 2, "ok_pages": 2, "unreadable_pages": [], "chars": len(good) + len(garbage)},
            [{"page": 1, "text": good, "status": "ok"}, {"page": 2, "text": garbage, "status": "ok"}],
        )
        conn = sqlite3.connect(path)
        try:
            conn.execute("PRAGMA user_version = 0")
            conn.commit()
        finally:
            conn.close()
        db2 = Database(path)
        statuses = {p["page"]: p["status"] for p in db2.get_pages(src["id"])}
        self.assertEqual(statuses, {1: "ok", 2: "needs_ocr"})
        self.assertEqual(db2.list_sources()[0]["ok_pages"], 1)


class ExporterTests(TempDataMixin, unittest.TestCase):
    def test_markdown_exports(self):
        md = "# عنوان\n\nمتن **مهم** و `کد`.\n\n- یک\n- دو\n\n| الف | ب |\n|---|---|\n| ۱ | ۲ |"
        body = md_to_html_body(md)
        self.assertIn("<h1>", body)
        self.assertIn("<strong>مهم</strong>", body)
        self.assertIn("<table>", body)
        out_html = export_markdown(md, "جزوه", "html", Path(self._tmp.name))
        self.assertTrue(out_html.exists())
        self.assertIn('dir="rtl"', out_html.read_text(encoding="utf-8"))
        with self.assertRaises(ExportError):
            export_markdown(md, "جزوه", "md", Path(self._tmp.name))

    def test_word_exports(self):
        from docx import Document
        from docx.oxml.ns import qn
        md = (
            "# خلاصه Mixed Title\n\n"
            "گیاهان با sunlight انرژی می‌سازند.\n\n"
            "Pure English paragraph here.\n\n"
            "- نکته اول\n- نکته دوم\n\n"
            "| ستون | Column |\n|---|---|\n| مقدار | Value |\n\n"
            "```\nprint('hello')\n```"
        )
        out = export_markdown(md, "عنوان Mixed", "docx", Path(self._tmp.name))
        self.assertTrue(out.exists())
        self.assertGreater(out.stat().st_size, 1000)
        doc = Document(str(out))
        persian = next(p for p in doc.paragraphs if "گیاهان" in p.text)
        english = next(p for p in doc.paragraphs if "Pure English" in p.text)
        code = next(p for p in doc.paragraphs if "print('hello')" in p.text)
        self.assertIsNotNone(persian._p.pPr.find(qn("w:bidi")))
        self.assertIsNone(english._p.pPr.find(qn("w:bidi")))
        self.assertIsNone(code._p.pPr.find(qn("w:bidi")))
        self.assertEqual(len(doc.tables), 1)
        self.assertEqual(len(doc.tables[0].rows), 2)
        self.assertIsNotNone(doc.tables[0]._tbl.tblPr.find(qn("w:bidiVisual")))
        self.assertEqual(doc.tables[0].cell(0, 0).text, "ستون")
        self.assertEqual(doc.tables[0].cell(1, 1).text, "Value")
        # Error for the still-removed Markdown format is friendly.
        with self.assertRaises(ExportError) as ctx:
            export_markdown(md, "جزوه", "md", Path(self._tmp.name))
        self.assertIn("نمی‌توانم", str(ctx.exception))

    def test_card_exports(self):
        cards = [
            {"front": "پرسش یک", "back": "پاسخ یک", "tags": "تگ"},
            {"front": "Q2", "back": "A2", "tags": ""},
        ]
        for fmt in ("json", "tsv", "csv", "html"):
            path = export_cards(cards, fmt, Path(self._tmp.name), deck_name="LeCat")
            self.assertTrue(path.exists(), fmt)
        data = json.loads((Path(self._tmp.name) / [p.name for p in Path(self._tmp.name).iterdir() if p.suffix == ".json"][0]).read_text(encoding="utf-8"))
        self.assertEqual(len(data), 2)
        try:
            import genanki  # noqa: F401
            apkg = export_cards(cards, "apkg", Path(self._tmp.name), deck_name="LeCat")
            self.assertTrue(apkg.exists())
            self.assertGreater(apkg.stat().st_size, 500)
        except ImportError:
            pass


class ServerTests(TempDataMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.server = make_server(port=0, web_dir=app_root() / "web", db_path=Path(self._tmp.name) / "server.db")
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        super().tearDown()

    def request(self, path, method="GET", data=None):
        body = None
        headers = {}
        if data is not None:
            body = json.dumps(data).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(self.base + path, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def raw_request(self, method, path, headers=None, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=10)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            resp = conn.getresponse()
            raw = resp.read()
            try:
                data = json.loads(raw.decode("utf-8"))
            except Exception:
                data = raw
            return resp.status, data
        finally:
            conn.close()

    def test_request_origin_and_content_type_guard(self):
        port = self.server.server_address[1]
        local_host = f"127.0.0.1:{port}"
        # Foreign Host is rejected, including static files.
        status, _ = self.raw_request("GET", "/api/health", {"Host": "evil.example"})
        self.assertEqual(status, 403)
        status, _ = self.raw_request("GET", "/", {"Host": "evil.example"})
        self.assertEqual(status, 403)
        # Foreign Origin is rejected.
        status, _ = self.raw_request("GET", "/api/health", {"Host": local_host, "Origin": "http://evil.example"})
        self.assertEqual(status, 403)
        # Local Host/Origin are accepted (127.0.0.1 and localhost).
        status, data = self.raw_request("GET", "/api/health", {
            "Host": local_host, "Origin": f"http://{local_host}",
        })
        self.assertEqual(status, 200)
        self.assertTrue(data.get("ok"))
        status, _ = self.raw_request("GET", "/api/health", {"Host": f"localhost:{port}"})
        self.assertEqual(status, 200)
        # POST with a body requires application/json.
        status, _ = self.raw_request("POST", "/api/settings", {
            "Host": local_host, "Origin": f"http://{local_host}", "Content-Type": "text/plain",
        }, body=b"{}")
        self.assertEqual(status, 403)
        status, data = self.raw_request("POST", "/api/settings", {
            "Host": local_host, "Origin": f"http://{local_host}", "Content-Type": "application/json",
        }, body=b"{}")
        self.assertEqual(status, 200)
        self.assertTrue(data.get("ok"))

    def test_update_download_ignores_client_fields_and_requires_digest(self):
        import backend.updater as updater
        calls = []
        asset = {
            "name": "LeCat-Setup-9.9.9.exe",
            "size": 222,
            "download_url": "https://github.com/edi-cu/LeCat/releases/download/v9.9.9/LeCat-Setup-9.9.9.exe",
            "digest": "sha256:" + "a" * 64,
        }
        old_check = updater.check_updates
        old_start = updater.start_download
        try:
            updater.check_updates = lambda proxy="", force=False: {  # type: ignore[assignment]
                "update_available": True, "recommended_asset": asset, "error": "",
            }

            def fake_start(url, filename="LeCat-Update.zip", expected_size=0, digest="", proxy=""):
                calls.append((url, filename, expected_size, digest, proxy))
                return {"state": "downloading"}

            updater.start_download = fake_start  # type: ignore[assignment]
            status, data = self.request("/api/update/download", "POST", {
                "url": "https://evil.example/payload.exe",
                "filename": "evil.exe",
                "size": 1,
                "digest": "sha256:" + "b" * 64,
            })
            self.assertEqual(status, 200)
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0][0], asset["download_url"])
            self.assertEqual(calls[0][1], asset["name"])
            self.assertEqual(calls[0][2], asset["size"])
            self.assertEqual(calls[0][3], asset["digest"])

            # Missing digest on the server-side release is rejected.
            calls.clear()
            asset_no_digest = dict(asset, digest="")
            updater.check_updates = lambda proxy="", force=False: {  # type: ignore[assignment]
                "update_available": True, "recommended_asset": asset_no_digest, "error": "",
            }
            status, data = self.request("/api/update/download", "POST", {
                "url": asset["download_url"], "filename": asset["name"],
                "size": asset["size"], "digest": asset["digest"],
            })
            self.assertEqual(status, 400)
            self.assertIn("دستی", data.get("error", ""))
            self.assertEqual(calls, [])
        finally:
            updater.check_updates = old_check
            updater.start_download = old_start

    def test_static_and_health(self):
        status, _ = self.request("/api/health")
        self.assertEqual(status, 200)
        with urllib.request.urlopen(self.base + "/", timeout=10) as resp:
            html = resp.read().decode("utf-8")
        self.assertIn("LeCat", html)

    def test_settings_flow(self):
        status, data = self.request("/api/settings")
        self.assertEqual(status, 200)
        self.assertFalse(data["settings"]["has_key"])
        status, data = self.request("/api/settings", "POST", {"api_key": "AIzaTestKey123456", "model": "gemini-2.5-flash"})
        self.assertEqual(status, 200)
        self.assertTrue(data["settings"]["has_key"])
        self.assertNotIn("AIzaTestKey123456", json.dumps(data))
        self.assertEqual(load_config()["api_key"], "AIzaTestKey123456")
        self.assertEqual(mask_key("AIzaTestKey123456"), "AIza…3456")

        # Custom output directory + proxy settings
        custom_out = Path(self._tmp.name) / "my-out"
        status, data = self.request("/api/settings", "POST", {
            "output_dir": str(custom_out), "proxy": "http://127.0.0.1:7890",
            "base_url": "https://example.com/v1beta", "font_size": "large",
        })
        self.assertEqual(status, 200)
        self.assertTrue(custom_out.is_dir())
        self.assertEqual(data["settings"]["proxy"], "http://127.0.0.1:7890")
        self.assertEqual(data["settings"]["font_size"], "large")
        self.assertEqual(Path(data["settings"]["output_dir"]), custom_out.resolve())
        self.assertEqual(output_dir(), custom_out.resolve())

        # Invalid base URL rejected
        status, data = self.request("/api/settings", "POST", {"base_url": "ftp://bad"})
        self.assertEqual(status, 400)

        status, data = self.request("/api/settings", "POST", {"clear_key": True})
        self.assertFalse(data["settings"]["has_key"])

    def test_quiz_custom_count_validation(self):
        # Without a key, generation should fail cleanly with a key-related error.
        content = base64.b64encode("متن نمونه".encode("utf-8")).decode("ascii")
        status, data = self.request("/api/sources/upload", "POST", {"filename": "s.txt", "content_base64": content})
        sid = data["source"]["id"]
        status, data = self.request("/api/generate", "POST", {"action": "quiz", "source_ids": [sid], "count": 17})
        self.assertEqual(status, 400)
        self.assertIn("کلید", data["error"])
        # Empty count means automatic selection.
        status, data = self.request("/api/generate", "POST", {"action": "quiz", "source_ids": [sid], "count": ""})
        self.assertEqual(status, 400)
        self.assertIn("کلید", data["error"])

    def test_fs_browser_endpoints(self):
        status, data = self.request("/api/fs/list")
        self.assertEqual(status, 200)
        self.assertGreaterEqual(len(data["roots"]), 1)
        base = Path(self._tmp.name) / "base"
        base.mkdir()
        status, data = self.request("/api/fs/mkdir", "POST", {"parent": str(base), "name": "NewFolder"})
        self.assertEqual(status, 200)
        new_dir = Path(data["path"])
        self.assertTrue(new_dir.is_dir())
        status, data = self.request("/api/fs/list?path=" + urllib.parse.quote(str(base)))
        self.assertEqual(status, 200)
        names = [e["name"] for e in data["entries"]]
        self.assertIn("NewFolder", names)
        status, data = self.request("/api/fs/mkdir", "POST", {"parent": str(base), "name": "bad/name"})
        self.assertEqual(status, 400)
        status, data = self.request("/api/fs/list?path=" + urllib.parse.quote(str(base / "does-not-exist")))
        self.assertEqual(status, 400)

    def test_upload_generate_card_flow(self):
        content = base64.b64encode("متن نمونه برای مطالعه".encode("utf-8")).decode("ascii")
        status, data = self.request("/api/sources/upload", "POST", {"filename": "sample.txt", "content_base64": content})
        self.assertEqual(status, 200)
        src = data["source"]
        self.assertEqual(src["ok_pages"], 1)
        self.assertIn("sample", src["title"])

        status, data = self.request("/api/sources")
        self.assertEqual(len(data["sources"]), 1)
        status, data = self.request(f"/api/sources/{src['id']}")
        self.assertEqual(status, 200)
        self.assertEqual(len(data["source"]["pages"]), 1)

        # Chat without key -> clear 400 JSON
        status, data = self.request("/api/chat", "POST", {"message": "سلام"})
        self.assertEqual(status, 400)
        self.assertTrue(data.get("needs_key"))

        # Manual card + review
        status, data = self.request("/api/cards", "POST", {"front": "سوال", "back": "جواب"})
        self.assertEqual(status, 200)
        card_id = data["card"]["id"]
        self.assertEqual(data["stats"]["total"], 1)
        status, data = self.request(f"/api/cards/{card_id}/review", "POST", {"rating": "good"})
        self.assertEqual(status, 200)
        self.assertEqual(data["card"]["reps"], 1)

        status, data = self.request("/api/cards/export", "POST", {
            "format": "json", "source_title": "Sample Source",
        })
        self.assertEqual(status, 200)
        self.assertTrue(Path(data["path"]).exists())
        self.assertEqual(Path(data["path"]).parent,
                         Path(self._tmp.name) / "outputs" / "فلش‌کارت‌ها" / "Sample Source")

        status, data = self.request("/api/export", "POST", {
            "title": "خلاصه", "markdown": "# سلام", "format": "html",
            "category": "summary", "source_title": "Sample Source",
        })
        self.assertEqual(status, 200)
        self.assertTrue(Path(data["path"]).exists())
        self.assertEqual(Path(data["path"]).parent,
                         Path(self._tmp.name) / "outputs" / "خلاصه‌ها" / "Sample Source")

        custom_out = Path(self._tmp.name) / "custom-output"
        self.request("/api/settings", "POST", {"output_dir": str(custom_out)})
        for cat_folder in ("آزمون‌ها", "فلش‌کارت‌ها", "خلاصه‌ها", "ترجمه", "کمک‌آموزشی", "برنامه مطالعه"):
            self.assertTrue((custom_out / cat_folder).is_dir())
        status, data = self.request("/api/export", "POST", {
            "title": "خلاصه", "markdown": "# سلام", "format": "html",
            "category": "plan", "source_title": "My Source",
        })
        self.assertEqual(status, 200)
        self.assertEqual(Path(data["path"]).parent.resolve(),
                         (custom_out / "برنامه مطالعه" / "My Source").resolve())

        # Open-folder endpoint must not allow paths outside the output directory.
        status, _ = self.request("/api/open-folder", "POST", {"folder": str(Path(self._tmp.name))})
        self.assertEqual(status, 400)

        status, data = self.request(f"/api/sources/{src['id']}", "DELETE")
        self.assertEqual(status, 200)
        status, data = self.request("/api/sources")
        self.assertEqual(len(data["sources"]), 0)


    def test_reveal_key_and_reset(self):
        status, data = self.request("/api/settings", "POST", {
            "api_key": "AIzaSecretKey9876", "model": "gemini-2.5-pro",
            "proxy": "http://127.0.0.1:7890", "base_url": "https://example.com/v1beta",
            "gamma_api_key": "sk-gamma-secret-1234",
        })
        self.assertEqual(status, 200)
        status, data = self.request("/api/settings/reveal-key")
        self.assertEqual(status, 200)
        self.assertEqual(data["api_key"], "AIzaSecretKey9876")
        status, data = self.request("/api/settings/reveal-key?field=gamma")
        self.assertEqual(status, 200)
        self.assertEqual(data["api_key"], "sk-gamma-secret-1234")
        status, data = self.request("/api/settings/reset", "POST", {})
        self.assertEqual(status, 200)
        self.assertFalse(data["settings"]["has_key"])
        self.assertFalse(data["settings"]["has_gamma_key"])
        self.assertEqual(self.request("/api/settings/reveal-key?field=gamma")[1]["api_key"], "")
        self.assertEqual(data["settings"]["model"], "gemini-2.5-flash")
        self.assertEqual(data["settings"]["proxy"], "")
        self.assertEqual(data["settings"]["base_url"], "")
        self.assertEqual(data["settings"]["font_size"], "medium")
        self.assertEqual(data["settings"]["output_dir"], str(Path(self._tmp.name) / "outputs"))

    def test_data_clear(self):
        content = base64.b64encode("متن".encode("utf-8")).decode("ascii")
        status, data = self.request("/api/sources/upload", "POST", {"filename": "a.txt", "content_base64": content})
        stored = Path(data["source"]["stored_path"])
        self.assertTrue(stored.exists())
        self.request("/api/cards", "POST", {"front": "Q", "back": "A"})
        self.server.db.create_session("s")
        status, data = self.request("/api/data/stats")
        self.assertEqual(data["stats"], {"sources": 1, "cards": 1, "sessions": 1, "notes": 0})
        storage = data["storage"]
        self.assertGreater(storage["total"], 0)
        self.assertGreaterEqual(storage["uploads"], len("متن".encode("utf-8")))
        self.assertGreaterEqual(storage["database"], 0)
        self.assertGreaterEqual(storage["config"], 0)
        self.assertGreater(storage["disk_total"], 0)
        status, data = self.request("/api/data/clear", "POST", {"sources": True})
        self.assertEqual(status, 200)
        self.assertFalse(stored.exists())
        self.assertEqual(self.request("/api/data/stats")[1]["stats"], {"sources": 0, "cards": 1, "sessions": 1, "notes": 0})
        status, data = self.request("/api/data/clear", "POST", {"cards": True, "sessions": True})
        self.assertEqual(status, 200)
        self.assertEqual(self.request("/api/data/stats")[1]["stats"], {"sources": 0, "cards": 0, "sessions": 0, "notes": 0})
        status, data = self.request("/api/data/clear", "POST", {})
        self.assertEqual(status, 400)

    def test_ocr_validation_and_page_stats(self):
        content = base64.b64encode("متن".encode("utf-8")).decode("ascii")
        status, data = self.request("/api/sources/upload", "POST", {"filename": "a.txt", "content_base64": content})
        sid = data["source"]["id"]
        status, data = self.request(f"/api/sources/{sid}/ocr", "POST", {})
        self.assertEqual(status, 400)
        self.assertIn("PDF", data["error"])

        # Simulate a PDF source with one needs_ocr page and verify DB stats refresh.
        db = self.server.db
        src = db.add_source(
            {"title": "scan", "filename": "scan.pdf", "stored_path": "x", "kind": "pdf",
             "pages_count": 2, "ok_pages": 1, "unreadable_pages": [{"page": 2, "status": "needs_ocr"}], "chars": 5},
            [{"page": 1, "text": "hello", "status": "ok"},
             {"page": 2, "text": "", "status": "needs_ocr"}],
        )
        status, data = self.request(f"/api/sources/{src['id']}/ocr", "POST", {})
        self.assertEqual(status, 400)
        self.assertIn("کلید", data["error"])
        self.assertEqual(len(db.get_pages_needing_ocr(src["id"])), 1)
        db.update_page_text(src["id"], 2, "متن استخراج شده", "ok")
        updated = db.refresh_source_stats(src["id"])
        self.assertEqual(updated["ok_pages"], 2)
        self.assertEqual(updated["unreadable_pages"], [])
        self.assertEqual(updated["chars"], len("hello") + len("متن استخراج شده"))
        self.assertIsNone(db.get_pages_needing_ocr(src["id"])[0] if db.get_pages_needing_ocr(src["id"]) else None)

    def test_local_ocr_page_result_and_unclear_flag(self):
        db = self.server.db
        src = db.add_source(
            {"title": "scan2", "filename": "scan2.pdf", "stored_path": "x", "kind": "pdf",
             "pages_count": 3, "ok_pages": 1,
             "unreadable_pages": [{"page": 2, "status": "needs_ocr"}, {"page": 3, "status": "needs_ocr"}],
             "chars": 10},
            [{"page": 1, "text": "متن معتبر صفحه اول", "status": "ok"},
             {"page": 2, "text": "", "status": "needs_ocr"},
             {"page": 3, "text": "", "status": "needs_ocr"}],
        )
        good_text = "فتوسنتز فرایندی است که گیاهان با استفاده از نور خورشید قند تولید می‌کنند."
        status, data = self.request(f"/api/sources/{src['id']}/pages/2/ocr", "POST", {
            "text": good_text, "confidence": 0.96, "engine": "ketab",
        })
        self.assertEqual(status, 200)
        self.assertEqual(data["page"]["status"], "ok")
        self.assertEqual(data["source"]["ok_pages"], 2)

        status, data = self.request(f"/api/sources/{src['id']}/pages/3/ocr", "POST", {
            "text": "\ufffd\ufffd###@@@!!!", "confidence": 0.9,
        })
        self.assertEqual(status, 200)
        self.assertEqual(data["page"]["status"], "unclear")
        self.assertEqual(data["source"]["ok_pages"], 2)
        self.assertEqual(data["source"]["unreadable_pages"][0]["status"], "unclear")

        status, data = self.request(f"/api/sources/{src['id']}/pages/3/ocr", "POST", {
            "text": good_text, "confidence": 0.1,
        })
        self.assertEqual(status, 200)
        self.assertEqual(data["page"]["status"], "unclear")

        status, data = self.request(f"/api/sources/{src['id']}/pages/3/ocr", "POST", {"text": "", "confidence": 0.0})
        self.assertEqual(status, 200)
        self.assertEqual(data["page"]["status"], "empty")

        # Invalid page numbers and non-PDF sources are rejected with a clear error.
        status, data = self.request(f"/api/sources/{src['id']}/pages/99/ocr", "POST", {"text": "x"})
        self.assertEqual(status, 400)
        status, data = self.request(f"/api/sources/{src['id']}/ocr/pages/1/image")
        # The stored path is fake, so rendering fails as a client error, not a crash.
        self.assertIn(status, (400, 404))
        content = base64.b64encode("متن".encode("utf-8")).decode("ascii")
        status, data = self.request("/api/sources/upload", "POST", {"filename": "a.txt", "content_base64": content})
        sid = data["source"]["id"]
        status, data = self.request(f"/api/sources/{sid}/pages/1/ocr", "POST", {"text": "x"})
        self.assertEqual(status, 400)

    def test_has_gemini_key_setting_for_ocr_suggestion(self):
        status, data = self.request("/api/settings", "POST", {"api_key": "AIzaTestKey123456"})
        self.assertEqual(status, 200)
        self.assertTrue(data["settings"]["has_gemini_key"])
        status, data = self.request("/api/settings", "POST", {"clear_key": True})
        self.assertEqual(status, 200)
        self.assertFalse(data["settings"]["has_gemini_key"])

    def test_cards_import_endpoint_dedupe(self):
        csv_data = "front,back,tags\nImportQ1,ImportA1,t\nImportQ2,ImportA2,\n".encode("utf-8")
        payload = {"filename": "cards.csv", "content_base64": base64.b64encode(csv_data).decode("ascii")}
        status, data = self.request("/api/cards/import", "POST", payload)
        self.assertEqual(status, 200)
        self.assertEqual(data["imported"], 2)
        self.assertEqual(data["skipped"], 0)
        status, data = self.request("/api/cards/import", "POST", payload)
        self.assertEqual(status, 200)
        self.assertEqual(data["imported"], 0)
        self.assertEqual(data["skipped"], 2)
        self.assertEqual(self.request("/api/cards")[1]["stats"]["total"], 2)

    def test_quiz_results_wrong_bank_and_dashboard(self):
        status, data = self.request("/api/cards", "POST", {"front": "CardQ", "back": "CardA"})
        card_id = data["card"]["id"]
        self.request(f"/api/cards/{card_id}/review", "POST", {"rating": "good"})

        result_payload = {
            "title": "آزمون تست",
            "total": 2,
            "correct": 1,
            "wrong_questions": [{
                "question": "سوال غلط؟", "options": ["الف", "ب", "پ", "ت"],
                "answer_index": 1, "explanation": "توضیح پاسخ",
            }],
            "correct_questions": ["سوال درست؟"],
        }
        status, data = self.request("/api/quiz/results", "POST", result_payload)
        self.assertEqual(status, 200)
        self.assertEqual(data["wrong_questions"], 1)
        self.assertEqual(data["quizzes"]["count"], 1)
        status, data = self.request("/api/wrong-questions")
        self.assertEqual(len(data["questions"]), 1)
        wrong = data["questions"][0]
        self.assertEqual(wrong["options"], ["الف", "ب", "پ", "ت"])
        self.assertEqual(wrong["answer_index"], 1)

        # Answering it wrong again increments the counter.
        self.request("/api/quiz/results", "POST", result_payload)
        status, data = self.request("/api/wrong-questions")
        self.assertEqual(data["questions"][0]["times_wrong"], 2)

        # Answering it correctly later removes it from the bank.
        fixed_payload = dict(result_payload)
        fixed_payload["wrong_questions"] = []
        fixed_payload["correct_questions"] = ["سوال غلط؟"]
        self.request("/api/quiz/results", "POST", fixed_payload)
        status, data = self.request("/api/wrong-questions")
        self.assertEqual(data["questions"], [])

        status, data = self.request("/api/dashboard")
        self.assertEqual(status, 200)
        dash = data["dashboard"]
        self.assertGreaterEqual(dash["streak"], 1)
        self.assertGreaterEqual(dash["reviewed_today"], 1)
        self.assertGreaterEqual(sum(d["count"] for d in dash["weekly"]), 1)
        self.assertEqual(dash["quizzes"]["count"], 3)
        self.assertEqual(len(dash["recent_quizzes"]), 3)
        self.assertEqual(dash["cards"]["learned"], 1)

        # Add one wrong question and delete it manually.
        self.request("/api/quiz/results", "POST", result_payload)
        wrong_id = self.request("/api/wrong-questions")[1]["questions"][0]["id"]
        status, data = self.request(f"/api/wrong-questions/{wrong_id}", "DELETE")
        self.assertEqual(status, 200)
        self.assertEqual(data["questions"], [])

    def test_quiz_history_details(self):
        details = [
            {"question": "سوال اول؟", "options": ["الف", "ب", "پ"], "selected": 2, "answer": 0,
             "explanation": "چون الف درست است."},
            {"question": "سوال دوم؟", "options": ["یک", "دو"], "selected": 1, "answer": 1,
             "explanation": ""},
        ]
        status, data = self.request("/api/quiz/results", "POST", {
            "title": "آزمون تاریخچه", "total": 2, "correct": 1,
            "wrong_questions": [{
                "question": "سوال اول؟", "options": ["الف", "ب", "پ"],
                "answer_index": 0, "explanation": "چون الف درست است.",
            }],
            "correct_questions": ["سوال دوم؟"],
            "details": details,
        })
        self.assertEqual(status, 200)
        result_id = data["result"]["id"]
        status, data = self.request("/api/quiz/results")
        self.assertEqual(status, 200)
        self.assertEqual(len(data["results"]), 1)
        self.assertEqual(data["results"][0]["id"], result_id)
        self.assertNotIn("details", data["results"][0])
        status, data = self.request(f"/api/quiz/results/{result_id}")
        self.assertEqual(status, 200)
        saved = data["result"]["details"]
        self.assertEqual(len(saved), 2)
        self.assertEqual(saved[0]["selected"], 2)
        self.assertEqual(saved[0]["answer"], 0)
        self.assertIn("الف", saved[0]["explanation"])
        status, _ = self.request("/api/quiz/results/999999")
        self.assertEqual(status, 404)
        status, data = self.request(f"/api/quiz/results/{result_id}", "DELETE")
        self.assertEqual(status, 200)
        self.assertTrue(data["removed"])
        status, data = self.request("/api/quiz/results")
        self.assertEqual(data["results"], [])
        status, data = self.request("/api/quiz/results/999999", "DELETE")
        self.assertEqual(status, 200)
        self.assertFalse(data["removed"])

    def test_mixed_quiz_grading_podcast_and_citations(self):
        import backend.app as app_mod
        from backend.retrieval import build_chat_context
        content = base64.b64encode("فتوسنتز در گیاهان با جذب نور خورشید انجام می‌شود و اکسیژن آزاد می‌کند.".encode("utf-8")).decode("ascii")
        status, src_data = self.request("/api/sources/upload", "POST", {"filename": "notes.txt", "content_base64": content})
        self.assertEqual(status, 200)
        sid = src_data["source"]["id"]

        citations_ctx, info = build_chat_context(
            [{"id": sid, "title": "notes", "pages": [{"page": 1, "text": "فتوسنتز فرایند ساخت غذا در گیاهان است.", "status": "ok"}]}],
            "فتوسنتز چیست؟",
        )
        self.assertTrue(info["citations"])
        self.assertEqual(info["citations"][0]["source_id"], sid)
        self.assertEqual(info["citations"][0]["page"], 1)
        self.assertIn("فتوسنتز", info["citations"][0]["snippet"])

        session = self.server.db.create_session("گفتگو")
        saved_msg = self.server.db.add_message(session["id"], "assistant", "پاسخ", citations=info["citations"])
        self.assertEqual(saved_msg["citations"][0]["source_title"], "notes")
        status, data = self.request(f"/api/sessions/{session['id']}")
        self.assertEqual(status, 200)
        self.assertEqual(data["messages"][-1]["citations"][0]["page"], 1)

        captured = {}

        class FakeClient:
            def generate_json(self, system_prompt, user_prompt, schema):
                captured["system"] = system_prompt
                captured["user"] = user_prompt
                if "پادکست" in system_prompt:
                    return {"title": "پادکست فتوسنتز", "lines": [
                        {"speaker": "A", "text": "سلام! امروز درباره فتوسنتز حرف می‌زنیم."},
                        {"speaker": "B", "text": "فتوسنتز غذا را از نور خورشید می‌سازد."},
                    ]}
                if "ارزیاب" in system_prompt:
                    return {"correct": False, "score": 40, "feedback": "نکته اصلی جا افتاده است."}
                return {"title": "آزمون ترکیبی", "questions": [
                    {"type": "mcq", "question": "کدام گزینه درست است؟", "options": ["الف", "ب", "پ", "ت"], "answer_index": 0, "answer": "الف", "explanation": "الف درست است."},
                    {"type": "true_false", "question": "فتوسنتز اکسیژن آزاد می‌کند.", "options": ["درست", "غلط"], "answer_index": 0, "answer": "درست", "explanation": "درست است."},
                    {"type": "fill_blank", "question": "گیاهان با ____ غذا می‌سازند.", "answer": "نور خورشید", "explanation": "نور خورشید."},
                    {"type": "short_answer", "question": "فتوسنتز چیست؟", "answer": "ساخت غذا در گیاهان", "explanation": "ساخت غذا."},
                    {"type": "essay", "question": "نقش فتوسنتز را توضیح بده.", "answer": "تولید غذا و اکسیژن", "explanation": "تولید غذا."},
                ]}

        original = app_mod._client_from_config
        app_mod._client_from_config = lambda *a, **k: FakeClient()
        try:
            status, data = self.request("/api/generate", "POST", {
                "action": "quiz", "source_ids": [sid], "count": 5, "quiz_mode": "mixed",
            })
            self.assertEqual(status, 200)
            qs = data["quiz"]["questions"]
            self.assertEqual(len(qs), 5)
            self.assertEqual([q["type"] for q in qs], ["mcq", "true_false", "fill_blank", "short_answer", "essay"])
            self.assertEqual(qs[2]["answer"], "نور خورشید")
            self.assertEqual(data["quiz"]["quiz_mode"], "mixed")

            status, data = self.request("/api/quiz/grade", "POST", {
                "question": "گیاهان با ____ غذا می‌سازند.", "type": "fill_blank",
                "reference_answer": "نور خورشید", "user_answer": " نور  خورشید ", "explanation": "",
            })
            self.assertEqual(status, 200)
            self.assertTrue(data["correct"])
            self.assertEqual(data["method"], "local")

            status, data = self.request("/api/quiz/grade", "POST", {
                "question": "فتوسنتز چیست؟", "type": "short_answer",
                "reference_answer": "ساخت غذا در گیاهان", "user_answer": "گیاهان غذا می‌سازند", "explanation": "",
            })
            self.assertEqual(status, 200)
            self.assertFalse(data["correct"])
            self.assertEqual(data["score"], 40)
            self.assertIn("جا افتاده", data["feedback"])

            status, data = self.request("/api/generate", "POST", {
                "action": "podcast", "source_ids": [sid], "instruction": "مرور سریع",
            })
            self.assertEqual(status, 200)
            self.assertEqual(data["type"], "podcast")
            self.assertEqual(len(data["lines"]), 2)
            self.assertEqual(data["lines"][0]["speaker"], "A")
            self.assertEqual(data["lines"][1]["speaker"], "B")
            self.assertEqual(captured["system"], app_mod.prompts.PODCAST_SYSTEM)
        finally:
            app_mod._client_from_config = original

        status, data = self.request("/api/quiz/results", "POST", {
            "title": "آزمون ترکیبی", "total": 2, "correct": 1, "source_title": "notes",
            "details": [
                {"type": "fill_blank", "question": "گیاهان با ____ غذا می‌سازند.", "options": [],
                 "selected": "خاک", "answer": -1, "answer_text": "نور خورشید", "explanation": "نور خورشید."},
                {"type": "mcq", "question": "کدام گزینه درست است؟", "options": ["الف", "ب"],
                 "selected": 0, "answer": 0, "answer_text": "الف", "explanation": "الف."},
            ],
            "wrong_questions": [
                {"type": "fill_blank", "question": "گیاهان با ____ غذا می‌سازند.", "options": [],
                 "answer_index": -1, "answer_text": "نور خورشید", "explanation": "نور خورشید."},
            ],
            "correct_questions": ["کدام گزینه درست است؟"],
        })
        self.assertEqual(status, 200)
        status, wrong = self.request("/api/wrong-questions")
        self.assertEqual(status, 200)
        self.assertEqual(len(wrong["questions"]), 1)
        self.assertEqual(wrong["questions"][0]["qtype"], "fill_blank")
        self.assertEqual(wrong["questions"][0]["answer_text"], "نور خورشید")

    def test_podcast_history_export_speakers_and_voices(self):
        import backend.app as app_mod

        pair = podcast_voice_pair("fa-IR-FaridNeural")
        self.assertEqual(pair["male"], "fa-IR-FaridNeural")
        self.assertEqual(pair["female"], "fa-IR-DilaraNeural")
        custom = podcast_voice_pair("fa-IR-AriaNeural")
        self.assertEqual(custom["female"], "fa-IR-AriaNeural")
        self.assertEqual(custom["male"], "fa-IR-FaridNeural")
        speakers = podcast_speakers("fa-IR-DilaraNeural")
        self.assertIn(speakers["A"]["name"], PODCAST_FEMALE_NAMES)
        self.assertIn(speakers["B"]["name"], PODCAST_MALE_NAMES)
        self.assertEqual(speakers["A"]["voice"], "fa-IR-DilaraNeural")
        self.assertEqual(speakers["B"]["voice"], "fa-IR-FaridNeural")
        self.assertEqual(podcast_line_speech(speakers["A"]["name"], "سلام"), "سلام")

        content = base64.b64encode("فتوسنتز در گیاهان با جذب نور خورشید انجام می‌شود.".encode("utf-8")).decode("ascii")
        status, src_data = self.request("/api/sources/upload", "POST", {"filename": "notes.txt", "content_base64": content})
        self.assertEqual(status, 200)
        sid = src_data["source"]["id"]

        class FakeClient:
            def generate_json(self, system_prompt, user_prompt, schema):
                return {"title": "پادکست فتوسنتز", "lines": [
                    {"speaker": "A", "text": "سلام! امروز درباره فتوسنتز حرف می‌زنیم."},
                    {"speaker": "B", "text": "فتوسنتز غذا را از نور خورشید می‌سازد."},
                ]}

        original_client = app_mod._client_from_config
        app_mod._client_from_config = lambda *a, **k: FakeClient()
        try:
            status, data = self.request("/api/generate", "POST", {
                "action": "podcast", "source_ids": [sid], "instruction": "مرور سریع",
            })
        finally:
            app_mod._client_from_config = original_client
        self.assertEqual(status, 200)
        self.assertEqual(data["type"], "podcast")
        self.assertIn("history_id", data)
        self.assertEqual(set(data["speakers"].keys()), {"A", "B"})
        self.assertTrue(data["speakers"]["A"]["name"])
        self.assertTrue(data["speakers"]["B"]["name"])

        status, hist = self.request("/api/studio-results?kind=podcast")
        self.assertEqual(status, 200)
        self.assertEqual(len(hist["results"]), 1)
        item = hist["results"][0]
        self.assertEqual(item["kind"], "podcast")
        self.assertEqual(item["category"], "podcast")
        self.assertEqual(item["line_count"], 2)
        self.assertEqual(item["speaker_names"], [data["speakers"]["A"]["name"], data["speakers"]["B"]["name"]])
        self.assertNotIn("podcast", item)
        status, detail = self.request(f"/api/studio-results/{item['id']}")
        self.assertEqual(status, 200)
        saved_podcast = detail["result"]["podcast"]
        self.assertEqual(len(saved_podcast["lines"]), 2)
        self.assertEqual(saved_podcast["speakers"]["A"]["name"], data["speakers"]["A"]["name"])

        tts_calls = []

        def fake_edge_tts(text, *, voice="", proxy=""):
            tts_calls.append((text, voice))
            return {"audio": b"MP3:" + str(len(tts_calls)).encode("ascii") + b":", "voice": voice}

        original_tts = app_mod.synthesize_edge_tts
        app_mod.synthesize_edge_tts = fake_edge_tts
        try:
            status, exported = self.request("/api/podcast/export", "POST", {
                "title": "پادکست فتوسنتز",
                "source_title": "notes",
                "lines": data["lines"],
                "speakers": data["speakers"],
            })
            self.assertEqual(status, 200)
            out_path = Path(exported["path"])
            self.assertTrue(out_path.exists())
            self.assertEqual(out_path.suffix.lower(), ".mp3")
            self.assertIn("پادکست‌ها", out_path.parts)
            self.assertEqual(out_path.read_bytes(), b"MP3:1:MP3:2:")
            self.assertEqual(exported["lines"], 2)
            self.assertEqual(len(tts_calls), 2)
            self.assertEqual(tts_calls[0][0], data["lines"][0]["text"])
            self.assertNotIn(data["speakers"]["A"]["name"], tts_calls[0][0])
            self.assertEqual(tts_calls[1][0], data["lines"][1]["text"])
            self.assertEqual(tts_calls[0][1], data["speakers"]["A"]["voice"])
            self.assertEqual(tts_calls[1][1], data["speakers"]["B"]["voice"])
            status, listing = self.request("/api/output-files")
            self.assertEqual(status, 200)
            matches = [f for f in listing["files"] if f["path"] == str(out_path)]
            self.assertEqual(len(matches), 1)
            self.assertEqual(matches[0]["category"], "podcast")
        finally:
            app_mod.synthesize_edge_tts = original_tts

    def test_notes_crud_search_and_clear(self):
        status, data = self.request("/api/notes", "POST", {
            "title": "یادداشت فصل اول", "content": "فتوسنتز در کلروپلاست انجام می‌شود.",
            "tags": "زیست، فصل اول", "source_title": "زیست‌شناسی",
        })
        self.assertEqual(status, 200)
        note = data["note"]
        self.assertEqual(note["title"], "یادداشت فصل اول")
        status, data = self.request("/api/notes")
        self.assertEqual(status, 200)
        self.assertEqual(len(data["notes"]), 1)
        self.assertEqual(self.request("/api/data/stats")[1]["stats"]["notes"], 1)
        status, data = self.request("/api/notes", "POST", {
            "id": note["id"], "title": "یادداشت ویرایش‌شده", "content": "متن جدید درباره mitosis",
            "tags": "زیست، میتوز", "source_title": "زیست‌شناسی",
        })
        self.assertEqual(status, 200)
        self.assertEqual(data["note"]["title"], "یادداشت ویرایش‌شده")
        status, data = self.request("/api/notes?q=mitosis")
        self.assertEqual(len(data["notes"]), 1)
        status, data = self.request("/api/notes?q=zzzznotfound")
        self.assertEqual(len(data["notes"]), 0)
        status, data = self.request(f"/api/notes/{note['id']}", "DELETE")
        self.assertEqual(status, 200)
        self.assertTrue(data["removed"])
        self.assertEqual(self.request("/api/notes")[1]["notes"], [])

    def test_output_files_list_and_delete(self):
        status, data = self.request("/api/export", "POST", {
            "title": "خروجی تست", "markdown": "# عنوان\n\nمتن خروجی تست",
            "format": "html", "category": "summary", "source_title": "منبع تست",
        })
        self.assertEqual(status, 200)
        exported_path = Path(data["path"])
        self.assertTrue(exported_path.exists())
        status, listing = self.request("/api/output-files")
        self.assertEqual(status, 200)
        self.assertTrue(Path(listing["base"]).exists())
        match = [f for f in listing["files"] if f["path"] == str(exported_path)]
        self.assertEqual(len(match), 1)
        self.assertEqual(match[0]["ext"], "html")
        self.assertIn("خلاصه‌ها", match[0]["rel_path"])
        self.assertEqual(match[0]["category"], "summary")
        self.assertGreater(match[0]["size"], 0)
        status, removed = self.request("/api/output-files", "DELETE", {"path": str(exported_path)})
        self.assertEqual(status, 200)
        self.assertTrue(removed["removed"])
        self.assertFalse(exported_path.exists())
        self.assertFalse(exported_path.parent.exists())
        status, listing = self.request("/api/output-files")
        self.assertFalse(any(f["path"] == str(exported_path) for f in listing["files"]))
        status, err = self.request("/api/output-files", "DELETE", {"path": str(Path(self._tmp.name) / "outside.txt")})
        self.assertEqual(status, 400)
        self.assertIn("خارج از پوشه خروجی", err["error"])

    def test_output_delete_removes_parent_folder_after_last_file(self):
        payload = {
            "title": "دو خروجی", "markdown": "# عنوان\n\nمتن", "category": "translation",
            "source_title": "منبع مشترک",
        }
        first = self.request("/api/export", "POST", {**payload, "format": "html"})
        second = self.request("/api/export", "POST", {**payload, "format": "docx"})
        self.assertEqual(first[0], 200)
        self.assertEqual(second[0], 200)
        p1, p2 = Path(first[1]["path"]), Path(second[1]["path"])
        folder = p1.parent
        self.assertEqual(folder, p2.parent)
        self.assertTrue(folder.exists())
        status, d1 = self.request("/api/output-files", "DELETE", {"path": str(p1)})
        self.assertEqual(status, 200)
        self.assertTrue(d1["removed"])
        self.assertTrue(folder.exists())
        status, d2 = self.request("/api/output-files", "DELETE", {"path": str(p2)})
        self.assertEqual(status, 200)
        self.assertTrue(d2["removed"])
        self.assertGreaterEqual(d2.get("removed_folders", 0), 1)
        self.assertFalse(folder.exists())

    def test_translate_and_study_guide_generation(self):
        import backend.app as app_mod
        content = base64.b64encode("متن نمونه برای ترجمه و کمک آموزشی".encode("utf-8")).decode("ascii")
        status, data = self.request("/api/sources/upload", "POST", {"filename": "demo.txt", "content_base64": content})
        self.assertEqual(status, 200)
        sid = data["source"]["id"]
        captured = {}

        class FakeClient:
            def generate_content(self, contents, **kwargs):
                captured["prompt"] = contents[0]["parts"][0]["text"]
                return "# خروجی آزمایشی\n\nمتن پاسخ"

        original = app_mod._client_from_config
        app_mod._client_from_config = lambda *a, **k: FakeClient()
        try:
            status, data = self.request("/api/generate", "POST", {
                "action": "translate", "source_ids": [sid], "target_language": "en",
            })
            self.assertEqual(status, 200)
            self.assertEqual(data["category"], "translation")
            self.assertIn("انگلیسی", data["title"])
            self.assertEqual(data["source_title"], "demo")
            self.assertIn("خروجی آزمایشی", data["content"])
            self.assertIn("انگلیسی", captured["prompt"])

            # Default translation language is Persian.
            status, data = self.request("/api/generate", "POST", {
                "action": "translate", "source_ids": [sid],
            })
            self.assertEqual(status, 200)
            self.assertIn("فارسی", data["title"])
            self.assertIn("فارسی", captured["prompt"])

            status, data = self.request("/api/generate", "POST", {
                "action": "study_guide", "source_ids": [sid], "instruction": "ساده باشد",
            })
            self.assertEqual(status, 200)
            self.assertEqual(data["category"], "study_guide")
            self.assertIn("کمک آموزشی", data["title"])
            self.assertEqual(data["source_title"], "demo")
            self.assertIn("ساده باشد", captured["prompt"])
            self.assertIn("history_id", data)

            status, hist = self.request("/api/studio-results?kind=translation")
            self.assertEqual(status, 200)
            self.assertEqual(len(hist["results"]), 2)
            self.assertEqual(hist["results"][0]["category"], "translation")
            self.assertIn("language", hist["results"][0])
            self.assertNotIn("markdown", hist["results"][0])
            detail_id = hist["results"][0]["id"]
            status, detail = self.request(f"/api/studio-results/{detail_id}")
            self.assertEqual(status, 200)
            self.assertIn("خروجی آزمایشی", detail["result"]["markdown"])
            self.assertEqual(detail["result"]["source_title"], "demo")
            status, sg_hist = self.request("/api/studio-results?kind=study_guide")
            self.assertEqual(len(sg_hist["results"]), 1)
            status, deleted = self.request(f"/api/studio-results/{detail_id}", "DELETE")
            self.assertEqual(status, 200)
            self.assertTrue(deleted["removed"])
            status, hist_after = self.request("/api/studio-results?kind=translation")
            self.assertEqual(len(hist_after["results"]), 1)
        finally:
            app_mod._client_from_config = original

    def test_open_folder_routes_to_export_folder(self):
        import backend.app as app_mod
        status, data = self.request("/api/export", "POST", {
            "title": "خلاصه", "markdown": "# سلام", "format": "html",
            "category": "summary", "source_title": "My Source",
        })
        self.assertEqual(status, 200)
        saved = Path(data["path"])
        calls = []
        original = app_mod._open_folder_in_explorer
        app_mod._open_folder_in_explorer = lambda target, select_file=False: calls.append(Path(target))
        try:
            status, resp = self.request("/api/open-folder", "POST", {"file": str(saved)})
            self.assertEqual(status, 200)
            self.assertEqual(calls[0].resolve(), saved.parent.resolve())
            self.assertEqual(Path(resp["path"]).resolve(), saved.parent.resolve())

            status, _ = self.request("/api/open-folder", "POST", {
                "folder": "quiz", "source_title": "My Source",
            })
            self.assertEqual(status, 200)
            self.assertEqual(calls[1].resolve(),
                             (Path(self._tmp.name) / "outputs" / "آزمون‌ها" / "My Source").resolve())

            status, _ = self.request("/api/open-folder", "POST", {"folder": ""})
            self.assertEqual(status, 200)
            self.assertEqual(calls[2].resolve(), (Path(self._tmp.name) / "outputs").resolve())
        finally:
            app_mod._open_folder_in_explorer = original

    def test_pdf_and_cards_pdf_export(self):
        from backend.exporter import _find_pdf_browser
        out_dir = Path(self._tmp.name) / "pdf-out"
        out_dir.mkdir()
        md = "# خلاصه درس\n\nگیاهان با استفاده از نور خورشید انرژی می‌سازند.\n\n- نکته اول\n- نکته دوم"
        if _find_pdf_browser():
            pdf = export_markdown(md, "خلاصه فارسی", "pdf", out_dir)
            self.assertTrue(pdf.exists())
            self.assertGreater(pdf.stat().st_size, 1000)
            with pdf.open("rb") as fh:
                self.assertTrue(fh.read(5).startswith(b"%PDF"))
        mpptx = export_markdown(md, "خلاصه فارسی", "pptx", out_dir)
        self.assertTrue(mpptx.exists())
        self.assertEqual(mpptx.suffix, ".pptx")
        self.assertGreater(mpptx.stat().st_size, 1000)
        cards = [{"front": "پرسش اول", "back": "پاسخ اول", "tags": "تگ"}]
        cdocx = export_cards(cards, "docx", out_dir, deck_name="فلش‌کارت تست")
        self.assertTrue(cdocx.exists())
        self.assertGreater(cdocx.stat().st_size, 1000)
        cpptx = export_cards(cards, "pptx", out_dir, deck_name="فلش‌کارت تست")
        self.assertTrue(cpptx.exists())
        self.assertEqual(cpptx.suffix, ".pptx")
        self.assertGreater(cpptx.stat().st_size, 1000)
        with self.assertRaises(ExportError):
            export_cards(cards, "md", out_dir, deck_name="فلش‌کارت تست")
        if _find_pdf_browser():
            cpdf = export_cards(cards, "pdf", out_dir, deck_name="فلش‌کارت تست")
            self.assertTrue(cpdf.exists())
            self.assertGreater(cpdf.stat().st_size, 1000)

    def test_weekly_chart_order_saturday_to_friday(self):
        status, data = self.request("/api/dashboard")
        self.assertEqual(status, 200)
        weekly = data["dashboard"]["weekly"]
        self.assertEqual(len(weekly), 7)
        weekdays = [datetime.fromisoformat(d["date"]).weekday() for d in weekly]
        self.assertEqual(weekdays, [5, 6, 0, 1, 2, 3, 4])

    def test_plan_and_reminder_settings(self):
        status, data = self.request("/api/plan")
        self.assertEqual(status, 200)
        plan = data["plan"]
        self.assertEqual(len(plan["days"]), 7)
        self.assertEqual(plan["today"]["due"], 0)
        self.assertEqual(plan["today"]["goal_cards"], 20)
        self.assertFalse(plan["reminder"]["enabled"])

        c1 = self.server.db.add_card("امروز", "۱")
        c2 = self.server.db.add_card("آینده", "۲")
        future = (datetime.now(timezone.utc) + timedelta(days=2)).replace(microsecond=0).isoformat()
        self.server.db.update_card(c2["id"], {"due_at": future})
        c3 = self.server.db.add_card("عقب‌افتاده", "۳")
        past = (datetime.now(timezone.utc) - timedelta(days=1)).replace(microsecond=0).isoformat()
        self.server.db.update_card(c3["id"], {"due_at": past})

        plan = self.request("/api/plan")[1]["plan"]
        self.assertEqual(len(plan["days"]), 7)
        weekdays = [datetime.fromisoformat(d["date"]).weekday() for d in plan["days"]]
        self.assertEqual(weekdays, [5, 6, 0, 1, 2, 3, 4])  # Saturday .. Friday
        self.assertEqual(sum(1 for d in plan["days"] if d.get("is_today")), 1)
        self.assertEqual(plan["today"]["due"], 2)
        self.assertEqual(plan["today"]["overdue"], 1)
        self.assertGreaterEqual(plan["week_due"], 2)
        if future[:10] >= plan["week_start"] and future[:10] <= plan["days"][-1]["date"]:
            self.assertGreaterEqual(plan["week_due"], 3)

        status, _ = self.request(f"/api/cards/{c1['id']}/review", "POST", {"rating": "good"})
        self.assertEqual(status, 200)
        plan = self.request("/api/plan")[1]["plan"]
        self.assertEqual(plan["today"]["reviewed"], 1)
        self.assertGreater(plan["today"]["percent"], 0)

        status, data = self.request("/api/settings", "POST", {
            "reminder_enabled": True, "reminder_time": "21:30",
            "plan_daily_cards": 15, "plan_daily_minutes": 45,
        })
        self.assertEqual(status, 200)
        self.assertTrue(data["settings"]["reminder_enabled"])
        self.assertEqual(data["settings"]["reminder_time"], "21:30")
        self.assertEqual(data["settings"]["plan_daily_cards"], 15)
        self.assertEqual(data["settings"]["plan_daily_minutes"], 45)

        plan = self.request("/api/plan")[1]["plan"]
        self.assertTrue(plan["reminder"]["enabled"])
        self.assertEqual(plan["reminder"]["time"], "21:30")
        self.assertEqual(plan["today"]["goal_cards"], 15)
        self.assertEqual(plan["today"]["goal_minutes"], 45)

        # Reminder shown-date is persisted in settings (not browser localStorage).
        today_iso = plan["today"]["date"]
        status, data = self.request("/api/settings", "POST", {"reminder_shown_date": today_iso})
        self.assertEqual(status, 200)
        self.assertEqual(data["settings"]["reminder_shown_date"], today_iso)
        self.assertEqual(self.request("/api/plan")[1]["plan"]["reminder"]["shown_date"], today_iso)
        status, _ = self.request("/api/settings", "POST", {"reminder_shown_date": "bad-date"})
        self.assertEqual(status, 400)

        status, _ = self.request("/api/settings", "POST", {"reminder_time": "25:99"})
        self.assertEqual(status, 400)
        status, data = self.request("/api/settings/reset", "POST", {})
        self.assertEqual(status, 200)
        self.assertFalse(data["settings"]["reminder_enabled"])
        self.assertEqual(data["settings"]["reminder_time"], "20:00")
        self.assertEqual(data["settings"]["reminder_shown_date"], "")
        self.assertEqual(data["settings"]["plan_daily_cards"], 20)
        self.assertEqual(data["settings"]["plan_daily_minutes"], 30)

    def test_iran_time_day_boundaries(self):
        from datetime import time as dtime
        from backend.app import _build_dashboard, _build_plan
        from backend.timeutil import IRAN_TZ, today_iran
        today = today_iran()
        plan_res = self.request("/api/plan")[1]["plan"]
        self.assertEqual(plan_res["today"]["date"], today.isoformat())
        db = self.server.db
        card = db.add_card("کارت مرز روز", "پاسخ")
        early_today = datetime.combine(today, dtime(0, 15)).replace(tzinfo=IRAN_TZ)
        late_yesterday = early_today - timedelta(minutes=30)
        db.record_review(card["id"], "good", when=early_today.astimezone(timezone.utc).replace(microsecond=0).isoformat())
        db.record_review(card["id"], "good", when=late_yesterday.astimezone(timezone.utc).replace(microsecond=0).isoformat())
        plan = _build_plan(db)
        self.assertEqual(plan["today"]["reviewed"], 1)
        today_cell = next(d for d in plan["days"] if d["date"] == today.isoformat())
        self.assertEqual(today_cell["reviewed"], 1)
        dash = _build_dashboard(db)
        self.assertEqual(dash["reviewed_today"], 1)

    def test_error_log_written(self):
        from backend.app import _log_error
        _log_error("unit test", ValueError("boom-log-test"))
        log_path = Path(self._tmp.name) / "logs" / "lecat.log"
        self.assertTrue(log_path.exists())
        self.assertIn("boom-log-test", log_path.read_text(encoding="utf-8"))

    def test_session_rename_search_and_summarize(self):
        import backend.app as app_mod
        session = self.server.db.create_session("عنوان اول")
        sid = session["id"]
        status, data = self.request(f"/api/sessions/{sid}/rename", "POST", {"title": "  عنوان   تازه  "})
        self.assertEqual(status, 200)
        self.assertEqual(data["session"]["title"], "عنوان تازه")
        status, _ = self.request(f"/api/sessions/{sid}/rename", "POST", {"title": "   "})
        self.assertEqual(status, 400)
        status, _ = self.request("/api/sessions/99999/rename", "POST", {"title": "x"})
        self.assertEqual(status, 404)

        # Too short to summarize.
        status, data = self.request(f"/api/sessions/{sid}/summarize", "POST", {})
        self.assertEqual(status, 400)
        for i in range(6):
            role = "user" if i % 2 == 0 else "assistant"
            self.server.db.add_message(sid, role, f"پیام شماره {i} درباره فتوسنتز")

        class FakeClient:
            def generate_content(self, *args, **kwargs):
                return "- فتوسنتز موضوع اصلی بود\n- نتیجه: مرور شود"

        original = app_mod._client_from_config
        app_mod._client_from_config = lambda *a, **k: FakeClient()
        try:
            status, data = self.request(f"/api/sessions/{sid}/summarize", "POST", {})
        finally:
            app_mod._client_from_config = original
        self.assertEqual(status, 200)
        self.assertIn("فتوسنتز", data["summary"])
        self.assertEqual(data["summary_count"], 6)
        session_after = self.request(f"/api/sessions/{sid}")[1]["session"]
        self.assertEqual(session_after["summary_count"], 6)
        self.assertIn("فتوسنتز", session_after["summary"])
        listed = self.request("/api/sessions")[1]["sessions"]
        self.assertTrue(any(s["id"] == sid and s["title"] == "عنوان تازه" for s in listed))

    def test_provider_switching_keeps_per_provider_settings(self):
        status, data = self.request("/api/settings")
        self.assertEqual(data["settings"]["provider"], "gemini")
        status, data = self.request("/api/settings", "POST", {
            "api_key": "AIzaGemKey1234", "model": "gemini-2.5-pro",
        })
        self.assertEqual(status, 200)
        self.assertEqual(data["settings"]["model"], "gemini-2.5-pro")

        status, data = self.request("/api/settings", "POST", {"provider": "openai"})
        self.assertEqual(status, 200)
        self.assertEqual(data["settings"]["provider"], "openai")
        self.assertFalse(data["settings"]["has_key"])
        self.assertTrue(data["settings"]["needs_key"])
        self.assertEqual(data["settings"]["model"], "gpt-4o-mini")
        self.assertEqual(self.request("/api/settings/reveal-key")[1]["api_key"], "")

        status, data = self.request("/api/settings", "POST", {"api_key": "sk-openai-test"})
        self.assertTrue(data["settings"]["has_key"])
        self.assertEqual(self.request("/api/settings/reveal-key")[1]["api_key"], "sk-openai-test")

        status, data = self.request("/api/settings", "POST", {"provider": "ollama"})
        self.assertEqual(data["settings"]["provider"], "ollama")
        self.assertFalse(data["settings"]["needs_key"])
        self.assertEqual(data["settings"]["model"], "")

        status, data = self.request("/api/settings", "POST", {"provider": "gemini"})
        self.assertEqual(data["settings"]["provider"], "gemini")
        self.assertTrue(data["settings"]["has_key"])
        self.assertEqual(data["settings"]["model"], "gemini-2.5-pro")
        self.assertEqual(self.request("/api/settings/reveal-key")[1]["api_key"], "AIzaGemKey1234")

        status, data = self.request("/api/settings/reset", "POST", {})
        self.assertEqual(data["settings"]["provider"], "gemini")
        self.assertFalse(data["settings"]["has_key"])

    def test_ollama_dynamic_local_models_and_chat(self):
        import socket
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        state = {"tags": ["gemma4:e4b-it-qat", "gemma4:cloud"], "v1_ok": False, "chat": []}

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _send(self, code, obj):
                raw = json.dumps(obj).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                if self.path == "/v1/models":
                    if not state["v1_ok"]:
                        self._send(404, {"error": "not found"})
                        return
                    self._send(200, {"object": "list", "data": [{"id": n} for n in state["tags"]]})
                    return
                if self.path == "/api/tags":
                    self._send(200, {"models": [{"name": n} for n in state["tags"]]})
                    return
                self._send(404, {"error": "not found"})

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
                if self.path == "/v1/chat/completions":
                    state["chat"].append({"path": self.path, "body": body, "auth": self.headers.get("Authorization")})
                    self._send(200, {"choices": [{"message": {"role": "assistant", "content": "پاسخ محلی"}}]})
                    return
                self._send(404, {"error": "not found"})

        fake = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=fake.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{fake.server_address[1]}/v1"
        try:
            status, data = self.request("/api/settings", "POST", {
                "provider": "ollama", "base_url": base, "model": "old-missing-model",
            })
            self.assertEqual(status, 200)
            self.assertFalse(data["settings"]["needs_key"])

            # /v1/models errors -> fallback to /api/tags; :cloud models filtered out.
            status, data = self.request("/api/settings/models", "POST", {"provider": "ollama", "base_url": base})
            self.assertEqual(status, 200)
            self.assertEqual([m["id"] for m in data["models"]], ["gemma4:e4b-it-qat"])
            self.assertEqual(data["suggested_model"], "gemma4:e4b-it-qat")
            cfg = load_config()
            self.assertEqual(cfg["model"], "gemma4:e4b-it-qat")
            self.assertEqual(cfg["provider_models"]["ollama"]["model"], "gemma4:e4b-it-qat")
            self.assertEqual(cfg["available_models"], ["gemma4:e4b-it-qat"])

            # Chat goes to /v1/chat/completions with the selected local model and no API key.
            status, data = self.request("/api/settings/test", "POST", {"provider": "ollama", "base_url": base})
            self.assertEqual(status, 200)
            self.assertEqual(state["chat"][-1]["path"], "/v1/chat/completions")
            self.assertEqual(state["chat"][-1]["body"]["model"], "gemma4:e4b-it-qat")
            self.assertIsNone(state["chat"][-1]["auth"])

            # Newly installed local model appears after refresh; /v1/models success path works.
            state["v1_ok"] = True
            state["tags"] = ["gemma4:e4b-it-qat", "gemma4:cloud", "qwen3:8b"]
            status, data = self.request("/api/settings/models", "POST", {"provider": "ollama", "base_url": base})
            self.assertEqual(status, 200)
            self.assertEqual([m["id"] for m in data["models"]], ["gemma4:e4b-it-qat", "qwen3:8b"])
            self.assertEqual(data["suggested_model"], "gemma4:e4b-it-qat")

            # If the saved model was removed, the first local model is chosen and persisted.
            state["tags"] = ["qwen3:8b", "gemma4:cloud"]
            status, data = self.request("/api/settings/models", "POST", {"provider": "ollama", "base_url": base})
            self.assertEqual(status, 200)
            self.assertEqual([m["id"] for m in data["models"]], ["qwen3:8b"])
            self.assertEqual(data["suggested_model"], "qwen3:8b")
            cfg = load_config()
            self.assertEqual(cfg["model"], "qwen3:8b")
            self.assertEqual(cfg["provider_models"]["ollama"]["model"], "qwen3:8b")

            # Local 127.0.0.1 calls bypass even an explicitly configured proxy.
            client = OpenAICompatClient("ollama", "", "gemma4:e4b-it-qat",
                                        proxy="http://127.0.0.1:9", base_url=base)
            state["chat"].clear()
            reply = client.generate_content([{"role": "user", "parts": [{"text": "سلام"}]}])
            self.assertEqual(reply, "پاسخ محلی")
            self.assertEqual(state["chat"][0]["path"], "/v1/chat/completions")
            self.assertEqual(state["chat"][0]["body"]["model"], "gemma4:e4b-it-qat")
            self.assertIsNone(state["chat"][0]["auth"])

            # Unreachable server -> clear Persian message.
            sock = socket.socket()
            sock.bind(("127.0.0.1", 0))
            closed_port = sock.getsockname()[1]
            sock.close()
            status, err = self.request("/api/settings/models", "POST", {
                "provider": "ollama", "base_url": f"http://127.0.0.1:{closed_port}/v1",
            })
            self.assertIn(status, (400, 500, 502))
            self.assertIn("Ollama در حال اجرا نیست؛ برنامه Ollama را باز کن.", err.get("error", ""))
        finally:
            fake.shutdown()
            fake.server_close()

    def test_user_name_and_last_seen_version_settings(self):
        status, data = self.request("/api/settings")
        self.assertEqual(status, 200)
        self.assertEqual(data["settings"]["user_name"], "")
        self.assertEqual(data["settings"]["last_seen_version"], "")
        status, data = self.request("/api/settings", "POST", {
            "user_name": "  مبین   رضایی ", "welcome_ack": True, "last_seen_version": "1.1.0",
        })
        self.assertEqual(status, 200)
        self.assertEqual(data["settings"]["user_name"], "مبین رضایی")
        self.assertEqual(data["settings"]["last_seen_version"], "1.1.0")
        cfg = load_config()
        self.assertEqual(cfg["user_name"], "مبین رضایی")
        self.assertEqual(cfg["last_seen_version"], "1.1.0")
        status, data = self.request("/api/settings", "POST", {"user_name": ""})
        self.assertEqual(status, 200)
        self.assertEqual(data["settings"]["user_name"], "")
        status, data = self.request("/api/settings/reset", "POST", {})
        self.assertEqual(status, 200)
        self.assertEqual(data["settings"]["user_name"], "")
        self.assertEqual(data["settings"]["last_seen_version"], "")

    def test_requesty_provider_settings(self):
        status, data = self.request("/api/settings", "POST", {"provider": "requesty"})
        self.assertEqual(status, 200)
        s = data["settings"]
        self.assertEqual(s["provider"], "requesty")
        self.assertEqual(s["provider_label"], "Requesty")
        self.assertEqual(s["model"], "google/gemma-4-31b-it")
        self.assertFalse(s["has_key"])
        status, data = self.request("/api/settings", "POST", {"api_key": "rqsty-sk-freekey123"})
        self.assertEqual(status, 200)
        self.assertTrue(data["settings"]["has_key"])
        self.assertEqual(self.request("/api/settings/reveal-key")[1]["api_key"], "rqsty-sk-freekey123")
        # Switching away and back keeps the Requesty key separate from other providers.
        self.request("/api/settings", "POST", {"provider": "groq"})
        self.request("/api/settings", "POST", {"api_key": "gsk_other"})
        status, data = self.request("/api/settings", "POST", {"provider": "requesty"})
        self.assertEqual(status, 200)
        self.assertEqual(data["settings"]["provider"], "requesty")
        self.assertEqual(data["settings"]["model"], "google/gemma-4-31b-it")
        self.assertEqual(self.request("/api/settings/reveal-key")[1]["api_key"], "rqsty-sk-freekey123")

    def test_tokenrouter_and_freepi_provider_settings(self):
        from backend.app import _make_client, _suggest_provider_model
        status, data = self.request("/api/settings", "POST", {"provider": "tokenrouter"})
        self.assertEqual(status, 200)
        s = data["settings"]
        self.assertEqual(s["provider"], "tokenrouter")
        self.assertEqual(s["provider_label"], "TokenRouter")
        self.assertEqual(s["model"], "deepseek/deepseek-v4.1-flash-1214-free")
        self.assertFalse(s["has_key"])
        status, data = self.request("/api/settings", "POST", {"api_key": "sk-tokenrouter-test"})
        self.assertEqual(status, 200)
        self.assertTrue(data["settings"]["has_key"])
        self.assertEqual(self.request("/api/settings/reveal-key")[1]["api_key"], "sk-tokenrouter-test")
        client = _make_client("tokenrouter", "sk-tokenrouter-test", "deepseek/deepseek-v4.1-flash-1214-free")
        self.assertEqual(client.base_url, "https://api.tokenrouter.com/v1")

        status, data = self.request("/api/settings", "POST", {"provider": "freepi"})
        self.assertEqual(status, 200)
        s = data["settings"]
        self.assertEqual(s["provider"], "freepi")
        self.assertEqual(s["provider_label"], "Freepi")
        self.assertEqual(s["model"], "deepseek-v4.1-flash")
        self.assertFalse(s["has_key"])
        status, data = self.request("/api/settings", "POST", {"api_key": "fp-test-key-123"})
        self.assertEqual(status, 200)
        self.assertTrue(data["settings"]["has_key"])
        self.assertEqual(self.request("/api/settings/reveal-key")[1]["api_key"], "fp-test-key-123")
        client2 = _make_client("freepi", "fp-test-key-123", "deepseek-v4.1-flash")
        self.assertEqual(client2.base_url, "https://inference.freepi.ai/v1")

        status, data = self.request("/api/settings", "POST", {"provider": "tokenrouter"})
        self.assertEqual(status, 200)
        self.assertEqual(data["settings"]["model"], "deepseek/deepseek-v4.1-flash-1214-free")
        self.assertTrue(data["settings"]["has_key"])
        self.assertEqual(self.request("/api/settings/reveal-key")[1]["api_key"], "sk-tokenrouter-test")
        self.assertEqual(
            _suggest_provider_model("tokenrouter", ["a/paid-model", "deepseek/deepseek-v4.1-flash-1214-free"]),
            "deepseek/deepseek-v4.1-flash-1214-free",
        )
        self.assertEqual(
            _suggest_provider_model("freepi", ["deepseek-v4.1-flash"]),
            "deepseek-v4.1-flash",
        )

    def test_megaseek_provider_settings(self):
        from backend.app import _make_client, _suggest_provider_model, _key_probe_order
        status, data = self.request("/api/settings", "POST", {"provider": "megaseek"})
        self.assertEqual(status, 200)
        s = data["settings"]
        self.assertEqual(s["provider"], "megaseek")
        self.assertEqual(s["provider_label"], "MegaSeek")
        self.assertEqual(s["model"], "deepseek-v4.1-flash")
        self.assertFalse(s["has_key"])
        status, data = self.request("/api/settings", "POST", {"api_key": "msk-testkey123"})
        self.assertEqual(status, 200)
        self.assertTrue(data["settings"]["has_key"])
        self.assertEqual(self.request("/api/settings/reveal-key")[1]["api_key"], "msk-testkey123")
        client = _make_client("megaseek", "msk-testkey123", "deepseek-v4.1-flash")
        self.assertEqual(client.base_url, "https://api.megaseek.dev/v1")
        self.assertEqual(client.model, "deepseek-v4.1-flash")
        headers = client._headers()
        self.assertIn("User-Agent", headers)
        self.assertIn("Mozilla/5.0", headers["User-Agent"])
        self.assertEqual(_key_probe_order("msk-testkey123")[0], "megaseek")
        self.assertEqual(_suggest_provider_model("megaseek", ["other-model", "deepseek-v4.1-flash"]), "deepseek-v4.1-flash")

    def test_tts_settings_and_endpoint(self):
        status, data = self.request("/api/settings")
        self.assertEqual(data["settings"]["tts_engine"], "edge")
        self.assertEqual(data["settings"]["tts_voices"]["edge"], "fa-IR-DilaraNeural")
        self.assertEqual(data["settings"]["tts_voices"]["tinyava"], "parisa")
        # tiny-ava cannot be selected before its model is downloaded.
        status, data = self.request("/api/settings", "POST", {"tts_engine": "tinyava"})
        self.assertEqual(status, 400)
        self.assertIn("tiny-ava", data["error"])
        # Per-engine voice choices are remembered.
        status, data = self.request("/api/settings", "POST", {
            "tts_voices": {"edge": "fa-IR-FaridNeural", "tinyava": "mana", "ai": "Puck"},
        })
        self.assertEqual(status, 200)
        self.assertEqual(data["settings"]["tts_voices"]["edge"], "fa-IR-FaridNeural")
        self.assertEqual(data["settings"]["tts_voices"]["tinyava"], "mana")
        self.assertEqual(data["settings"]["tts_voices"]["ai"], "Puck")
        # Legacy engine names are migrated: gemini -> ai, system/unknown -> edge.
        status, data = self.request("/api/settings", "POST", {"tts_engine": "gemini"})
        self.assertEqual(status, 200)
        self.assertEqual(data["settings"]["tts_engine"], "ai")
        status, data = self.request("/api/settings", "POST", {"tts_engine": "unknown"})
        self.assertEqual(data["settings"]["tts_engine"], "edge")
        status, data = self.request("/api/settings", "POST", {"tts_engine": "system"})
        self.assertEqual(data["settings"]["tts_engine"], "edge")
        # Empty text, unknown engine and server-side tiny-ava are rejected.
        status, data = self.request("/api/tts", "POST", {"text": "", "engine": "edge"})
        self.assertEqual(status, 400)
        status, data = self.request("/api/tts", "POST", {"text": "سلام", "engine": "nope"})
        self.assertEqual(status, 400)
        status, data = self.request("/api/tts", "POST", {"text": "سلام", "engine": "tinyava"})
        self.assertEqual(status, 400)
        status, data = self.request("/api/settings/reset", "POST", {})
        self.assertEqual(data["settings"]["tts_engine"], "edge")
        self.assertEqual(data["settings"]["tts_voices"]["edge"], "fa-IR-DilaraNeural")

    def test_tts_endpoint_edge_and_ai(self):
        import backend.app as app_mod
        original_edge = app_mod.synthesize_edge_tts
        original_ai = app_mod.synthesize_ai_tts
        calls = []

        def fake_edge(text, *, voice="", proxy=""):
            calls.append(("edge", text, voice))
            return {"audio": b"ID3-fake-mp3", "mime": "audio/mpeg", "cached": False,
                    "truncated": False, "chars": len(text), "voice": voice}

        def fake_ai(cfg, text, *, voice="", model=""):
            calls.append(("ai", text, voice))
            return {"audio": b"RIFF-fake-wav", "mime": "audio/wav", "cached": True,
                    "truncated": True, "chars": 12, "voice": voice or "Kore"}

        try:
            app_mod.synthesize_edge_tts = fake_edge
            app_mod.synthesize_ai_tts = fake_ai
            status, data = self.request("/api/tts", "POST", {"text": "سلام دنیا"})
            self.assertEqual(status, 200)
            self.assertEqual(data["engine"], "edge")
            self.assertEqual(data["mime"], "audio/mpeg")
            self.assertEqual(base64.b64decode(data["audio_base64"]), b"ID3-fake-mp3")
            self.assertEqual(calls[-1], ("edge", "سلام دنیا", "fa-IR-DilaraNeural"))
            self.request("/api/settings", "POST", {"tts_voices": {"edge": "fa-IR-FaridNeural"}})
            status, data = self.request("/api/tts", "POST", {"text": "سلام", "engine": "edge"})
            self.assertEqual(status, 200)
            self.assertEqual(calls[-1][2], "fa-IR-FaridNeural")
            status, data = self.request("/api/tts", "POST", {"text": "سلام", "engine": "ai", "voice": "Puck"})
            self.assertEqual(status, 200)
            self.assertEqual(data["engine"], "ai")
            self.assertEqual(data["mime"], "audio/wav")
            self.assertTrue(data["cached"])
            self.assertTrue(data["truncated"])
            self.assertEqual(calls[-1], ("ai", "سلام", "Puck"))
        finally:
            app_mod.synthesize_edge_tts = original_edge
            app_mod.synthesize_ai_tts = original_ai

    def test_tts_status_endpoint(self):
        import backend.app as app_mod
        original_list = app_mod.list_edge_voices
        original_detect = app_mod.detect_ai_tts
        try:
            app_mod.list_edge_voices = lambda proxy="": [
                {"id": "fa-IR-DilaraNeural", "label": "دلارا (زن، فارسی)"},
                {"id": "fa-IR-FaridNeural", "label": "فرید (مرد، فارسی)"},
            ]
            app_mod.detect_ai_tts = lambda cfg: {
                "available": False, "provider": "gemini", "provider_label": "Gemini",
                "engine_label": "Gemini", "models": [], "model": "", "voices": [],
                "voice": "", "reason": "بدون مدل صوتی",
            }
            status, data = self.request("/api/tts/status")
            self.assertEqual(status, 200)
            self.assertTrue(data["engines"]["edge"]["available"])
            self.assertEqual([v["id"] for v in data["engines"]["edge"]["voices"]],
                             ["fa-IR-DilaraNeural", "fa-IR-FaridNeural"])
            self.assertFalse(data["engines"]["tinyava"]["available"])
            self.assertEqual([v["id"] for v in data["engines"]["tinyava"]["voices"]],
                             ["parisa", "mana", "en_f2"])
            self.assertFalse(data["engines"]["ai"]["available"])
            self.assertFalse(data["tinyava"]["installed"])
            app_mod.detect_ai_tts = lambda cfg: {
                "available": True, "provider": "gemini", "provider_label": "Gemini",
                "engine_label": "Gemini", "models": ["gemini-2.5-flash-preview-tts"],
                "model": "gemini-2.5-flash-preview-tts",
                "voices": [{"id": "Kore", "label": "Kore"}], "voice": "Kore", "reason": "",
            }
            status, data = self.request("/api/tts/status")
            self.assertTrue(data["engines"]["ai"]["available"])
            self.assertEqual(data["engines"]["ai"]["voices"][0]["id"], "Kore")
            self.assertEqual(data["engines"]["ai"]["provider_label"], "Gemini")
        finally:
            app_mod.list_edge_voices = original_list
            app_mod.detect_ai_tts = original_detect

    def test_tinyava_status_assets_and_delete(self):
        import backend.tinyava as tv
        original_files = tv.MODEL_FILES
        original_total = tv.TOTAL_BYTES
        folder = tv.model_dir()
        folder.mkdir(parents=True, exist_ok=True)
        files = []
        contents = {"a.onnx": b"onnx-payload", "b.tsv": b"word\tipa\n"}
        for name, payload in contents.items():
            (folder / name).write_bytes(payload)
            files.append({
                "name": name, "path": name, "size": len(payload),
                "sha256": hashlib.sha256(payload).hexdigest(), "mirrors": [],
            })
        manifest = {
            "version": tv.TINYAVA_VERSION, "complete": True,
            "files": {f["name"]: {"size": f["size"], "sha256": f["sha256"]} for f in files},
        }
        (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        try:
            tv.MODEL_FILES = files
            tv.TOTAL_BYTES = sum(f["size"] for f in files)
            status, data = self.request("/api/tts/tinyava/status")
            self.assertEqual(status, 200)
            self.assertTrue(data["tinyava"]["installed"])
            with urllib.request.urlopen(self.base + "/tinyava-assets/a.onnx", timeout=10) as resp:
                self.assertEqual(resp.read(), b"onnx-payload")
                self.assertIn("application/octet-stream", resp.headers.get("Content-Type", ""))
            with urllib.request.urlopen(self.base + "/tinyava-assets/b.tsv", timeout=10) as resp:
                self.assertEqual(resp.read(), b"word\tipa\n")
                self.assertIn("text/plain", resp.headers.get("Content-Type", ""))
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(self.base + "/tinyava-assets/manifest.json", timeout=10)
            self.assertEqual(ctx.exception.code, 404)
            status, data = self.request("/api/settings", "POST", {"tts_engine": "tinyava"})
            self.assertEqual(status, 200)
            self.assertEqual(data["settings"]["tts_engine"], "tinyava")
            status, data = self.request("/api/tts/tinyava/delete", "POST", {})
            self.assertEqual(status, 200)
            self.assertFalse(data["tinyava"]["installed"])
            self.assertFalse(folder.exists())
            status, data = self.request("/api/settings", "POST", {"tts_engine": "tinyava"})
            self.assertEqual(status, 400)
            with self.assertRaises(urllib.error.HTTPError) as ctx2:
                urllib.request.urlopen(self.base + "/tinyava-assets/a.onnx", timeout=10)
            self.assertEqual(ctx2.exception.code, 404)
        finally:
            tv.MODEL_FILES = original_files
            tv.TOTAL_BYTES = original_total

    def test_search_backup_restore(self):
        content = base64.b64encode("متن یکتا برای جستجو در منابع".encode("utf-8")).decode("ascii")
        status, src_data = self.request("/api/sources/upload", "POST", {"filename": "unique.md", "content_base64": content})
        self.assertEqual(status, 200)
        self.request("/api/cards", "POST", {"front": "SearchableCardQ", "back": "SearchableCardA"})
        session = self.server.db.create_session("SearchableSessionTitle")
        self.server.db.add_message(session["id"], "user", "پیام یکتا در گفتگو")

        status, data = self.request("/api/search?q=" + urllib.parse.quote("یکتا"))
        self.assertEqual(status, 200)
        self.assertGreaterEqual(len(data["results"]["sources"]), 1)
        self.assertGreaterEqual(len(data["results"]["sessions"]), 1)
        status, data = self.request("/api/search?q=SearchableCardQ")
        self.assertEqual(len(data["results"]["cards"]), 1)
        status, data = self.request("/api/search?q=a")
        self.assertEqual(data["total"], 0)

        # Backup includes DB, uploads, manifest and a sanitized config.
        with urllib.request.urlopen(self.base + "/api/backup", timeout=10) as resp:
            self.assertEqual(resp.status, 200)
            backup_bytes = resp.read()
        zf = zipfile.ZipFile(io.BytesIO(backup_bytes))
        names = set(zf.namelist())
        self.assertIn("lecat.db", names)
        self.assertIn("manifest.json", names)
        self.assertIn("config.json", names)
        backup_cfg = json.loads(zf.read("config.json").decode("utf-8"))
        self.assertEqual(backup_cfg["api_key"], "")
        self.assertTrue(any(n.startswith("uploads/") for n in names))

        # Wipe data then restore from the backup.
        self.request("/api/data/clear", "POST", {"sources": True, "cards": True, "sessions": True, "all": True})
        self.assertEqual(self.request("/api/data/stats")[1]["stats"], {"sources": 0, "cards": 0, "sessions": 0, "notes": 0})
        status, data = self.request("/api/backup/restore", "POST", {
            "filename": "backup.zip", "content_base64": base64.b64encode(backup_bytes).decode("ascii"),
        })
        self.assertEqual(status, 200)
        self.assertEqual(self.request("/api/data/stats")[1]["stats"], {"sources": 1, "cards": 1, "sessions": 1, "notes": 0})
        self.assertEqual(len(self.request("/api/sources")[1]["sources"]), 1)
        restored = self.request(f"/api/sources/{src_data['source']['id']}")[1]["source"]
        self.assertIn("یکتا", restored["pages"][0]["text"])

        # Invalid backup rejected cleanly.
        status, data = self.request("/api/backup/restore", "POST", {
            "filename": "bad.zip", "content_base64": base64.b64encode(b"not a zip").decode("ascii"),
        })
        self.assertEqual(status, 400)


class RetrievalTests(unittest.TestCase):
    def test_tokenize_persian_normalizes(self):
        tokens = tokenize("مي‌خواهم درباره‌ی ميتوکندري توضيح بدهي")
        self.assertIn("میتوکندری", tokens)
        self.assertNotIn("درباره", tokens)

    def test_small_source_sent_in_full(self):
        sources = [{
            "title": "جزوه",
            "pages": [
                {"page": 1, "text": "متن کوتاه صفحه اول", "status": "ok"},
                {"page": 2, "text": "متن کوتاه صفحه دوم", "status": "ok"},
            ],
        }]
        ctx, info = build_chat_context(sources, "سوال", max_chars=18000, full_source_threshold=16000)
        self.assertEqual(info["mode"], "full")
        self.assertIn("[صفحه/بخش 1]", ctx)
        self.assertIn("[صفحه/بخش 2]", ctx)

    def test_large_source_retrieves_relevant_page(self):
        filler = "توضیحات عمومی درباره موضوعات مختلف " * 300
        sources = [{
            "title": "کتاب بزرگ",
            "pages": [
                {"page": 1, "text": filler, "status": "ok"},
                {"page": 2, "text": filler + " میتوکندری نیروگاه سلول است و انرژی تولید می‌کند", "status": "ok"},
                {"page": 3, "text": filler + " غشای سلولی نقش انتخابگری دارد", "status": "ok"},
            ],
        }]
        ctx, info = build_chat_context(sources, "میتوکندری چه نقشی دارد؟", max_chars=8000, full_source_threshold=1000)
        self.assertEqual(info["mode"], "retrieval")
        self.assertIn("میتوکندری نیروگاه سلول است", ctx)
        self.assertIn("[صفحه/بخش 2]", ctx)
        self.assertLess(len(ctx), 12000)

    def test_unreadable_marker_present(self):
        sources = [{
            "title": "اسکن",
            "pages": [
                {"page": 1, "text": "", "status": "needs_ocr"},
                {"page": 2, "text": "متن قابل خواندن", "status": "ok"},
            ],
        }]
        ctx, _ = build_chat_context(sources, "متن", full_source_threshold=1000)
        self.assertIn("ناخوانا", ctx)
        self.assertIn("[صفحه/بخش 2]", ctx)


class CardImportTests(TempDataMixin, unittest.TestCase):
    def test_json_csv_tsv(self):
        data = json.dumps([{"front": "F1", "back": "B1", "tags": "t1"}, {"question": "F2", "answer": "B2"}]).encode("utf-8")
        items = parse_cards_file("cards.json", data)
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["front"], "F1")

        csv_data = "front,back,tags\nQ1,A1,tag\nQ2,A2,\n".encode("utf-8-sig")
        items = parse_cards_file("cards.csv", csv_data)
        self.assertEqual([i["front"] for i in items], ["Q1", "Q2"])

        tsv_data = "پرسش\tپاسخ\tبرچسب\nس1\tج1\tب\n".encode("utf-8")
        items = parse_cards_file("cards.tsv", tsv_data)
        self.assertEqual(items[0]["back"], "ج1")

    def test_apkg_roundtrip(self):
        cards = [
            {"front": "کارت اول", "back": "پاسخ اول", "tags": "تگ"},
            {"front": "کارت دوم", "back": "پاسخ دوم", "tags": ""},
        ]
        apkg = export_cards(cards, "apkg", Path(self._tmp.name), deck_name="TestDeck")
        items = parse_cards_file(apkg.name, apkg.read_bytes())
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["front"], "کارت اول")
        self.assertEqual(items[1]["back"], "پاسخ دوم")

    def test_html_cleanup(self):
        items = parse_cards_file("a.json", json.dumps([
            {"front": "<b>Bold</b> question", "back": "line1<br>line2 &amp; more"}
        ]).encode("utf-8"))
        self.assertEqual(items[0]["front"], "Bold question")
        self.assertIn("line1\nline2", items[0]["back"])


class ProviderClientTests(unittest.TestCase):
    class FakeResponse:
        def __init__(self, body: str, lines: list[str] | None = None):
            self.body = body
            self.lines = lines or []

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return self.body.encode("utf-8")

        def __iter__(self):
            return iter([(line + "\n").encode("utf-8") for line in self.lines])

    def test_openai_generate_and_headers(self):
        client = OpenAICompatClient("openai", "sk-test-key", "gpt-4o-mini")
        seen = []

        def fake_open(req, model):
            seen.append(req)
            return self.FakeResponse(json.dumps({
                "choices": [{"message": {"role": "assistant", "content": "سلام از OpenAI"}}]
            }))

        client._open = fake_open  # type: ignore[method-assign]
        used = []
        client.on_model_used = used.append
        text = client.generate_content(
            [{"role": "user", "parts": [{"text": "سلام"}]}],
            system_prompt="دستیار",
            temperature=0.2,
            max_tokens=100,
        )
        self.assertEqual(text, "سلام از OpenAI")
        self.assertEqual(used, ["gpt-4o-mini"])
        self.assertTrue(seen[0].full_url.endswith("/chat/completions"))
        self.assertEqual(seen[0].headers.get("Authorization"), "Bearer sk-test-key")
        payload = json.loads(seen[0].data.decode("utf-8"))
        self.assertEqual(payload["model"], "gpt-4o-mini")
        self.assertEqual(payload["messages"][0], {"role": "system", "content": "دستیار"})

    def test_openai_stream(self):
        client = OpenAICompatClient("openrouter", "sk-or-test", "openai/gpt-4o-mini")
        lines = [
            'data: {"choices":[{"delta":{"content":"سلام "}}]}',
            'data: {"choices":[{"delta":{"content":"دنیا"}}]}',
            "data: [DONE]",
        ]

        def fake_open(req, model):
            self.assertTrue(req.full_url.endswith("/chat/completions"))
            return self.FakeResponse("", lines)

        client._open = fake_open  # type: ignore[method-assign]
        out = list(client.stream_content([{"role": "user", "parts": [{"text": "hi"}]}]))
        self.assertEqual("".join(out), "سلام دنیا")

    def test_openai_errors_and_models(self):
        client = OpenAICompatClient("openai", "sk-test", "gpt-4o-mini")

        def unauthorized(req, model):
            raise make_http_error(401, json.dumps({"error": {"message": "Incorrect API key provided"}}),
                                  {"Content-Type": "application/json"}, model=model)

        client._open = unauthorized  # type: ignore[method-assign]
        with self.assertRaises(GeminiError) as ctx:
            client.generate_content([{"role": "user", "parts": [{"text": "hi"}]}])
        self.assertIn("کلید API", str(ctx.exception))

        def fake_models(req, model):
            self.assertTrue(req.full_url.endswith("/models"))
            return self.FakeResponse(json.dumps({"data": [
                {"id": "gpt-4o-mini"}, {"id": "gpt-4o"},
                {"id": "text-embedding-3-small"},
            ]}))

        client._open = fake_models  # type: ignore[method-assign]
        ids = [m["id"] for m in client.list_models()]
        self.assertEqual(ids, ["gpt-4o", "gpt-4o-mini"])

        def missing_key(req, model):
            raise make_http_error(404, json.dumps({"error": {"message": "model not found"}}),
                                  {"Content-Type": "application/json"}, model=model)

        client._open = missing_key  # type: ignore[method-assign]
        with self.assertRaises(GeminiError) as ctx2:
            client.generate_content([{"role": "user", "parts": [{"text": "hi"}]}])
        self.assertEqual(ctx2.exception.status, 404)

        no_key = OpenAICompatClient("openai", "", "gpt-4o-mini")
        with self.assertRaises(GeminiError):
            no_key.generate_content([{"role": "user", "parts": [{"text": "hi"}]}])

    def test_requesty_provider_models_and_headers(self):
        client = OpenAICompatClient("requesty", "rqsty-sk-test", "google/gemma-4-31b-it")
        self.assertEqual(client.base_url, "https://router.requesty.ai/v1")
        seen = []

        def fake_models(req, model):
            seen.append(req)
            return self.FakeResponse(json.dumps({"data": [
                {"id": "paid/model-x", "api": "chat", "input_price": 0.0001, "output_price": 0.0002, "name": "Paid"},
                {"id": "google/gemma-4-31b-it", "api": "chat", "input_price": 0, "output_price": 0, "name": "Gemma"},
                {"id": "nvidia/nemotron-3.5-lightning-30b-a3b", "api": "chat", "input_price": 0, "output_price": 0},
                {"id": "audio/foo-tts", "api": "chat", "input_price": 0, "output_price": 0},
                {"id": "embed/model", "api": "embedding", "input_price": 0, "output_price": 0},
            ]}))

        client._open = fake_models  # type: ignore[method-assign]
        models = client.list_models()
        ids = [m["id"] for m in models]
        self.assertEqual(ids[:2], ["google/gemma-4-31b-it", "nvidia/nemotron-3.5-lightning-30b-a3b"])
        self.assertIn("paid/model-x", ids)
        self.assertNotIn("audio/foo-tts", ids)
        self.assertNotIn("embed/model", ids)
        self.assertTrue(all("_free" not in m for m in models))
        headers = {k.lower(): v for k, v in seen[0].headers.items()}
        self.assertEqual(headers.get("authorization"), "Bearer rqsty-sk-test")
        self.assertEqual(headers.get("x-title"), "LeCat")
        self.assertIn("http-referer", headers)

    def test_tokenrouter_models_free_first(self):
        client = OpenAICompatClient("tokenrouter", "sk-test", "deepseek/deepseek-v4.1-flash-1214-free")

        def fake_models(req, model):
            return self.FakeResponse(json.dumps({"data": [
                {"id": "aaa/paid-model"},
                {"id": "zzz/another-free-model"},
                {"id": "deepseek/deepseek-v4.1-flash-1214-free"},
            ]}))

        client._open = fake_models  # type: ignore[method-assign]
        ids = [m["id"] for m in client.list_models()]
        self.assertEqual(ids[0], "deepseek/deepseek-v4.1-flash-1214-free")
        self.assertIn("zzz/another-free-model", ids[:2])
        self.assertEqual(ids[-1], "aaa/paid-model")

    def test_provider_http_errors_are_provider_specific(self):
        from backend.providers import _provider_http_error
        providers = [
            ("openai", "OpenAI"), ("openrouter", "OpenRouter"), ("deepseek", "DeepSeek"),
            ("groq", "Groq"), ("xai", "xAI (Grok)"), ("mistral", "Mistral"),
            ("requesty", "Requesty"),
        ]
        for provider, label in providers:
            err = _provider_http_error(
                provider, label, 401,
                json.dumps({"error": {"message": "Incorrect API key provided", "code": "invalid_api_key"}}),
                {"Content-Type": "application/json"}, model="m",
            )
            text = str(err)
            self.assertIn(label, text)
            self.assertIn("کلید API", text)
            for forbidden in ("Gemini", "Google AI Studio", "گوگل"):
                self.assertNotIn(forbidden, text)

        limited = _provider_http_error(
            "groq", "Groq", 429,
            json.dumps({"error": {"message": "Rate limit reached"}}),
            {"Retry-After": "7"}, model="m",
        )
        self.assertTrue(limited.rate_limited)
        self.assertEqual(limited.retry_delay, 7.0)
        self.assertIn("Groq", str(limited))
        self.assertNotIn("Gemini", str(limited))

        quota = _provider_http_error(
            "openrouter", "OpenRouter", 429,
            json.dumps({"error": {"message": "Insufficient credits"}}), None, model="m",
        )
        self.assertIn("OpenRouter", str(quota))
        self.assertIn("اعتبار", str(quota))
        self.assertNotIn("Gemini", str(quota))

        paid = _provider_http_error(
            "requesty", "Requesty", 402,
            json.dumps({"error": {"message": "Insufficient balance"}}), None, model="paid/model",
        )
        self.assertIn("Requesty", str(paid))
        self.assertIn("مدل رایگان", str(paid))
        self.assertNotIn("Gemini", str(paid))

        outage = _provider_http_error("deepseek", "DeepSeek", 503, "Service Unavailable", None, model="m")
        self.assertTrue(outage.transient)
        self.assertIn("DeepSeek", str(outage))
        self.assertNotIn("Gemini", str(outage))

        missing = _provider_http_error(
            "ollama", "Ollama (محلی و آفلاین)", 404,
            json.dumps({"error": "model 'x' not found"}), None, model="x",
        )
        self.assertIn("Ollama", str(missing))
        self.assertNotIn("Gemini", str(missing))

    def test_openai_http_error_uses_active_provider_name(self):
        body = json.dumps({"error": {"message": "Incorrect API key provided", "code": "invalid_api_key"}})

        class RaisingOpener:
            def open(self, req, timeout=None):
                raise urllib.error.HTTPError(
                    req.full_url, 401, "Unauthorized",
                    {"Content-Type": "application/json"}, io.BytesIO(body.encode("utf-8")),
                )

        client = OpenAICompatClient("deepseek", "sk-bad", "deepseek-chat")
        client._opener = lambda: RaisingOpener()  # type: ignore[method-assign]
        with self.assertRaises(GeminiError) as ctx:
            client.generate_content([{"role": "user", "parts": [{"text": "hi"}]}])
        text = str(ctx.exception)
        self.assertIn("DeepSeek", text)
        self.assertIn("کلید API", text)
        self.assertNotIn("Gemini", text)
        self.assertNotIn("Google AI Studio", text)
        self.assertEqual(ctx.exception.status, 401)

    def test_ollama_has_no_key_requirement(self):
        client = OpenAICompatClient("ollama", "", "llama3.1")
        self.assertEqual(client.base_url, "http://127.0.0.1:11434/v1")

        def fake_open(req, model):
            self.assertIsNone(req.headers.get("Authorization"))
            return self.FakeResponse(json.dumps({
                "choices": [{"message": {"content": "پاسخ محلی"}}]
            }))

        client._open = fake_open  # type: ignore[method-assign]
        text = client.generate_content([{"role": "user", "parts": [{"text": "سلام"}]}])
        self.assertEqual(text, "پاسخ محلی")


class TtsTests(TempDataMixin, unittest.TestCase):
    def test_pcm_to_wav_and_text_limits(self):
        pcm = b"\x00\x01" * 240
        wav = pcm_to_wav(pcm, rate=24000)
        self.assertTrue(wav.startswith(b"RIFF"))
        self.assertIn(b"WAVE", wav[:16])
        self.assertGreater(len(wav), len(pcm))
        clean, truncated = normalize_tts_text("  سلام   دنیا  ")
        self.assertEqual(clean, "سلام دنیا")
        self.assertFalse(truncated)
        long_text = ("کلمه " * 1500).strip()
        clean2, truncated2 = normalize_tts_text(long_text)
        self.assertTrue(truncated2)
        self.assertLessEqual(len(clean2), MAX_TTS_CHARS)

    def test_synthesize_caches_audio(self):
        import backend.tts as tts_mod
        calls = []

        class FakeClient:
            def __init__(self, *args, **kwargs):
                pass

            def synthesize_speech(self, text, voice="Kore", model=""):
                calls.append(text)
                return b"\x00\x00" * 200, "audio/L16;rate=24000"

        original = tts_mod.GeminiClient
        tts_mod.GeminiClient = FakeClient
        try:
            first = synthesize_tts("AIzaKey", "سلام برای پخش")
            second = synthesize_tts("AIzaKey", "سلام برای پخش")
        finally:
            tts_mod.GeminiClient = original
        self.assertFalse(first["cached"])
        self.assertTrue(second["cached"])
        self.assertEqual(len(calls), 1)
        self.assertTrue(first["wav"].startswith(b"RIFF"))
        self.assertEqual(first["wav"], second["wav"])
        with self.assertRaises(ValueError):
            synthesize_tts("AIzaKey", "   ")
        with self.assertRaises(GeminiError):
            synthesize_tts("", "سلام")

    def test_tts_blank_placeholders_become_pauses(self):
        cases = {
            "The meeting is ___ Tuesday": "The meeting is, Tuesday",
            "The meeting is ____ Tuesday.": "The meeting is, Tuesday.",
            "The meeting is ___.": "The meeting is.",
            "پایتخت ایران ___ است.": "پایتخت ایران, است.",
            "A ___ B ___ C": "A, B, C",
            "___": "",
            "نام متغیر my_var است": "نام متغیر my_var است",
            "Answer _ is correct": "Answer, is correct",
        }
        for raw, expected in cases.items():
            clean, truncated = normalize_tts_text(raw)
            self.assertEqual(clean, expected, raw)
            self.assertFalse(truncated)
        self.assertEqual(split_edge_spans(normalize_tts_text("The meeting is ___ Tuesday")[0]),
                         [("en", "The meeting is, Tuesday")])
        with self.assertRaises(ValueError):
            synthesize_edge_tts("___")

    def test_edge_tts_synthesize_and_cache(self):
        import backend.tts as tts_mod
        calls = []

        class FakeCommunicate:
            def __init__(self, text, voice, proxy=None):
                calls.append((text, voice, proxy))

            async def stream(self):
                yield {"type": "audio", "data": b"ID3"}
                yield {"type": "audio", "data": b"mp3-audio"}

        fake_edge = types.SimpleNamespace(Communicate=FakeCommunicate)
        original = sys.modules.get("edge_tts")
        sys.modules["edge_tts"] = fake_edge
        try:
            first = synthesize_edge_tts("  سلام   دنیا ", voice="fa-IR-FaridNeural", proxy="http://127.0.0.1:7890")
            second = synthesize_edge_tts("سلام دنیا", voice="fa-IR-FaridNeural")
        finally:
            if original is None:
                sys.modules.pop("edge_tts", None)
            else:
                sys.modules["edge_tts"] = original
        self.assertFalse(first["cached"])
        self.assertTrue(second["cached"])
        self.assertEqual(first["audio"], b"ID3mp3-audio")
        self.assertEqual(first["mime"], "audio/mpeg")
        self.assertEqual(second["audio"], first["audio"])
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0], ("سلام دنیا", "fa-IR-FaridNeural", "http://127.0.0.1:7890"))
        with self.assertRaises(ValueError):
            synthesize_edge_tts("   ")
        # Audio cache is memory-only; no tts_cache folder is written to disk.
        from backend.config import data_dir
        self.assertFalse((data_dir() / "tts_cache").exists())
        tts_mod.clear_audio_cache()

    def test_edge_text_spans_split_and_voice_pairing(self):
        spans = split_edge_spans("این الگوریتم Backpropagation برای آموزش شبکه عصبی استفاده می‌شود.")
        self.assertEqual(spans, [
            ("fa", "این الگوریتم"),
            ("en", "Backpropagation"),
            ("fa", "برای آموزش شبکه عصبی استفاده می‌شود."),
        ])
        spans2 = split_edge_spans("در سال 2024 میلادی AI و ML پیشرفت کرد")
        self.assertEqual(spans2, [
            ("fa", "در سال 2024 میلادی"),
            ("en", "AI"),
            ("fa", "و"),
            ("en", "ML"),
            ("fa", "پیشرفت کرد"),
        ])
        self.assertEqual(split_edge_spans("Hello world"), [("en", "Hello world")])
        self.assertEqual(split_edge_spans("سلام دنیا"), [("fa", "سلام دنیا")])
        self.assertEqual(split_edge_spans("   "), [])
        spans3 = split_edge_spans("مدل gpt-4o-mini را با DNA/RNA بسنج.")
        self.assertEqual([(k, v) for k, v in spans3 if k == "en"], [("en", "gpt-4o-mini"), ("en", "DNA/RNA")])
        spans4 = split_edge_spans("کِی از at استفاده می‌کنیم و کِی از on؟")
        self.assertTrue(all(any(ch.isalnum() for ch in v) for _, v in spans4))
        self.assertEqual(spans4[-1], ("en", "on"))
        # Gender matching: Dilara (female) -> Ava, Farid (male) -> Andrew.
        self.assertEqual(edge_english_voice_for("fa-IR-DilaraNeural"), "en-US-AvaMultilingualNeural")
        self.assertEqual(edge_english_voice_for("fa-IR-FaridNeural"), "en-US-AndrewMultilingualNeural")
        self.assertEqual(edge_english_voice_for(""), "en-US-AvaMultilingualNeural")

    def test_edge_tts_mixed_languages_uses_matching_english_voice(self):
        calls = []

        class FakeCommunicate:
            def __init__(self, text, voice, proxy=None):
                self.text = text
                self.voice = voice
                calls.append((text, voice, proxy))

            async def stream(self):
                yield {"type": "audio", "data": ("[" + self.voice + "]" + self.text).encode("utf-8")}

        original = sys.modules.get("edge_tts")
        sys.modules["edge_tts"] = types.SimpleNamespace(Communicate=FakeCommunicate)
        try:
            first = synthesize_edge_tts("الگوریتم Backpropagation مهم است.", voice="fa-IR-FaridNeural")
            after_first = len(calls)
            second = synthesize_edge_tts("الگوریتم Backpropagation مهم است.", voice="fa-IR-FaridNeural")
            after_second = len(calls)
            english_only = synthesize_edge_tts("Backpropagation", voice="fa-IR-DilaraNeural")
        finally:
            if original is None:
                sys.modules.pop("edge_tts", None)
            else:
                sys.modules["edge_tts"] = original
        self.assertEqual([c[1] for c in calls[:3]], [
            "fa-IR-FaridNeural",
            "en-US-AndrewMultilingualNeural",
            "fa-IR-FaridNeural",
        ])
        self.assertEqual([c[0] for c in calls[:3]], ["الگوریتم", "Backpropagation", "مهم است."])
        self.assertEqual(after_first, 3)
        self.assertFalse(first["cached"])
        self.assertTrue(second["cached"])
        self.assertEqual(after_second, 3)
        self.assertEqual(first["en_voice"], "en-US-AndrewMultilingualNeural")
        self.assertEqual(first["voice"], "fa-IR-FaridNeural")
        expected_audio = (
            "[fa-IR-FaridNeural]الگوریتم"
            "[en-US-AndrewMultilingualNeural]Backpropagation"
            "[fa-IR-FaridNeural]مهم است."
        ).encode("utf-8")
        self.assertEqual(first["audio"], expected_audio)
        self.assertEqual(second["audio"], expected_audio)
        # English-only text is read with the English partner of the selected voice.
        self.assertEqual(calls[3], ("Backpropagation", "en-US-AvaMultilingualNeural", None))
        self.assertTrue(english_only["audio"].startswith(b"[en-US-AvaMultilingualNeural]"))

    def test_edge_voices_cache_and_fallback(self):
        import backend.tts as tts_mod

        async def fake_list_voices(proxy=None):
            return [
                {"ShortName": "en-US-AvaMultilingualNeural", "Gender": "Female", "Locale": "en-US"},
                {"ShortName": "fa-IR-DilaraNeural", "Gender": "Female", "Locale": "fa-IR"},
                {"ShortName": "fa-IR-FaridNeural", "Gender": "Male", "Locale": "fa-IR"},
                {"ShortName": "de-DE-KatjaNeural", "Gender": "Female", "Locale": "de-DE"},
            ]

        original = sys.modules.get("edge_tts")
        sys.modules["edge_tts"] = types.SimpleNamespace(list_voices=fake_list_voices)
        try:
            voices = list_edge_voices()
        finally:
            if original is None:
                sys.modules.pop("edge_tts", None)
            else:
                sys.modules["edge_tts"] = original
        ids = [v["id"] for v in voices]
        self.assertEqual(ids, ["fa-IR-DilaraNeural", "fa-IR-FaridNeural"])
        labels = {v["id"]: v["label"] for v in voices}
        self.assertIn("زن", labels["fa-IR-DilaraNeural"])
        self.assertIn("مرد", labels["fa-IR-FaridNeural"])
        # Cached voices are used without calling the service again.
        cached = tts_mod._read_edge_cache()
        self.assertEqual([v["id"] for v in cached], ids)

    def test_edge_voices_fallback_without_network(self):
        async def failing_list_voices(proxy=None):
            raise RuntimeError("offline")

        original = sys.modules.get("edge_tts")
        sys.modules["edge_tts"] = types.SimpleNamespace(list_voices=failing_list_voices)
        try:
            voices = list_edge_voices(refresh=True)
        finally:
            if original is None:
                sys.modules.pop("edge_tts", None)
            else:
                sys.modules["edge_tts"] = original
        self.assertEqual([v["id"] for v in voices], ["fa-IR-DilaraNeural", "fa-IR-FaridNeural"])

    def test_ai_tts_detection_and_synthesis(self):
        import backend.tts as tts_mod
        captured = {}

        class FakeGemini:
            def __init__(self, key, model, timeout=180, proxy="", base_url="", **kwargs):
                captured["gemini_init"] = (key, model, timeout)

            def list_tts_models(self):
                return ["gemini-2.5-flash-preview-tts", "gemini-2.5-pro-preview-tts"]

            def synthesize_speech(self, text, voice="Kore", model=""):
                captured["gemini_synth"] = (text, voice, model)
                return b"\x00\x01" * 120, "audio/L16;rate=24000"

        original_gemini = tts_mod.GeminiClient
        tts_mod.GeminiClient = FakeGemini
        tts_mod.clear_ai_tts_cache()
        try:
            cfg = {"provider": "gemini", "api_key": "AIzaKey", "base_url": "", "proxy": ""}
            info = detect_ai_tts(cfg)
            self.assertTrue(info["available"])
            self.assertEqual(info["provider"], "gemini")
            self.assertIn("gemini-2.5-flash-preview-tts", info["models"])
            self.assertIn("Kore", [v["id"] for v in info["voices"]])
            result = synthesize_ai_tts(cfg, "سلام", voice="Puck")
            self.assertEqual(result["mime"], "audio/wav")
            self.assertTrue(result["audio"].startswith(b"RIFF"))
            self.assertEqual(captured["gemini_synth"], ("سلام", "Puck", "gemini-2.5-flash-preview-tts"))

            class NoTtsGemini(FakeGemini):
                def list_tts_models(self):
                    return []

            tts_mod.GeminiClient = NoTtsGemini
            tts_mod.clear_ai_tts_cache()
            info_none = detect_ai_tts(cfg)
            self.assertFalse(info_none["available"])
            self.assertIn("TTS", info_none["reason"])
            with self.assertRaises(GeminiError):
                synthesize_ai_tts(cfg, "سلام")
        finally:
            tts_mod.GeminiClient = original_gemini
            tts_mod.clear_ai_tts_cache()

        class FakeCompat:
            def __init__(self, provider, key, model, **kwargs):
                captured["compat_init"] = (provider, key, model)

            def list_speech_models(self):
                return ["gpt-4o-mini-tts", "tts-1"]

            def synthesize_speech(self, text, voice="alloy", model="tts-1"):
                captured["compat_synth"] = (text, voice, model)
                return b"ID3-mp3-bytes", "audio/mpeg"

        original_compat = tts_mod.OpenAICompatClient
        tts_mod.OpenAICompatClient = FakeCompat
        tts_mod.clear_ai_tts_cache()
        try:
            cfg2 = {"provider": "openai", "api_key": "sk-test", "base_url": "", "proxy": ""}
            info2 = detect_ai_tts(cfg2)
            self.assertTrue(info2["available"])
            self.assertEqual(info2["provider"], "openai")
            self.assertEqual(info2["provider_label"], "OpenAI")
            self.assertEqual(info2["models"][0], "gpt-4o-mini-tts")
            self.assertIn("nova", [v["id"] for v in info2["voices"]])
            result2 = synthesize_ai_tts(cfg2, "سلام", voice="nova")
            self.assertEqual(result2["mime"], "audio/mpeg")
            self.assertEqual(result2["audio"], b"ID3-mp3-bytes")
            self.assertEqual(captured["compat_synth"], ("سلام", "nova", "gpt-4o-mini-tts"))
            cached = synthesize_ai_tts(cfg2, "سلام", voice="nova")
            self.assertTrue(cached["cached"])
            self.assertEqual(cached["audio"], b"ID3-mp3-bytes")
            # Detection is driven by whichever provider/key is active, not hardcoded to Gemini.
            info_groq = detect_ai_tts({"provider": "groq", "api_key": "gsk-test", "base_url": "", "proxy": ""})
            self.assertTrue(info_groq["available"])
            self.assertEqual(info_groq["provider"], "groq")
            self.assertEqual(info_groq["provider_label"], "Groq")
        finally:
            tts_mod.OpenAICompatClient = original_compat
            tts_mod.clear_ai_tts_cache()

        tts_mod.clear_ai_tts_cache()
        self.assertFalse(detect_ai_tts({"provider": "ollama"})["available"])
        no_openai = detect_ai_tts({"provider": "openai", "api_key": ""})
        self.assertFalse(no_openai["available"])
        self.assertIn("OpenAI", no_openai["reason"])
        self.assertIn("کلید API", no_openai["reason"])
        no_gemini = detect_ai_tts({"provider": "gemini", "api_key": ""})
        self.assertFalse(no_gemini["available"])
        self.assertIn("Gemini", no_gemini["reason"])
        self.assertIn("کلید API", no_gemini["reason"])

    def test_tinyava_downloader_with_local_files(self):
        import backend.tinyava as tv
        original_files = tv.MODEL_FILES
        original_urls = tv._urls_for
        original_total = tv.TOTAL_BYTES
        src_dir = Path(self._tmp.name) / "tinyava-src"
        src_dir.mkdir()
        files = []
        payloads = {"one.bin": b"a" * 300000, "two.bin": b"b" * 150000}
        for name, payload in payloads.items():
            (src_dir / name).write_bytes(payload)
            files.append({
                "name": name, "path": name, "size": len(payload),
                "sha256": hashlib.sha256(payload).hexdigest(), "mirrors": [],
            })
        try:
            tv.MODEL_FILES = files
            tv.TOTAL_BYTES = sum(f["size"] for f in files)
            tv._urls_for = lambda item: [(src_dir / item["name"]).as_uri()]
            started = tv.start_download()
            self.assertIn(started["state"], ("downloading", "idle"))
            final = None
            for _ in range(200):
                final = tv.status()
                if final["state"] != "downloading":
                    break
                time.sleep(0.05)
            self.assertIsNotNone(final)
            self.assertEqual(final["state"], "idle", final)
            self.assertTrue(final["installed"])
            self.assertTrue(tv.verify_files_deep())
            folder = tv.model_dir()
            self.assertEqual((folder / "one.bin").read_bytes(), payloads["one.bin"])
            self.assertEqual((folder / "two.bin").read_bytes(), payloads["two.bin"])
            # Partial file is resumed (file URL ignores Range but download still succeeds).
            tv.delete_model()
            self.assertFalse(tv.verify_installed())
            partial = folder / "one.bin.part"
            folder.mkdir(parents=True, exist_ok=True)
            partial.write_bytes(payloads["one.bin"][:100000])
            tv.start_download()
            for _ in range(200):
                status = tv.status()
                if status["state"] != "downloading":
                    break
                time.sleep(0.05)
            self.assertTrue(tv.verify_installed())
            # Corrupted file is detected by the deep verification.
            (folder / "one.bin").write_bytes(b"x" * len(payloads["one.bin"]))
            self.assertFalse(tv.verify_files_deep())
        finally:
            tv.cancel_download()
            tv.MODEL_FILES = original_files
            tv._urls_for = original_urls
            tv.TOTAL_BYTES = original_total


class GeminiErrorTests(unittest.TestCase):
    def test_rate_limit_with_retry_delay(self):
        body = json.dumps({
            "error": {
                "code": 429,
                "status": "RESOURCE_EXHAUSTED",
                "message": "Quota exceeded",
                "details": [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "42s"}],
            }
        })
        err = make_http_error(429, body, {"Content-Type": "application/json"}, model="gemini-2.5-flash")
        self.assertTrue(err.rate_limited)
        self.assertEqual(err.retry_delay, 42.0)
        self.assertFalse(err.daily)

    def test_daily_quota_detected(self):
        body = json.dumps({
            "error": {
                "code": 429,
                "status": "RESOURCE_EXHAUSTED",
                "message": "Quota exceeded",
                "details": [{
                    "violations": [{
                        "quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier",
                        "quotaMetric": "generativelanguage.googleapis.com/generate_content_free_tier_requests",
                    }]
                }],
            }
        })
        err = make_http_error(429, body, {"Content-Type": "application/json"}, model="gemini-2.5-flash")
        self.assertTrue(err.rate_limited)
        self.assertTrue(err.daily)

    def test_region_blocked_html_403(self):
        body = "<!DOCTYPE html><html><title>Error 403 (Forbidden)!!1</title></html>"
        err = make_http_error(403, body, {"Content-Type": "text/html; charset=UTF-8"}, model="gemini-2.5-flash")
        self.assertTrue(err.region_blocked)
        self.assertIn("پروکسی", str(err))

    def test_invalid_key_400(self):
        body = json.dumps({"error": {"code": 400, "status": "INVALID_ARGUMENT",
                                     "message": "API key not valid. Please pass a valid API key."}})
        err = make_http_error(400, body, {"Content-Type": "application/json"})
        self.assertIn("نامعتبر", str(err))

    def test_auto_retry_short_delay(self):
        client = GeminiClient("key", "gemini-2.5-flash")
        calls = []

        def fake_once(model, *args, **kwargs):
            calls.append(model)
            if len(calls) == 1:
                raise GeminiError("limited", status=429, retry_delay=0.01, rate_limited=True)
            return "ok"

        client._generate_once = fake_once  # type: ignore[method-assign]
        result = client.generate_content([{"role": "user", "parts": [{"text": "hi"}]}], max_retry_wait=1)
        self.assertEqual(result, "ok")
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0], "gemini-2.5-flash")

    def test_fallback_model_on_daily_limit(self):
        client = GeminiClient("key", "gemini-2.5-flash")
        calls = []

        def fake_once(model, *args, **kwargs):
            calls.append(model)
            if model == "gemini-2.5-flash":
                raise GeminiError("daily", status=429, retry_delay=3600, rate_limited=True, daily=True)
            return "fallback ok"

        client._generate_once = fake_once  # type: ignore[method-assign]
        result = client.generate_content([{"role": "user", "parts": [{"text": "hi"}]}], max_retry_wait=5)
        self.assertEqual(result, "fallback ok")
        self.assertEqual(calls, ["gemini-2.5-flash", "gemini-2.5-flash-lite"])

    def test_remember_model_uses_effective_fallback_model(self):
        used = []
        client = GeminiClient("key", "gemini-2.5-flash", on_model_used=used.append)
        calls = []

        def fake_once(model, *args, **kwargs):
            calls.append(model)
            if model == "gemini-2.5-flash":
                raise GeminiError("daily", status=429, retry_delay=3600, rate_limited=True, daily=True)
            return "ok"

        client._generate_once = fake_once  # type: ignore[method-assign]
        self.assertEqual(client.generate_content([{"role": "user", "parts": [{"text": "hi"}]}], max_retry_wait=5), "ok")
        self.assertEqual(used, ["gemini-2.5-flash-lite"])
        self.assertEqual(client.last_used_model, "gemini-2.5-flash-lite")

    def test_remember_model_for_stream(self):
        used = []
        client = GeminiClient("key", "gemini-2.5-flash", on_model_used=used.append)

        def fake_stream(model, *args, **kwargs):
            if model == "gemini-2.5-flash":
                raise GeminiError("missing", status=404)
            yield "سلام"

        client._stream_once = fake_stream  # type: ignore[method-assign]
        out = list(client.stream_content([{"role": "user", "parts": [{"text": "hi"}]}], max_retry_wait=1))
        self.assertEqual(out, ["سلام"])
        self.assertEqual(used, ["gemini-2.5-flash-lite"])

    def test_stream_status_on_retry(self):
        client = GeminiClient("key", "gemini-2.5-flash")
        calls = []

        def fake_stream(model, *args, **kwargs):
            calls.append(model)
            if len(calls) == 1:
                raise GeminiError("limited", status=429, retry_delay=0.01, rate_limited=True)
            yield "سلام"

        client._stream_once = fake_stream  # type: ignore[method-assign]
        statuses = []
        out = list(client.stream_content(
            [{"role": "user", "parts": [{"text": "hi"}]}],
            on_status=statuses.append,
            max_retry_wait=1,
        ))
        self.assertEqual(out, ["سلام"])
        self.assertTrue(any("صبر" in s or "تلاش" in s for s in statuses))

    def test_list_models_filters_and_orders(self):
        client = GeminiClient("key", "gemini-2.5-flash")

        class FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return json.dumps({
                    "models": [
                        {"name": "models/gemini-2.5-pro", "displayName": "Pro",
                         "supportedGenerationMethods": ["generateContent"]},
                        {"name": "models/text-embedding-004", "displayName": "Embed",
                         "supportedGenerationMethods": ["embedContent"]},
                        {"name": "models/gemini-2.5-flash-lite", "displayName": "Flash Lite",
                         "supportedGenerationMethods": ["generateContent"]},
                        {"name": "models/gemini-2.5-flash", "displayName": "Flash",
                         "supportedGenerationMethods": ["generateContent"]},
                    ]
                }).encode("utf-8")

        seen_urls = []

        def fake_open(req, model):
            seen_urls.append(req.full_url)
            return FakeResponse()

        client._open = fake_open  # type: ignore[method-assign]
        models = client.list_models()
        ids = [m["id"] for m in models]
        self.assertNotIn("text-embedding-004", ids)
        self.assertEqual(ids[0], "gemini-2.5-flash-lite")
        self.assertIn("gemini-2.5-flash", ids)
        self.assertIn("/models?key=", seen_urls[0])


class AutoCountAndModelSuggestionTests(unittest.TestCase):
    def test_auto_count_scales_with_source(self):
        small = [{"text": "x" * 500}]
        large = [{"text": "x" * 40000}]
        self.assertLessEqual(_auto_count("quiz", small), _auto_count("quiz", large))
        self.assertLessEqual(_auto_count("flashcards", small), _auto_count("flashcards", large))
        self.assertGreaterEqual(_auto_count("quiz", small), 5)
        self.assertLessEqual(_auto_count("flashcards", large), 30)

    def test_suggest_model_prefers_stable_flash(self):
        ids = ["gemini-2.5-pro", "gemini-2.5-flash-preview", "gemini-2.5-flash-lite", "gemini-2.5-flash"]
        self.assertEqual(_suggest_model(ids, "unknown"), "gemini-2.5-flash")
        self.assertEqual(_suggest_model(ids, "gemini-2.5-pro"), "gemini-2.5-pro")



class NewFeatureServerTests(TempDataMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.server = make_server(port=0, web_dir=app_root() / "web", db_path=Path(self._tmp.name) / "server.db")
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        super().tearDown()

    def request(self, path, method="GET", data=None):
        body = None
        headers = {}
        if data is not None:
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(self.base + path, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def upload_source(self, name="demo.txt", text="متن نمونه برای آزمایش"):
        content = base64.b64encode(text.encode("utf-8")).decode("ascii")
        status, data = self.request("/api/sources/upload", "POST", {"filename": name, "content_base64": content})
        self.assertEqual(status, 200)
        return data["source"]["id"]

    def test_plan_due_counts_only_cards_due_now(self):
        from datetime import timezone as _tz
        from backend.app import _build_plan
        db = self.server.db
        now_local = datetime.now().astimezone()
        c_due = db.add_card("کارت سررسید", "پاسخ", "", None)
        c_later = db.add_card("کارت بعداً امروز", "پاسخ", "", None)
        c_old = db.add_card("کارت عقب‌افتاده", "پاسخ", "", None)
        # due card stays due now (add_card default now)
        end_today = now_local.replace(hour=23, minute=59, second=59, microsecond=0)
        if end_today <= now_local:
            end_today = end_today + timedelta(days=1)
        db.update_card(c_later["id"], {"due_at": end_today.astimezone(_tz.utc).replace(microsecond=0).isoformat()})
        yesterday = (now_local - timedelta(days=1)).replace(hour=12, minute=0, second=0, microsecond=0)
        db.update_card(c_old["id"], {"due_at": yesterday.astimezone(_tz.utc).replace(microsecond=0).isoformat()})
        plan = _build_plan(db)
        # Only the due-now card and the overdue card count; the later-today card does not.
        self.assertEqual(plan["today"]["due"], 2)
        self.assertEqual(plan["today"]["overdue"], 1)
        # If the only card is due later today, no due card exists now.
        db.delete_card(c_due["id"])
        db.delete_card(c_old["id"])
        plan2 = _build_plan(db)
        later_is_today = end_today.date() == now_local.date()
        if later_is_today:
            self.assertEqual(plan2["today"]["due"], 0)
            self.assertEqual(plan2["today"]["overdue"], 0)

    def test_detect_key_endpoint_auto_saves_provider(self):
        import backend.app as app_mod
        original = app_mod._make_client
        seen = []

        def fake_make_client(provider, api_key, model, **kwargs):
            seen.append(provider)

            class FakeDetectClient:
                timeout = 8

                def list_models(self):
                    if provider == "openrouter":
                        return [
                            {"id": "google/gemini-2.5-flash", "display_name": "Gemini"},
                            {"id": "openai/gpt-4o-mini", "display_name": "GPT"},
                        ]
                    if provider == "deepseek":
                        return [
                            {"id": "deepseek-chat", "display_name": "DeepSeek Chat"},
                            {"id": "deepseek-reasoner", "display_name": "DeepSeek Reasoner"},
                        ]
                    raise GeminiError("authentication failed")

            return FakeDetectClient()

        app_mod._make_client = fake_make_client
        try:
            status, data = self.request("/api/settings/detect-key", "POST", {"api_key": "sk-or-v1-1234567890abcdef"})
            self.assertEqual(status, 200)
            self.assertEqual(data["provider"], "openrouter")
            self.assertIn("openrouter", seen)
            self.assertEqual(data["settings"]["provider"], "openrouter")
            self.assertEqual(data["settings"]["provider_label"], "OpenRouter")
            self.assertTrue(data["settings"]["has_key"])
            self.assertIn("openai/gpt-4o-mini", data["settings"]["available_models"])
            self.assertIn(data["settings"]["model"], data["settings"]["available_models"])
            self.assertEqual(self.request("/api/settings/reveal-key")[1]["api_key"], "sk-or-v1-1234567890abcdef")

            seen.clear()
            status, data = self.request("/api/settings/detect-key", "POST", {"api_key": "sk-unknown-key-1234567890"})
            self.assertEqual(status, 200)
            self.assertEqual(data["provider"], "deepseek")
            self.assertEqual(data["settings"]["provider"], "deepseek")
            self.assertEqual(data["settings"]["model"], "deepseek-chat")
            self.assertIn("openai", seen)
            self.assertIn("deepseek", seen)

            status, data = self.request("/api/settings/detect-key", "POST", {"api_key": "bad"})
            self.assertEqual(status, 400)
        finally:
            app_mod._make_client = original

    def test_extra_settings_flags_gamma_key_and_backup_sanitizing(self):
        status, data = self.request("/api/settings", "POST", {
            "auto_read_enabled": True,
            "auto_read_results": False,
            "auto_read_quiz_qa": True,
            "daily_greeting_enabled": False,
            "daily_greeting_date": "2026-12-20",
            "welcome_ack": True,
            "gamma_api_key": "sk-gamma-secret-987654",
        })
        self.assertEqual(status, 200)
        s = data["settings"]
        self.assertTrue(s["auto_read_enabled"])
        self.assertFalse(s["auto_read_results"])
        self.assertTrue(s["auto_read_quiz_qa"])
        self.assertFalse(s["daily_greeting_enabled"])
        self.assertEqual(s["daily_greeting_date"], "2026-12-20")
        self.assertTrue(s["welcome_ack"])
        self.assertEqual(load_config()["daily_greeting_date"], "2026-12-20")
        bad_status, _ = self.request("/api/settings", "POST", {"daily_greeting_date": "not-a-date"})
        self.assertEqual(bad_status, 400)
        self.assertTrue(s["has_gamma_key"])
        self.assertTrue(s["gamma_key_masked"].startswith("sk-g"))
        self.assertNotIn("sk-gamma-secret-987654", json.dumps(data))
        # Backup must not include API keys (neither provider nor Gamma).
        with urllib.request.urlopen(self.base + "/api/backup", timeout=15) as resp:
            zf = zipfile.ZipFile(io.BytesIO(resp.read()))
        backup_cfg = json.loads(zf.read("config.json").decode("utf-8"))
        self.assertEqual(backup_cfg["gamma_api_key"], "")
        self.assertEqual(backup_cfg["api_key"], "")
        status, data = self.request("/api/settings/reset", "POST", {})
        s = data["settings"]
        self.assertFalse(s["welcome_ack"])
        self.assertFalse(s["auto_read_enabled"])
        self.assertTrue(s["auto_read_results"])
        self.assertFalse(s["auto_read_quiz_qa"])
        self.assertTrue(s["daily_greeting_enabled"])
        self.assertEqual(s["daily_greeting_date"], "")
        self.assertFalse(s["has_gamma_key"])

    def test_interactive_chat_uses_interactive_prompt(self):
        import backend.app as app_mod
        self.request("/api/settings", "POST", {"api_key": "AIzaKeyForInteractive"})
        captured = {}

        class FakeClient:
            def stream_content(self, contents, system_prompt=None, on_status=None, **kwargs):
                captured["system"] = system_prompt
                captured["contents"] = contents
                yield "قدم اول: "
                yield "یک مثال بزن."

        original = app_mod._client_from_config
        app_mod._client_from_config = lambda *a, **k: FakeClient()
        try:
            body = json.dumps({"message": "می‌خواهم کسرها را یاد بگیرم", "interactive": True}).encode("utf-8")
            req = urllib.request.Request(self.base + "/api/chat", data=body, headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=15) as resp:
                raw = resp.read().decode("utf-8")
            self.assertIn("قدم اول", raw)
            self.assertIn("یادگیری تعاملی", captured["system"])
        finally:
            app_mod._client_from_config = original

    def test_presentation_and_exam_plan_generation_and_export(self):
        import backend.app as app_mod
        sid = self.upload_source("demo.txt", "گیاهان با نور خورشید غذا می‌سازند.")
        captured = {}

        class FakeClient:
            def generate_json(self, system_prompt, user_prompt, schema):
                captured["system"] = system_prompt
                captured["prompt"] = user_prompt
                props = (schema or {}).get("properties", {})
                if "slides" in props:
                    return {
                        "title": "فتوسنتز",
                        "subtitle": "ارائه آزمایشی",
                        "slides": [
                            {"title": "مقدمه", "bullets": ["گیاهان غذا می‌سازند", "نور خورشید لازم است"], "notes": "نکته ارائه"},
                            {"title": "جمع‌بندی", "bullets": ["فتوسنتز کلید زندگی است"]},
                        ],
                    }
                return {
                    "title": "برنامه امتحان علوم",
                    "exam_date": "2026-12-30",
                    "days": [
                        {"date": "2026-12-26", "title": "مرور مقدمه", "minutes": 40, "tasks": ["خواندن فصل ۱", "ساخت فلش‌کارت"]},
                        {"date": "2026-12-27", "title": "تمرین", "minutes": 45, "tasks": ["حل نمونه سوال"]},
                    ],
                    "tips": ["هر روز ۱۰ دقیقه مرور کن"],
                }

        original = app_mod._client_from_config
        app_mod._client_from_config = lambda *a, **k: FakeClient()
        try:
            status, data = self.request("/api/generate", "POST", {
                "action": "presentation", "source_ids": [sid], "count": 4,
            })
            self.assertEqual(status, 200)
            self.assertEqual(data["type"], "presentation")
            self.assertEqual(data["category"], "presentation")
            self.assertEqual(len(data["presentation"]["slides"]), 2)
            self.assertIn("پاورپوینت", captured["system"])
            self.assertIn("history_id", data)
            status, pres_hist = self.request("/api/studio-results?kind=presentation")
            self.assertEqual(status, 200)
            self.assertEqual(len(pres_hist["results"]), 1)
            self.assertEqual(pres_hist["results"][0]["slide_count"], 2)
            status, pres_detail = self.request(f"/api/studio-results/{pres_hist['results'][0]['id']}")
            self.assertEqual(status, 200)
            self.assertEqual(len(pres_detail["result"]["presentation"]["slides"]), 2)
            status, saved = self.request("/api/presentation/export", "POST", {
                "presentation": data["presentation"], "title": "فتوسنتز", "source_title": "demo",
            })
            self.assertEqual(status, 200)
            self.assertTrue(saved["path"].endswith(".pptx"))
            self.assertTrue(Path(saved["path"]).exists())
            self.assertEqual(Path(saved["path"]).parent, Path(self._tmp.name) / "outputs" / "پاورپوینت‌ها" / "demo")
            from pptx import Presentation as PptxPresentation
            prs = PptxPresentation(saved["path"])
            self.assertEqual(len(prs.slides), 3)  # title + 2 content slides
            all_text = "\n".join(shape.text for slide in prs.slides for shape in slide.shapes if hasattr(shape, "text"))
            self.assertIn("فتوسنتز", all_text)
            self.assertIn("نور خورشید لازم است", all_text)

            future_date = (datetime.now().astimezone().date() + timedelta(days=4)).isoformat()
            status, data = self.request("/api/generate", "POST", {
                "action": "exam_plan", "source_ids": [sid],
                "exam_title": "امتحان علوم", "exam_date": future_date, "daily_minutes": 45,
            })
            self.assertEqual(status, 200)
            self.assertEqual(data["type"], "exam_plan")
            plan = data["plan"]
            self.assertEqual(plan["exam_title"], "امتحان علوم")
            self.assertEqual(plan["exam_date"], future_date)
            self.assertEqual(len(plan["plan"]["days"]), 2)
            self.assertIn("برنامه", captured["system"])
            status, listed = self.request("/api/exam-plans")
            self.assertEqual(status, 200)
            self.assertEqual(len(listed["plans"]), 1)
            status, deleted = self.request(f"/api/exam-plans/{plan['id']}", "DELETE")
            self.assertEqual(status, 200)
            self.assertTrue(deleted["removed"])
            status, listed = self.request("/api/exam-plans")
            self.assertEqual(listed["plans"], [])
            past_date = (datetime.now().astimezone().date() - timedelta(days=1)).isoformat()
            status, data = self.request("/api/generate", "POST", {
                "action": "exam_plan", "source_ids": [sid], "exam_date": past_date,
            })
            self.assertEqual(status, 400)
        finally:
            app_mod._client_from_config = original

    def test_open_url_validation(self):
        import backend.app as app_mod
        calls = []
        original = app_mod.webbrowser.open
        app_mod.webbrowser.open = lambda url: calls.append(url) or True
        try:
            status, data = self.request("/api/open-url", "POST", {"url": "ftp://example.com/x"})
            self.assertEqual(status, 400)
            status, data = self.request("/api/open-url", "POST", {"url": "https://gamma.app/docs/abc"})
            self.assertEqual(status, 200)
            self.assertEqual(calls, ["https://gamma.app/docs/abc"])
        finally:
            app_mod.webbrowser.open = original

    def test_gamma_endpoints_without_key(self):
        status, data = self.request("/api/presentation/gamma/start", "POST", {"source_ids": [1]})
        self.assertEqual(status, 400)
        self.assertIn("گاما", data["error"])
        status, data = self.request("/api/presentation/gamma/status")
        self.assertEqual(status, 200)
        self.assertIn("state", data["status"])

    def test_gamma_start_without_source_allowed(self):
        import backend.presentation as pres
        captured = {}
        original = pres.start_gamma_job

        def fake_start(api_key, prompt, title, num_cards=8, source_title="", proxy="", base_url="", on_complete=None):
            captured.update({
                "api_key": api_key, "prompt": prompt, "title": title,
                "num_cards": num_cards, "source_title": source_title,
            })
            return {"state": "starting", "title": title, "source_title": source_title}

        pres.start_gamma_job = fake_start
        try:
            status, _ = self.request("/api/settings", "POST", {"gamma_api_key": "sk-gamma-test"})
            self.assertEqual(status, 200)
            status, data = self.request("/api/presentation/gamma/start", "POST", {
                "source_ids": [], "instruction": "انقلاب فرانسه", "num_cards": 5,
            })
            self.assertEqual(status, 200)
            self.assertIn("انقلاب فرانسه", captured["prompt"])
            self.assertNotIn("محتوای منبع", captured["prompt"])
            self.assertEqual(captured["source_title"], "بدون منبع")
            self.assertEqual(captured["num_cards"], 5)
            self.assertIn("انقلاب فرانسه", captured["title"])

            status, data = self.request("/api/presentation/gamma/start", "POST", {
                "source_ids": [], "instruction": "",
            })
            self.assertEqual(status, 400)
            self.assertIn("موضوع", data["error"])

            status, data = self.request("/api/presentation/gamma/start", "POST", {
                "source_ids": [], "topic": "سیاره‌های منظومه شمسی", "num_cards": 6,
            })
            self.assertEqual(status, 200)
            self.assertIn("سیاره‌های منظومه شمسی", captured["prompt"])
            self.assertEqual(captured["source_title"], "بدون منبع")
            self.assertEqual(captured["num_cards"], 6)
            self.assertIn("سیاره‌های منظومه شمسی", captured["title"])

            content = base64.b64encode("متن منبع آزمایشی درباره فتوسنتز".encode("utf-8")).decode("ascii")
            status, src = self.request("/api/sources/upload", "POST", {"filename": "notes.md", "content_base64": content})
            self.assertEqual(status, 200)
            sid = src["source"]["id"]
            status, data = self.request("/api/presentation/gamma/start", "POST", {
                "source_ids": [sid], "instruction": "ارائه کلاسی", "num_cards": 4,
            })
            self.assertEqual(status, 200)
            self.assertIn("محتوای منبع", captured["prompt"])
            self.assertEqual(captured["source_title"], "notes")
            self.assertEqual(captured["num_cards"], 4)
        finally:
            pres.start_gamma_job = original

    def test_gamma_completion_saves_history_with_gamma_marker(self):
        import backend.presentation as pres
        original = pres.start_gamma_job

        def fake_start(api_key, prompt, title, num_cards=8, source_title="", proxy="", base_url="", on_complete=None):
            status = {
                "state": "completed", "title": title, "source_title": source_title,
                "generation_id": "gen_test_1",
                "gamma_url": "https://gamma.app/docs/testdeck",
                "export_url": "https://exports.gamma.app/test/deck.pptx",
            }
            if on_complete is not None:
                on_complete(status)
            return status

        pres.start_gamma_job = fake_start
        pres.reset_gamma_job()
        try:
            self.request("/api/settings", "POST", {"gamma_api_key": "sk-gamma-test"})
            status, data = self.request("/api/presentation/gamma/start", "POST", {
                "source_ids": [], "topic": "انقلاب فرانسه", "num_cards": 6,
            })
            self.assertEqual(status, 200)
            status, hist = self.request("/api/studio-results?kind=presentation")
            self.assertEqual(status, 200)
            gamma_items = [r for r in hist["results"] if r.get("gamma")]
            self.assertTrue(gamma_items)
            item = gamma_items[0]
            self.assertTrue(item["gamma"])
            self.assertEqual(item["engine"], "gamma")
            self.assertIn("انقلاب فرانسه", item["title"])
            self.assertEqual(item["slide_count"], 6)
            status, detail = self.request(f"/api/studio-results/{item['id']}")
            deck = detail["result"]["presentation"]
            self.assertTrue(deck.get("gamma"))
            self.assertEqual(deck.get("gamma_url"), "https://gamma.app/docs/testdeck")
            self.assertEqual(deck.get("export_url"), "https://exports.gamma.app/test/deck.pptx")
        finally:
            pres.start_gamma_job = original
            pres.reset_gamma_job()


class AnthropicClientTests(unittest.TestCase):
    def test_generate_stream_list_and_make_client(self):
        from backend.providers import AnthropicClient
        from backend.app import _make_client
        client = _make_client("anthropic", "sk-ant-test-key", "claude-sonnet-4-5")
        self.assertIsInstance(client, AnthropicClient)
        seen = []

        class FakeResponse:
            def __init__(self, body, lines=None):
                self._body = body
                self._lines = lines or []
                self.headers = {"Content-Type": "application/json"}

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return json.dumps(self._body).encode("utf-8")

            def __iter__(self):
                return iter([line.encode("utf-8") for line in self._lines])

        def fake_open(req, model):
            payload = json.loads(req.data.decode("utf-8")) if req.data else {}
            seen.append({"url": req.full_url, "headers": dict(req.headers), "payload": payload})
            if req.full_url.endswith("/messages") and payload.get("stream"):
                events = [
                    'event: content_block_delta\n',
                    'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"سلام "}}\n',
                    'event: content_block_delta\n',
                    'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"دنیا"}}\n',
                ]
                return FakeResponse({}, events)
            if req.full_url.endswith("/messages"):
                return FakeResponse({"content": [{"type": "text", "text": "پاسخ کلود"}]})
            if "/models" in req.full_url:
                return FakeResponse({"data": [{"id": "claude-sonnet-4-5", "display_name": "Claude Sonnet 4.5"},
                                             {"id": "claude-haiku-4-5", "display_name": "Claude Haiku 4.5"}]})
            return FakeResponse({})

        client._open = fake_open  # type: ignore[method-assign]
        text = client.generate_content([{"role": "user", "parts": [{"text": "سلام"}]}],
                                       system_prompt="دستیار", temperature=0.3, max_tokens=100)
        self.assertEqual(text, "پاسخ کلود")
        first = seen[0]
        self.assertTrue(first["url"].endswith("/messages"))
        self.assertEqual(first["headers"].get("X-api-key"), "sk-ant-test-key")
        self.assertEqual(first["headers"].get("Anthropic-version"), "2023-06-01")
        self.assertEqual(first["payload"]["system"], "دستیار")
        self.assertEqual(first["payload"]["model"], "claude-sonnet-4-5")
        streamed = "".join(client.stream_content([{"role": "user", "parts": [{"text": "سلام"}]}]))
        self.assertEqual(streamed, "سلام دنیا")
        models = client.list_models()
        self.assertEqual([m["id"] for m in models], ["claude-sonnet-4-5", "claude-haiku-4-5"])

        json_client = AnthropicClient("sk-ant-test-key", "claude-sonnet-4-5")
        json_client._open = lambda req, model: FakeResponse({"content": [{"type": "text", "text": "{\"ok\": true}"}]})  # type: ignore[method-assign]
        self.assertEqual(json_client.generate_json("sys", "user", {}), {"ok": True})


class PresentationAndUpdaterTests(TempDataMixin, unittest.TestCase):
    def test_gamma_job_lifecycle_with_mock_requests(self):
        import backend.presentation as pres
        calls = []

        def fake_request(method, url, api_key, payload=None, **kwargs):
            calls.append((method, url, payload))
            if method == "POST":
                return {"generationId": "gen_test123", "status": "pending", "warnings": []}
            return {
                "generationId": "gen_test123",
                "status": "completed",
                "gamma": {"gammaId": "g_abc", "gammaUrl": "https://gamma.app/docs/abc123"},
                "exportUrl": "https://exports.gamma.app/abc/deck.pptx",
                "warnings": [],
                "credits": {"deducted": 3, "remaining": 10},
            }

        original = pres._gamma_request
        pres._gamma_request = fake_request
        try:
            pres.cancel_gamma_job()
            time.sleep(0.05)
            pres.reset_gamma_job()
            status = pres.start_gamma_job("sk-gamma-test", "یک ارائه فارسی بساز", "ارائه تست", 6, source_title="demo")
            self.assertIn(status["state"], ("starting", "running", "completed"))
            final = None
            for _ in range(100):
                final = pres.gamma_status()
                if final["state"] in ("completed", "error"):
                    break
                time.sleep(0.05)
            self.assertEqual(final["state"], "completed", final)
            self.assertEqual(final["gamma_url"], "https://gamma.app/docs/abc123")
            self.assertEqual(final["export_url"], "https://exports.gamma.app/abc/deck.pptx")
            create_calls = [c for c in calls if c[0] == "POST"]
            self.assertEqual(create_calls[0][1], f"{pres.GAMMA_API_BASE}/agent/generations")
            self.assertEqual(create_calls[0][2]["format"], "presentation")
            self.assertEqual(create_calls[0][2]["exportAs"], "pptx")
            self.assertEqual(create_calls[0][2]["numCards"], 6)
        finally:
            pres._gamma_request = original
            pres.reset_gamma_job()
            time.sleep(0.05)

    def test_gamma_export_url_validation(self):
        import backend.presentation as pres
        from backend.presentation import GammaError
        self.assertEqual(pres._safe_gamma_export_url("https://exports.gamma.app/a/b.pptx"),
                         "https://exports.gamma.app/a/b.pptx")
        with self.assertRaises(GammaError):
            pres._safe_gamma_export_url("http://exports.gamma.app/a/b.pptx")
        with self.assertRaises(GammaError):
            pres._safe_gamma_export_url("https://evil.example.com/a.pptx")

    def test_update_check_and_download(self):
        import backend.updater as updater
        old_get = updater._github_get
        old_safe = updater._safe_download_url
        try:
            updater._github_get = lambda url, proxy="", timeout=12: {  # type: ignore[assignment]
                "tag_name": "v1.0.0", "name": "LeCat 1.0.0", "body": "نسخه فعلی",
                "html_url": "https://github.com/edi-cu/LeCat/releases/tag/v1.0.0",
                "published_at": "2026-12-20T00:00:00Z",
                "assets": [],
            }
            res = updater.check_updates(force=True)
            self.assertTrue(res["no_release"] is False or res["error"] == "")
            self.assertFalse(res["update_available"])
            self.assertEqual(res["latest_version"], "1.0.0")

            updater._github_get = lambda url, proxy="", timeout=12: {  # type: ignore[assignment]
                "tag_name": "v1.3.3", "name": "LeCat 1.3.3", "body": "تغییرات جدید",
                "html_url": "https://github.com/edi-cu/LeCat/releases/tag/v1.3.3",
                "published_at": "2026-12-25T00:00:00Z",
                "assets": [
                    {"id": 1, "name": "notes.txt", "size": 10, "browser_download_url": "https://github.com/x/notes.txt"},
                    {"id": 2, "name": "LeCat-1.3.3-win64.zip", "size": 123456,
                     "browser_download_url": "https://github.com/edi-cu/LeCat/releases/download/v1.3.3/LeCat-1.3.3-win64.zip",
                     "digest": "sha256:abc"},
                    {"id": 3, "name": "LeCat-Setup-1.3.3.exe", "size": 654321,
                     "browser_download_url": "https://github.com/edi-cu/LeCat/releases/download/v1.3.3/LeCat-Setup-1.3.3.exe",
                     "digest": "sha256:def"},
                ],
            }
            res = updater.check_updates(force=True)
            self.assertTrue(res["update_available"])
            self.assertEqual(res["latest_version"], "1.3.3")
            self.assertEqual(res["recommended_asset"]["name"], "LeCat-Setup-1.3.3.exe")
            self.assertTrue(updater.is_newer("v1.2.0", "1.0.0"))
            self.assertFalse(updater.is_newer("v1.0.0", "1.0.0"))

            def fake_404(url, proxy="", timeout=12):
                raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)

            updater._github_get = fake_404  # type: ignore[assignment]
            res = updater.check_updates(force=True)
            self.assertTrue(res["no_release"])
            self.assertFalse(res["update_available"])
            self.assertIn("منتشر نشده", res["error"])

            # Downloader using a local file:// URL with SHA-256 verification.
            src = Path(self._tmp.name) / "update.bin"
            payload = b"update-payload-" * 12000
            src.write_bytes(payload)
            digest = hashlib.sha256(payload).hexdigest()
            updater._safe_download_url = lambda u: u  # type: ignore[assignment]
            updater.start_download(src.as_uri(), "LeCat-Update-test.zip", expected_size=len(payload), digest="sha256:" + digest)
            final = None
            for _ in range(150):
                final = updater.download_status()
                if final["state"] in ("done", "error"):
                    break
                time.sleep(0.03)
            self.assertEqual(final["state"], "done", final)
            saved = Path(final["path"])
            self.assertTrue(saved.exists())
            self.assertEqual(saved.read_bytes(), payload)
            self.assertEqual(final["sha256"], digest)
            self.assertEqual(saved.parent, updater.updates_dir())

            # Installer flow: setup exe is copied to a detached runner, launched silently,
            # downloaded file is deleted immediately and leftover runner is cleaned on next start.
            updater.reset_download()
            setup_src = Path(self._tmp.name) / "LeCat-Setup-1.2.0.exe"
            setup_payload = b"MZ-fake-installer-" * 500
            setup_src.write_bytes(setup_payload)
            updater.start_download(setup_src.as_uri(), "LeCat-Setup-1.2.0.exe", expected_size=len(setup_payload),
                                   digest="sha256:" + hashlib.sha256(setup_payload).hexdigest())
            final2 = None
            for _ in range(150):
                final2 = updater.download_status()
                if final2["state"] in ("done", "error"):
                    break
                time.sleep(0.03)
            self.assertEqual(final2["state"], "done", final2)
            downloaded_exe = Path(final2["path"])
            launched = []
            orig_popen = updater.subprocess.Popen

            class FakeProc:
                pid = 4242

            def fake_popen(cmd, **kwargs):
                launched.append((cmd, kwargs))
                return FakeProc()

            updater.subprocess.Popen = fake_popen  # type: ignore[assignment]
            try:
                installed = updater.install_downloaded_update()
            finally:
                updater.subprocess.Popen = orig_popen  # type: ignore[assignment]
            self.assertTrue(installed["installing"])
            self.assertTrue(installed["downloaded_removed"])
            self.assertFalse(downloaded_exe.exists())
            self.assertTrue(launched)
            cmd = launched[0][0]
            self.assertIn("/VERYSILENT", cmd)
            self.assertTrue(str(cmd[0]).lower().endswith(".exe"))
            marker = updater.updates_dir() / "install_pending.json"
            self.assertTrue(marker.exists())
            marker_info = json.loads(marker.read_text(encoding="utf-8"))
            runner = Path(marker_info["runner_path"])
            self.assertTrue(runner.exists())
            self.assertEqual(updater.download_status()["state"], "installing")
            updater.cleanup_installed_update(0)
            self.assertFalse(runner.exists())
            self.assertFalse(marker.exists())
        finally:
            updater._github_get = old_get
            updater._safe_download_url = old_safe
            try:
                updater.reset_download()
            except Exception:
                pass


    def test_update_url_redirect_and_install_digest_checks(self):
        import backend.updater as updater
        good = "https://github.com/edi-cu/LeCat/releases/download/v1.3.0/LeCat-Setup-1.3.0.exe"
        self.assertEqual(updater._safe_download_url(good), good)
        for bad in (
            "http://github.com/edi-cu/LeCat/releases/download/v1.3.0/x.exe",
            "https://evil.example/edi-cu/LeCat/releases/download/v1.3.0/x.exe",
            "https://github.com/other/repo/releases/download/v1.3.0/x.exe",
            "https://github.com/edi-cu/LeCat/releases/download/../x.exe",
        ):
            with self.assertRaises(ValueError):
                updater._safe_download_url(bad)
        self.assertEqual(updater._safe_redirect_url("https://objects.githubusercontent.com/asset"),
                         "https://objects.githubusercontent.com/asset")
        for bad in (
            "http://objects.githubusercontent.com/asset",
            "https://evil.example/asset",
            "https://evilgithubusercontent.com/asset",
            "https://github.com.evil.example/asset",
        ):
            with self.assertRaises(ValueError):
                updater._safe_redirect_url(bad)
        with self.assertRaises(ValueError):
            updater.start_download(good, "LeCat-Setup-1.3.0.exe", digest="")

        src = Path(self._tmp.name) / "LeCat-Setup-9.9.9.exe"
        payload = b"MZ-tamper-check-" * 200
        src.write_bytes(payload)
        digest = hashlib.sha256(payload).hexdigest()
        old_safe = updater._safe_download_url
        orig_popen = updater.subprocess.Popen
        launched = []

        class FakeProc:
            pid = 1

        def fake_popen(cmd, **kwargs):
            launched.append(cmd)
            return FakeProc()

        updater._safe_download_url = lambda u: u  # type: ignore[assignment]
        updater.subprocess.Popen = fake_popen  # type: ignore[assignment]
        try:
            updater.reset_download()
            updater.start_download(src.as_uri(), "LeCat-Setup-9.9.9.exe", expected_size=len(payload),
                                   digest="sha256:" + digest)
            final = None
            for _ in range(150):
                final = updater.download_status()
                if final["state"] in ("done", "error"):
                    break
                time.sleep(0.03)
            self.assertEqual(final["state"], "done", final)
            saved = Path(final["path"])
            saved.write_bytes(payload + b"tampered")
            with self.assertRaises(ValueError):
                updater.install_downloaded_update()
            self.assertFalse(launched)
        finally:
            updater._safe_download_url = old_safe
            updater.subprocess.Popen = orig_popen
            try:
                updater.reset_download()
            except Exception:
                pass


class VoiceChatTests(TempDataMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.server = make_server(port=0, web_dir=app_root() / "web", db_path=Path(self._tmp.name) / "voice.db")
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        super().tearDown()

    def request(self, path, method="GET", data=None):
        body = None
        headers = {}
        if data is not None:
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(self.base + path, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def test_clean_transcript(self):
        from backend.stt import clean_transcript
        self.assertEqual(clean_transcript('  «متن: سلام دنیا»  '), "سلام دنیا")
        self.assertEqual(clean_transcript("```\nمتن: این یک تست است.\n```"), "این یک تست است.")
        self.assertEqual(clean_transcript("   "), "")

    def test_transcribe_endpoint_validation_and_success(self):
        import backend.app as app_mod
        status, data = self.request("/api/voice/transcribe", "POST", {})
        self.assertEqual(status, 400)
        self.assertFalse(data.get("ok"))
        status, _ = self.request("/api/voice/transcribe", "POST", {
            "audio_base64": base64.b64encode(b"short").decode("ascii"), "mime": "audio/wav",
        })
        self.assertEqual(status, 400)

        calls = []
        original = app_mod.transcribe_audio
        app_mod.transcribe_audio = lambda raw, mime, cfg, language: (
            calls.append(len(raw)) or "سلام، این یک تست است."
        )
        try:
            wav = b"RIFF" + b"\x00" * 1200
            status, data = self.request("/api/voice/transcribe", "POST", {
                "audio_base64": base64.b64encode(wav).decode("ascii"),
                "mime": "audio/wav", "language": "fa",
            })
            self.assertEqual(status, 200)
            self.assertTrue(data.get("ok"))
            self.assertEqual(data.get("text"), "سلام، این یک تست است.")
            self.assertEqual(calls, [len(wav)])
            status, data = self.request("/api/voice/transcribe", "POST", {
                "audio_base64": "not-base64!!!", "mime": "audio/wav",
            })
            self.assertEqual(status, 400)
        finally:
            app_mod.transcribe_audio = original

    def test_stt_prefers_gemini_key_from_provider_keys(self):
        import backend.stt as stt
        captured = {}

        class FakeGemini:
            def __init__(self, key, model, **kwargs):
                captured["key"] = key
                captured["model"] = model
                captured["timeout"] = kwargs.get("timeout")

            def transcribe_audio(self, audio, mime, language):
                captured["args"] = (audio, mime, language)
                return "  «متن: سلام دنیا»  "

        original = stt.GeminiClient
        stt.GeminiClient = FakeGemini  # type: ignore[assignment]
        try:
            cfg = {
                "provider": "freepi", "api_key": "fp-key",
                "provider_keys": {"gemini": "gem-key"},
                "provider_models": {"gemini": {"model": "gemini-2.5-flash"}},
            }
            text = stt.transcribe_audio(b"RIFFaudio", "audio/wav", cfg, "fa")
            self.assertEqual(text, "سلام دنیا")
            self.assertEqual(captured["key"], "gem-key")
            self.assertEqual(captured["model"], "gemini-2.5-flash")
            self.assertEqual(captured["args"], (b"RIFFaudio", "audio/wav", "fa"))
        finally:
            stt.GeminiClient = original  # type: ignore[assignment]

    def test_stt_falls_back_to_active_whisper_provider(self):
        import backend.stt as stt
        calls = {}

        class FakeWhisper:
            def __init__(self, provider, key, model, **kwargs):
                calls["init"] = (provider, key, model)

            def transcribe_audio(self, audio, mime="audio/wav", filename="speech.wav", model="whisper-1", language="fa"):
                calls["args"] = (audio, mime, model, language)
                return "متن ویسپر"

        original = stt.OpenAICompatClient
        stt.OpenAICompatClient = FakeWhisper  # type: ignore[assignment]
        try:
            cfg = {"provider": "openai", "api_key": "sk-test", "provider_models": {}, "provider_keys": {}}
            text = stt.transcribe_audio(b"RIFFaudio", "audio/wav", cfg, "fa")
            self.assertEqual(text, "متن ویسپر")
            self.assertEqual(calls["init"], ("openai", "sk-test", "whisper-1"))
            self.assertEqual(calls["args"], (b"RIFFaudio", "audio/wav", "whisper-1", "fa"))
        finally:
            stt.OpenAICompatClient = original  # type: ignore[assignment]

    def test_openai_compat_transcribe_multipart(self):
        from backend.providers import OpenAICompatClient
        client = OpenAICompatClient("openai", "sk-test", "whisper-1")
        captured = {}

        class Resp:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return json.dumps({"text": "سلام از ویسپر"}).encode("utf-8")

        def fake_open(req, model):
            captured["url"] = req.full_url
            captured["data"] = req.data
            captured["headers"] = dict(req.headers)
            captured["model"] = model
            return Resp()

        client._open = fake_open  # type: ignore[method-assign]
        out = client.transcribe_audio(b"RIFFdata", "audio/wav", filename="speech.wav", model="whisper-1", language="fa")
        self.assertEqual(out, "سلام از ویسپر")
        self.assertTrue(captured["url"].endswith("/audio/transcriptions"))
        self.assertEqual(captured["model"], "whisper-1")
        headers = {str(k).lower(): v for k, v in captured["headers"].items()}
        self.assertIn("multipart/form-data; boundary=", headers.get("content-type", ""))
        self.assertIn('name="file"; filename="speech.wav"', captured["data"].decode("utf-8", errors="ignore"))
        self.assertIn("RIFFdata", captured["data"].decode("utf-8", errors="ignore"))
        self.assertEqual(headers.get("authorization"), "Bearer sk-test")

    def test_voice_stt_settings_and_status(self):
        from backend import stt as stt_mod
        status, data = self.request("/api/voice/stt/status")
        self.assertEqual(status, 200)
        self.assertEqual(data.get("engine"), "local")
        self.assertFalse(data.get("local", {}).get("installed"))
        legacy_dir = Path(self._tmp.name) / "stt_model" / "vosk-model-small-fa-0.5"
        legacy_dir.mkdir(parents=True, exist_ok=True)
        (legacy_dir / "final.mdl").write_bytes(b"old")
        legacy_zip = Path(self._tmp.name) / "stt_model" / "vosk-model-small-fa-0.5.zip"
        legacy_zip.write_bytes(b"zip")
        status, data = self.request("/api/voice/stt/status")
        self.assertEqual(status, 200)
        self.assertFalse(legacy_dir.exists())
        self.assertFalse(legacy_zip.exists())
        status, data = self.request("/api/settings")
        self.assertEqual(data.get("settings", {}).get("voice_stt_engine"), "local")
        fake_mdl = Path(self._tmp.name) / "stt_model" / stt_mod.TINYASR_MODEL_FOLDER / stt_mod.TINYASR_MODEL_NAME
        fake_mdl.parent.mkdir(parents=True, exist_ok=True)
        fake_mdl.write_bytes(b"fake")
        status, data = self.request("/api/voice/stt/status")
        self.assertEqual(status, 200)
        self.assertEqual(data.get("engine"), "local")
        self.assertTrue(data.get("local", {}).get("installed"))
        status, data = self.request("/api/voice/stt/delete", "POST", {})
        self.assertEqual(status, 200)
        self.assertFalse(data.get("local", {}).get("installed"))
        status, data = self.request("/api/settings")
        self.assertEqual(data.get("settings", {}).get("voice_stt_engine"), "local")

    def test_voice_flag_adds_spoken_chat_note(self):
        import backend.app as app_mod
        self.request("/api/settings", "POST", {"api_key": "AIzaKeyForVoice"})
        captured = {}

        class FakeClient:
            def stream_content(self, contents, system_prompt=None, on_status=None, **kwargs):
                captured["system"] = system_prompt
                yield "سلام! "
                yield "چطوری؟"

        original = app_mod._client_from_config
        app_mod._client_from_config = lambda *a, **k: FakeClient()
        try:
            body = json.dumps({"message": "سلام", "voice": True}, ensure_ascii=False).encode("utf-8")
            req = urllib.request.Request(
                self.base + "/api/chat", data=body,
                headers={"Content-Type": "application/json"}, method="POST",
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                raw = resp.read().decode("utf-8")
            self.assertIn("سلام! ", raw)
            self.assertIn("ویس چت", captured["system"])
            self.assertIn("۱ تا ۳ جمله", captured["system"])
        finally:
            app_mod._client_from_config = original


if __name__ == "__main__":
    unittest.main()
