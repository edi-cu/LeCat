"""SQLite storage for LeCat."""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from .config import data_dir
from .extractor import assess_text_quality


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


# Bumping this re-queues pages that an older local OCR pipeline left empty/failed.
OCR_PIPELINE_VERSION = "ketab-v10-2"


SCHEMA = """
CREATE TABLE IF NOT EXISTS sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    filename TEXT NOT NULL,
    stored_path TEXT NOT NULL,
    kind TEXT NOT NULL,
    pages_count INTEGER NOT NULL DEFAULT 0,
    ok_pages INTEGER NOT NULL DEFAULT 0,
    unreadable_pages TEXT NOT NULL DEFAULT '[]',
    chars INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS source_pages (
    source_id INTEGER NOT NULL,
    page INTEGER NOT NULL,
    text TEXT NOT NULL,
    status TEXT NOT NULL,
    ocr_version TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (source_id, page),
    FOREIGN KEY (source_id) REFERENCES sources(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    summary_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    citations TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS cards (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    front TEXT NOT NULL,
    back TEXT NOT NULL,
    tags TEXT NOT NULL DEFAULT '',
    source_id INTEGER,
    due_at TEXT NOT NULL,
    interval REAL NOT NULL DEFAULT 0,
    ease REAL NOT NULL DEFAULT 2.5,
    reps INTEGER NOT NULL DEFAULT 0,
    lapses INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    FOREIGN KEY (source_id) REFERENCES sources(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS review_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    card_id INTEGER,
    rating TEXT NOT NULL,
    reviewed_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS quiz_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    total INTEGER NOT NULL,
    correct INTEGER NOT NULL,
    percent INTEGER NOT NULL,
    source_title TEXT NOT NULL DEFAULT '',
    details TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS wrong_questions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    question TEXT NOT NULL UNIQUE,
    options TEXT NOT NULL,
    answer_index INTEGER NOT NULL,
    answer_text TEXT NOT NULL DEFAULT '',
    qtype TEXT NOT NULL DEFAULT 'mcq',
    explanation TEXT NOT NULL DEFAULT '',
    times_wrong INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS exam_plans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    exam_title TEXT NOT NULL,
    exam_date TEXT NOT NULL,
    source_title TEXT NOT NULL DEFAULT '',
    plan TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS studio_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    source_title TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL DEFAULT '',
    meta TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    content TEXT NOT NULL DEFAULT '',
    tags TEXT NOT NULL DEFAULT '',
    source_id INTEGER,
    source_title TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (source_id) REFERENCES sources(id) ON DELETE SET NULL
);
"""


class Database:
    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else data_dir() / "lecat.db"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.ensure_schema()

    def ensure_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(SCHEMA)
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(sessions)").fetchall()}
            if "summary" not in cols:
                conn.execute("ALTER TABLE sessions ADD COLUMN summary TEXT NOT NULL DEFAULT ''")
            if "summary_count" not in cols:
                conn.execute("ALTER TABLE sessions ADD COLUMN summary_count INTEGER NOT NULL DEFAULT 0")
            quiz_cols = {r["name"] for r in conn.execute("PRAGMA table_info(quiz_results)").fetchall()}
            if "details" not in quiz_cols:
                conn.execute("ALTER TABLE quiz_results ADD COLUMN details TEXT NOT NULL DEFAULT '[]'")
            if "source_title" not in quiz_cols:
                conn.execute("ALTER TABLE quiz_results ADD COLUMN source_title TEXT NOT NULL DEFAULT ''")
            msg_cols = {r["name"] for r in conn.execute("PRAGMA table_info(messages)").fetchall()}
            if "citations" not in msg_cols:
                conn.execute("ALTER TABLE messages ADD COLUMN citations TEXT NOT NULL DEFAULT '[]'")
            wq_cols = {r["name"] for r in conn.execute("PRAGMA table_info(wrong_questions)").fetchall()}
            if "answer_text" not in wq_cols:
                conn.execute("ALTER TABLE wrong_questions ADD COLUMN answer_text TEXT NOT NULL DEFAULT ''")
            if "qtype" not in wq_cols:
                conn.execute("ALTER TABLE wrong_questions ADD COLUMN qtype TEXT NOT NULL DEFAULT 'mcq'")
            sp_cols = {r["name"] for r in conn.execute("PRAGMA table_info(source_pages)").fetchall()}
            if "ocr_version" not in sp_cols:
                conn.execute("ALTER TABLE source_pages ADD COLUMN ocr_version TEXT NOT NULL DEFAULT ''")
            # Pages that came out empty from an older local OCR build are retried once.
            conn.execute(
                """UPDATE source_pages SET status = 'needs_ocr'
                   WHERE status = 'empty' AND ocr_version != ?
                     AND source_id IN (SELECT id FROM sources WHERE kind = 'pdf')""",
                (OCR_PIPELINE_VERSION,),
            )
            # One-time re-check of already accepted PDF text layers with the
            # improved gibberish detector (e.g. scanned books with a garbage
            # embedded OCR layer that older builds treated as readable).
            try:
                user_version = conn.execute("PRAGMA user_version").fetchone()[0]
            except Exception:
                user_version = 0
            if user_version < 3:
                old_pages = conn.execute(
                    """SELECT p.source_id, p.page, p.text FROM source_pages p
                       JOIN sources s ON s.id = p.source_id
                       WHERE s.kind = 'pdf' AND p.status = 'ok'"""
                ).fetchall()
                for row in old_pages:
                    if not assess_text_quality(row["text"] or "")["ok"]:
                        conn.execute(
                            "UPDATE source_pages SET status = 'needs_ocr' WHERE source_id = ? AND page = ?",
                            (row["source_id"], row["page"]),
                        )
                conn.execute("PRAGMA user_version = 3")
            pdf_ids = [r["id"] for r in conn.execute("SELECT id FROM sources WHERE kind = 'pdf'").fetchall()]
            for sid in pdf_ids:
                rows = conn.execute(
                    "SELECT page, text, status FROM source_pages WHERE source_id = ? ORDER BY page", (sid,)
                ).fetchall()
                unreadable = [{"page": r["page"], "status": r["status"]} for r in rows if r["status"] != "ok"]
                conn.execute(
                    "UPDATE sources SET pages_count = ?, ok_pages = ?, unreadable_pages = ?, chars = ? WHERE id = ?",
                    (
                        len(rows),
                        sum(1 for r in rows if r["status"] == "ok"),
                        json.dumps(unreadable, ensure_ascii=False),
                        sum(len(r["text"] or "") for r in rows),
                        sid,
                    ),
                )

    @contextmanager
    def _connect(self):
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    # ---------------- sources ----------------
    def add_source(self, meta: dict, pages: Iterable[dict]) -> dict:
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """INSERT INTO sources
                   (title, filename, stored_path, kind, pages_count, ok_pages,
                    unreadable_pages, chars, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    meta["title"],
                    meta["filename"],
                    meta["stored_path"],
                    meta["kind"],
                    meta["pages_count"],
                    meta["ok_pages"],
                    json.dumps(meta.get("unreadable_pages", []), ensure_ascii=False),
                    meta["chars"],
                    now_iso(),
                ),
            )
            source_id = cur.lastrowid
            conn.executemany(
                "INSERT INTO source_pages (source_id, page, text, status) VALUES (?, ?, ?, ?)",
                [(source_id, p["page"], p["text"], p["status"]) for p in pages],
            )
            row = conn.execute("SELECT * FROM sources WHERE id = ?", (source_id,)).fetchone()
            return self._source_row(row)

    @staticmethod
    def _source_row(row: sqlite3.Row) -> dict:
        d = dict(row)
        try:
            d["unreadable_pages"] = json.loads(d.get("unreadable_pages") or "[]")
        except Exception:
            d["unreadable_pages"] = []
        return d

    def list_sources(self) -> list[dict]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM sources ORDER BY created_at DESC, id DESC"
            ).fetchall()
            return [self._source_row(r) for r in rows]

    def get_source(self, source_id: int, with_pages: bool = False) -> dict | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM sources WHERE id = ?", (source_id,)).fetchone()
            if not row:
                return None
            src = self._source_row(row)
            if with_pages:
                pages = conn.execute(
                    "SELECT page, text, status FROM source_pages WHERE source_id = ? ORDER BY page",
                    (source_id,),
                ).fetchall()
                src["pages"] = [dict(p) for p in pages]
            return src

    def get_source_text(self, source_id: int) -> str:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT page, text, status FROM source_pages WHERE source_id = ? ORDER BY page",
                (source_id,),
            ).fetchall()
        parts = []
        for r in rows:
            suffix = "" if r["status"] == "ok" else f" [{r['status']}]"
            parts.append(f"--- صفحه/بخش {r['page']}{suffix} ---\n{r['text']}")
        return "\n\n".join(parts)

    def delete_source(self, source_id: int) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM sources WHERE id = ?", (source_id,))

    def get_pages(self, source_id: int) -> list[dict]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT page, text, status FROM source_pages WHERE source_id = ? ORDER BY page",
                (source_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_pages_needing_ocr(self, source_id: int) -> list[dict]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT page, text, status FROM source_pages WHERE source_id = ? AND status = 'needs_ocr' ORDER BY page",
                (source_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def update_page_text(self, source_id: int, page: int, text: str, status: str = "ok",
                         ocr_version: str | None = None) -> None:
        with self._lock, self._connect() as conn:
            if ocr_version is None:
                conn.execute(
                    "UPDATE source_pages SET text = ?, status = ? WHERE source_id = ? AND page = ?",
                    (text, status, source_id, page),
                )
            else:
                conn.execute(
                    "UPDATE source_pages SET text = ?, status = ?, ocr_version = ? WHERE source_id = ? AND page = ?",
                    (text, status, ocr_version, source_id, page),
                )

    def refresh_source_stats(self, source_id: int) -> dict | None:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT page, text, status FROM source_pages WHERE source_id = ? ORDER BY page",
                (source_id,),
            ).fetchall()
            pages_count = len(rows)
            ok_pages = sum(1 for r in rows if r["status"] == "ok")
            unreadable = [
                {"page": r["page"], "status": r["status"]}
                for r in rows if r["status"] != "ok"
            ]
            chars = sum(len(r["text"] or "") for r in rows)
            conn.execute(
                """UPDATE sources SET pages_count = ?, ok_pages = ?, unreadable_pages = ?,
                   chars = ? WHERE id = ?""",
                (pages_count, ok_pages, json.dumps(unreadable, ensure_ascii=False), chars, source_id),
            )
        return self.get_source(source_id)

    # ---------------- sessions & messages ----------------
    def create_session(self, title: str = "") -> dict:
        ts = now_iso()
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO sessions (title, created_at, updated_at) VALUES (?, ?, ?)",
                (title, ts, ts),
            )
            sid = cur.lastrowid
            return {"id": sid, "title": title, "created_at": ts, "updated_at": ts}

    def list_sessions(self) -> list[dict]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """SELECT s.*, (SELECT content FROM messages m WHERE m.session_id = s.id
                                ORDER BY m.id DESC LIMIT 1) AS last_message,
                          (SELECT COUNT(*) FROM messages m WHERE m.session_id = s.id) AS message_count
                   FROM sessions s ORDER BY s.updated_at DESC, s.id DESC"""
            ).fetchall()
            return [dict(r) for r in rows]

    def get_session(self, session_id: int) -> dict | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
            return dict(row) if row else None

    def get_messages(self, session_id: int) -> list[dict]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT id, role, content, citations, created_at FROM messages WHERE session_id = ? ORDER BY id",
                (session_id,),
            ).fetchall()
            result = []
            for row in rows:
                item = dict(row)
                try:
                    cits = json.loads(item.get("citations") or "[]")
                    item["citations"] = cits if isinstance(cits, list) else []
                except Exception:
                    item["citations"] = []
                result.append(item)
            return result

    def add_message(self, session_id: int, role: str, content: str,
                    citations: list[dict] | None = None) -> dict:
        ts = now_iso()
        cits = citations if isinstance(citations, list) else []
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO messages (session_id, role, content, citations, created_at) VALUES (?, ?, ?, ?, ?)",
                (session_id, role, content, json.dumps(cits, ensure_ascii=False), ts),
            )
            conn.execute("UPDATE sessions SET updated_at = ? WHERE id = ?", (ts, session_id))
            return {"id": cur.lastrowid, "session_id": session_id, "role": role,
                    "content": content, "citations": cits, "created_at": ts}

    def update_session_title(self, session_id: int, title: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("UPDATE sessions SET title = ? WHERE id = ?", (title, session_id))

    def rename_session(self, session_id: int, title: str) -> dict | None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE sessions SET title = ?, updated_at = ? WHERE id = ?",
                (title, now_iso(), session_id),
            )
            row = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
            return dict(row) if row else None

    def update_session_summary(self, session_id: int, summary: str, message_count: int) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE sessions SET summary = ?, summary_count = ? WHERE id = ?",
                (summary, int(message_count), session_id),
            )

    def delete_session(self, session_id: int) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))

    # ---------------- cards ----------------
    def add_card(self, front: str, back: str, tags: str = "", source_id: int | None = None) -> dict:
        ts = now_iso()
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """INSERT INTO cards (front, back, tags, source_id, due_at, created_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (front, back, tags, source_id, ts, ts),
            )
            row = conn.execute("SELECT * FROM cards WHERE id = ?", (cur.lastrowid,)).fetchone()
            return dict(row)

    def add_cards(self, items: list[dict], source_id: int | None = None) -> list[dict]:
        created = []
        for item in items:
            front = str(item.get("front") or "").strip()
            back = str(item.get("back") or "").strip()
            if not front or not back:
                continue
            tags = item.get("tags") or ""
            if isinstance(tags, (list, tuple)):
                tags = ", ".join(str(t) for t in tags)
            created.append(self.add_card(front, back, str(tags), source_id))
        return created

    def list_cards(self) -> list[dict]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT * FROM cards ORDER BY due_at, id").fetchall()
            return [dict(r) for r in rows]

    def get_card(self, card_id: int) -> dict | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM cards WHERE id = ?", (card_id,)).fetchone()
            return dict(row) if row else None

    def update_card(self, card_id: int, fields: dict) -> dict | None:
        if not fields:
            return self.get_card(card_id)
        keys = list(fields.keys())
        values = [fields[k] for k in keys]
        sets = ", ".join(f"{k} = ?" for k in keys)
        with self._lock, self._connect() as conn:
            conn.execute(f"UPDATE cards SET {sets} WHERE id = ?", (*values, card_id))
            row = conn.execute("SELECT * FROM cards WHERE id = ?", (card_id,)).fetchone()
            return dict(row) if row else None

    def delete_card(self, card_id: int) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM cards WHERE id = ?", (card_id,))

    def card_due_dates(self) -> list[str]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT due_at FROM cards").fetchall()
            return [str(r["due_at"]) for r in rows]

    def cards_stats(self) -> dict:
        now = now_iso()
        with self._lock, self._connect() as conn:
            total = conn.execute("SELECT COUNT(*) FROM cards").fetchone()[0]
            due = conn.execute("SELECT COUNT(*) FROM cards WHERE due_at <= ?", (now,)).fetchone()[0]
            learned = conn.execute("SELECT COUNT(*) FROM cards WHERE reps > 0").fetchone()[0]
        return {"total": total, "due": due, "learned": learned}

    # ---------------- data management ----------------
    def data_stats(self) -> dict:
        with self._lock, self._connect() as conn:
            return {
                "sources": conn.execute("SELECT COUNT(*) FROM sources").fetchone()[0],
                "cards": conn.execute("SELECT COUNT(*) FROM cards").fetchone()[0],
                "sessions": conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0],
                "notes": conn.execute("SELECT COUNT(*) FROM notes").fetchone()[0],
            }

    def clear_sources(self) -> list[str]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT stored_path FROM sources").fetchall()
            conn.execute("DELETE FROM sources")
            return [r["stored_path"] for r in rows if r["stored_path"]]

    def clear_cards(self) -> int:
        with self._lock, self._connect() as conn:
            count = conn.execute("SELECT COUNT(*) FROM cards").fetchone()[0]
            conn.execute("DELETE FROM cards")
            return count

    def clear_sessions(self) -> int:
        with self._lock, self._connect() as conn:
            count = conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
            conn.execute("DELETE FROM sessions")
            return count

    # ---------------- review log & progress ----------------
    def record_review(self, card_id: int, rating: str, when: str | None = None) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO review_log (card_id, rating, reviewed_at) VALUES (?, ?, ?)",
                (card_id, str(rating), when or now_iso()),
            )

    def review_history(self) -> list[dict]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT id, card_id, rating, reviewed_at FROM review_log ORDER BY reviewed_at"
            ).fetchall()
            return [dict(r) for r in rows]

    def clear_reviews(self) -> int:
        with self._lock, self._connect() as conn:
            count = conn.execute("SELECT COUNT(*) FROM review_log").fetchone()[0]
            conn.execute("DELETE FROM review_log")
            return count

    # ---------------- quizzes & wrong-question bank ----------------
    def add_quiz_result(
        self,
        title: str,
        total: int,
        correct: int,
        wrong_questions: list[dict] | None = None,
        correct_questions: list[str] | None = None,
        details: list[dict] | None = None,
        source_title: str = "",
    ) -> dict:
        ts = now_iso()
        total = max(0, int(total))
        correct = max(0, min(total, int(correct)))
        percent = round((correct / total) * 100) if total else 0
        clean_details = details if isinstance(details, list) else []
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """INSERT INTO quiz_results
                   (title, total, correct, percent, source_title, details, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (str(title or "آزمون"), total, correct, percent, str(source_title or "").strip(),
                 json.dumps(clean_details[:200], ensure_ascii=False), ts),
            )
            result_id = cur.lastrowid
            for q in wrong_questions or []:
                question = str(q.get("question") or "").strip()
                if not question:
                    continue
                qtype = str(q.get("type") or "mcq").strip().lower()
                if qtype in ("multiple_choice", "true_false", "tf"):
                    qtype = "mcq" if qtype == "multiple_choice" else "true_false"
                answer_text = str(q.get("answer_text") or q.get("answer") or "").strip()
                if qtype == "true_false" and not answer_text:
                    answer_text = "درست" if int(q.get("answer_index") or 0) == 0 else "غلط"
                if qtype in ("mcq", "true_false"):
                    try:
                        options = q.get("options") or (["درست", "غلط"] if qtype == "true_false" else [])
                        answer_index = int(q.get("answer_index"))
                    except (TypeError, ValueError):
                        continue
                    if not isinstance(options, list) or answer_index < 0 or answer_index >= len(options):
                        continue
                    if not answer_text:
                        answer_text = str(options[answer_index])
                else:
                    if not answer_text:
                        continue
                    options = []
                    answer_index = -1
                existing = conn.execute(
                    "SELECT id, times_wrong FROM wrong_questions WHERE question = ?", (question,)
                ).fetchone()
                if existing:
                    conn.execute(
                        "UPDATE wrong_questions SET times_wrong = times_wrong + 1, options = ?, answer_index = ?, answer_text = ?, qtype = ?, explanation = ?, updated_at = ? WHERE id = ?",
                        (json.dumps(options, ensure_ascii=False), answer_index, answer_text, qtype,
                         str(q.get("explanation") or ""), ts, existing["id"]),
                    )
                else:
                    conn.execute(
                        """INSERT INTO wrong_questions
                           (question, options, answer_index, answer_text, qtype, explanation, times_wrong, created_at, updated_at)
                           VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?)""",
                        (question, json.dumps(options, ensure_ascii=False), answer_index, answer_text, qtype,
                         str(q.get("explanation") or ""), ts, ts),
                    )
            for text in correct_questions or []:
                question = str(text or "").strip()
                if question:
                    conn.execute("DELETE FROM wrong_questions WHERE question = ?", (question,))
            row = conn.execute(
                "SELECT id, title, total, correct, percent, source_title, created_at FROM quiz_results WHERE id = ?",
                (result_id,),
            ).fetchone()
            return dict(row)

    def quiz_results(self, limit: int = 20) -> list[dict]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """SELECT id, title, total, correct, percent, source_title, created_at
                   FROM quiz_results ORDER BY created_at DESC, id DESC LIMIT ?""",
                (int(limit),),
            ).fetchall()
            return [dict(r) for r in rows]

    def quiz_result(self, result_id: int) -> dict | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM quiz_results WHERE id = ?", (result_id,)).fetchone()
        if not row:
            return None
        item = dict(row)
        try:
            item["details"] = json.loads(item.get("details") or "[]")
        except Exception:
            item["details"] = []
        return item

    def delete_quiz_result(self, result_id: int) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM quiz_results WHERE id = ?", (int(result_id),))
            return cur.rowcount > 0

    def quiz_stats(self) -> dict:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS count, COALESCE(AVG(percent), 0) AS avg_percent FROM quiz_results"
            ).fetchone()
            return {
                "count": int(row["count"] or 0),
                "avg_percent": round(float(row["avg_percent"] or 0), 1),
            }

    def list_wrong_questions(self) -> list[dict]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM wrong_questions ORDER BY updated_at DESC, id DESC"
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            try:
                item["options"] = json.loads(item.get("options") or "[]")
            except Exception:
                item["options"] = []
            result.append(item)
        return result

    def delete_wrong_question(self, question_id: int) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM wrong_questions WHERE id = ?", (question_id,))

    def clear_wrong_questions(self) -> int:
        with self._lock, self._connect() as conn:
            count = conn.execute("SELECT COUNT(*) FROM wrong_questions").fetchone()[0]
            conn.execute("DELETE FROM wrong_questions")
            return count

    def clear_quiz_results(self) -> int:
        with self._lock, self._connect() as conn:
            count = conn.execute("SELECT COUNT(*) FROM quiz_results").fetchone()[0]
            conn.execute("DELETE FROM quiz_results")
            return count

    def _exam_plan_row(self, row) -> dict:
        try:
            plan_data = json.loads(row["plan"] or "{}")
        except Exception:
            plan_data = {}
        return {
            "id": row["id"],
            "exam_title": row["exam_title"],
            "exam_date": row["exam_date"],
            "source_title": row["source_title"],
            "plan": plan_data,
            "created_at": row["created_at"],
        }

    def add_exam_plan(self, exam_title: str, exam_date: str, plan: dict,
                      source_title: str = "") -> dict:
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO exam_plans (exam_title, exam_date, source_title, plan, created_at) VALUES (?, ?, ?, ?, ?)",
                (str(exam_title or "").strip(), str(exam_date or "").strip(), str(source_title or "").strip(),
                 json.dumps(plan or {}, ensure_ascii=False), now_iso()),
            )
            row = conn.execute("SELECT * FROM exam_plans WHERE id = ?", (cur.lastrowid,)).fetchone()
            return self._exam_plan_row(row)

    def list_exam_plans(self, limit: int = 30) -> list[dict]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT * FROM exam_plans ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
            return [self._exam_plan_row(row) for row in rows]

    def get_exam_plan(self, plan_id: int) -> dict | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM exam_plans WHERE id = ?", (plan_id,)).fetchone()
            return self._exam_plan_row(row) if row else None

    def delete_exam_plan(self, plan_id: int) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM exam_plans WHERE id = ?", (plan_id,))
            return cur.rowcount > 0

    def clear_exam_plans(self) -> int:
        with self._lock, self._connect() as conn:
            count = conn.execute("SELECT COUNT(*) FROM exam_plans").fetchone()[0]
            conn.execute("DELETE FROM exam_plans")
            return count

    # ---------------- saved studio results (summary/translation/study guide/presentation/podcast) ----------------
    STUDIO_KINDS = ("summary", "translation", "study_guide", "presentation", "podcast")

    def _studio_row(self, row, include_content: bool = False) -> dict:
        try:
            meta = json.loads(row["meta"] or "{}")
            if not isinstance(meta, dict):
                meta = {}
        except Exception:
            meta = {}
        item = {
            "id": row["id"],
            "kind": row["kind"],
            "title": row["title"],
            "source_title": row["source_title"],
            "created_at": row["created_at"],
            "category": str(meta.get("category") or ""),
            "language": str(meta.get("language") or ""),
            "target_code": str(meta.get("target_code") or ""),
            "slide_count": int(meta.get("slide_count") or 0),
            "line_count": int(meta.get("line_count") or 0),
            "speaker_names": [str(n) for n in meta.get("speaker_names") or [] if str(n).strip()],
            "gamma": bool(meta.get("gamma")),
            "engine": str(meta.get("engine") or ""),
        }
        if include_content:
            if row["kind"] == "presentation":
                try:
                    item["presentation"] = json.loads(row["content"] or "{}")
                except Exception:
                    item["presentation"] = {}
            elif row["kind"] == "podcast":
                try:
                    podcast = json.loads(row["content"] or "{}")
                except Exception:
                    podcast = {}
                item["podcast"] = podcast if isinstance(podcast, dict) else {}
            else:
                item["markdown"] = row["content"] or ""
                item["content"] = row["content"] or ""
        return item

    def add_studio_result(self, kind: str, title: str, source_title: str,
                          content, meta: dict | None = None) -> dict:
        kind = str(kind or "").strip().lower()
        if kind not in self.STUDIO_KINDS:
            raise ValueError("نوع خروجی ذخیره‌شده نامعتبر است.")
        if isinstance(content, (dict, list)):
            content_text = json.dumps(content, ensure_ascii=False)
        else:
            content_text = str(content or "")
        meta_text = json.dumps(meta if isinstance(meta, dict) else {}, ensure_ascii=False)
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO studio_results (kind, title, source_title, content, meta, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (kind, str(title or "").strip() or "خروجی", str(source_title or "").strip(),
                 content_text, meta_text, now_iso()),
            )
            row = conn.execute("SELECT * FROM studio_results WHERE id = ?", (cur.lastrowid,)).fetchone()
            return self._studio_row(row, include_content=True)

    def list_studio_results(self, kind: str | None = None, limit: int = 50) -> list[dict]:
        with self._lock, self._connect() as conn:
            if kind:
                rows = conn.execute(
                    "SELECT * FROM studio_results WHERE kind = ? ORDER BY id DESC LIMIT ?",
                    (str(kind).strip().lower(), int(limit)),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM studio_results ORDER BY id DESC LIMIT ?", (int(limit),),
                ).fetchall()
        return [self._studio_row(row, include_content=False) for row in rows]

    def get_studio_result(self, result_id: int) -> dict | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM studio_results WHERE id = ?", (int(result_id),)).fetchone()
        return self._studio_row(row, include_content=True) if row else None

    def delete_studio_result(self, result_id: int) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM studio_results WHERE id = ?", (int(result_id),))
            return cur.rowcount > 0

    def clear_studio_results(self, kind: str | None = None) -> int:
        with self._lock, self._connect() as conn:
            if kind:
                k = str(kind).strip().lower()
                count = conn.execute("SELECT COUNT(*) FROM studio_results WHERE kind = ?", (k,)).fetchone()[0]
                conn.execute("DELETE FROM studio_results WHERE kind = ?", (k,))
            else:
                count = conn.execute("SELECT COUNT(*) FROM studio_results").fetchone()[0]
                conn.execute("DELETE FROM studio_results")
            return count

    # ---------------- notebook / notes ----------------
    def list_notes(self, query: str = "") -> list[dict]:
        q = str(query or "").strip().lower()
        with self._lock, self._connect() as conn:
            if q:
                like = f"%{q}%"
                rows = conn.execute(
                    """SELECT * FROM notes
                       WHERE lower(title) LIKE ? OR lower(content) LIKE ? OR lower(tags) LIKE ? OR lower(source_title) LIKE ?
                       ORDER BY updated_at DESC, id DESC""",
                    (like, like, like, like),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM notes ORDER BY updated_at DESC, id DESC").fetchall()
            return [dict(r) for r in rows]

    def get_note(self, note_id: int) -> dict | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM notes WHERE id = ?", (int(note_id),)).fetchone()
            return dict(row) if row else None

    def add_note(self, title: str, content: str = "", tags: str = "",
                 source_id: int | None = None, source_title: str = "") -> dict:
        ts = now_iso()
        sid = int(source_id) if source_id else None
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """INSERT INTO notes (title, content, tags, source_id, source_title, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (str(title or "").strip() or "یادداشت", str(content or ""), str(tags or "").strip(),
                 sid, str(source_title or "").strip(), ts, ts),
            )
            row = conn.execute("SELECT * FROM notes WHERE id = ?", (cur.lastrowid,)).fetchone()
            return dict(row)

    def update_note(self, note_id: int, title: str, content: str, tags: str = "",
                    source_id: int | None = None, source_title: str = "") -> dict | None:
        ts = now_iso()
        sid = int(source_id) if source_id else None
        with self._lock, self._connect() as conn:
            conn.execute(
                """UPDATE notes SET title = ?, content = ?, tags = ?, source_id = ?, source_title = ?, updated_at = ?
                   WHERE id = ?""",
                (str(title or "").strip() or "یادداشت", str(content or ""), str(tags or "").strip(),
                 sid, str(source_title or "").strip(), ts, int(note_id)),
            )
            row = conn.execute("SELECT * FROM notes WHERE id = ?", (int(note_id),)).fetchone()
            return dict(row) if row else None

    def delete_note(self, note_id: int) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM notes WHERE id = ?", (int(note_id),))
            return cur.rowcount > 0

    def clear_notes(self) -> int:
        with self._lock, self._connect() as conn:
            count = conn.execute("SELECT COUNT(*) FROM notes").fetchone()[0]
            conn.execute("DELETE FROM notes")
            return count
