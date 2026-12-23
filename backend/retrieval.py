"""Lightweight keyword retrieval for source-grounded chat.

For large sources we avoid sending every page on every message. Instead the
pages that best match the user's question are selected within a bounded
character budget, while small sources are still sent in full.
"""

from __future__ import annotations

import re

_PERSIAN_STOPWORDS = {
    "از", "به", "در", "با", "که", "برای", "این", "آن", "را", "و", "یا", "تا", "هم",
    "من", "تو", "او", "ما", "شما", "آنها", "ایشان", "چه", "چی", "چرا", "چگونه",
    "چطور", "کجا", "کی", "است", "هست", "نیست", "بود", "شود", "میشود", "شوند",
    "میشوند", "شد", "کرد", "کند", "میکند", "کن", "کنم", "کنی", "کنید", "بکن",
    "یک", "هر", "بر", "اگر", "اما", "ولی", "یا", "درباره", "روی", "بین", "بعد",
    "قبل", "میخواهم", "میخوام", "بگو", "بگویید", "توضیح", "بده", "بدهید", "لطفا",
    "کمک", "چیه", "چیست", "دارد", "دارند", "باشد", "باشه", "بله", "نه", "خیلی",
    "بیشتر", "کمی", "الان", "حالا", "اینکه", "آنکه", "مثل", "مانند", "طور",
    "مورد", "فقط", "همه", "هیچ", "دیگر", "باز", "دوباره", "شود", "کردم",
    "این", "یک", "های", "ها", "ای", "ی", "هایم", "مان", "تان", "شان", "اش",
}

_ENGLISH_STOPWORDS = {
    "the", "a", "an", "and", "or", "of", "to", "in", "on", "for", "is", "are",
    "was", "were", "be", "this", "that", "it", "with", "as", "at", "by", "from",
    "what", "why", "how", "explain", "please", "me", "my", "can", "you", "do",
}


def normalize_text(text: str) -> str:
    text = (text or "").lower()
    text = text.replace("ي", "ی").replace("ك", "ک").replace("ة", "ه")
    text = text.replace("\u200c", " ")
    text = re.sub(r"[\u064B-\u065f\u0670\u0654]", "", text)
    text = re.sub(r"[^\w\u0600-\u06FF]+", " ", text, flags=re.UNICODE)
    return re.sub(r"\s+", " ", text).strip()


def tokenize(text: str) -> list[str]:
    tokens = []
    for token in normalize_text(text).split():
        if len(token) < 2:
            continue
        if token.isdigit():
            continue
        if token in _PERSIAN_STOPWORDS or token in _ENGLISH_STOPWORDS:
            continue
        tokens.append(token)
    return tokens


def _page_score(page_tokens: list[str], query_tokens: set[str]) -> int:
    if not page_tokens or not query_tokens:
        return 0
    hits = sum(1 for tok in page_tokens if tok in query_tokens)
    return hits


def build_chat_context(
    sources: list[dict],
    query: str,
    max_chars: int = 18000,
    full_source_threshold: int = 16000,
) -> tuple[str, dict]:
    """Return a formatted context block and some simple retrieval stats.

    Each source item: {"title": str, "pages": [{"page": int, "text": str, "status": str}]}
    """
    total_chars = sum(
        len(p.get("text") or "") for src in sources for p in src.get("pages", [])
    )
    total_pages = sum(len(src.get("pages", [])) for src in sources)
    query_tokens = set(tokenize(query))

    include_all = total_chars <= full_source_threshold
    selected: list[tuple[dict, dict]] = []
    if include_all:
        for src in sources:
            for page in src.get("pages", []):
                selected.append((src, page))
    else:
        scored: list[tuple[int, int, dict, dict]] = []
        order = 0
        for src in sources:
            for page in src.get("pages", []):
                text = page.get("text") or ""
                if page.get("status") == "ok" and text.strip():
                    score = _page_score(tokenize(text), query_tokens)
                else:
                    score = 0
                scored.append((score, order, src, page))
                order += 1
        positive = sorted(
            [row for row in scored if row[0] > 0],
            key=lambda r: (-r[0], r[1]),
        )
        used = 0
        chosen_order: set[int] = set()
        for score, idx, src, page in positive:
            text = page.get("text") or ""
            if used + len(text) > max_chars and selected:
                continue
            selected.append((src, page))
            chosen_order.add(idx)
            used += len(text) + 40
            if used >= max_chars:
                break

        # Fallback: for generic queries (e.g. "این بخش را توضیح بده") or when
        # the matching pages are too few, include the opening pages as well.
        if len(selected) < 2 or used < max_chars * 0.55:
            for score, idx, src, page in scored:
                if idx in chosen_order:
                    continue
                text = page.get("text") or ""
                if not text.strip():
                    continue
                if used + len(text) > max_chars and selected:
                    continue
                selected.append((src, page))
                chosen_order.add(idx)
                used += len(text) + 40
                if used >= max_chars or len(selected) >= max(2, total_pages):
                    break

    # Keep original source/page ordering for readability.
    order_map = {id(page): i for i, (_, page) in enumerate(selected)}
    blocks_by_source: dict[int, list[dict]] = {}
    source_lookup: dict[int, dict] = {}
    for src, page in selected:
        sid = id(src)
        source_lookup[sid] = src
        blocks_by_source.setdefault(sid, []).append(page)

    blocks: list[str] = []
    for sid, src in source_lookup.items():
        pages = sorted(blocks_by_source[sid], key=lambda p: p.get("page", 0))
        if not pages:
            continue
        lines = [f"### منبع: {src.get('title') or 'منبع'}"]
        for page in pages:
            status = page.get("status") or "ok"
            text = (page.get("text") or "").strip()
            if not text:
                continue
            label = f"[صفحه/بخش {page.get('page')}]"
            if status != "ok":
                label += f" [{status}]"
            lines.append(label)
            lines.append(text)
        # Mention unreadable pages explicitly when the source has any.
        bad = [
            p for p in src.get("pages", [])
            if p.get("status") not in (None, "ok")
        ]
        if bad:
            pages_txt = "، ".join(str(p.get("page")) for p in bad)
            lines.append(f"[توجه: صفحات/بخشهای {pages_txt} ناخوانا یا اسکن‌شده هستند و متنی از آن‌ها در دسترس نیست.]")
        blocks.append("\n".join(lines))

    context = "\n\n".join(blocks) if blocks else "هیچ متنی از منابع انتخاب‌شده در دسترس نیست."
    citations = []
    for src, page in selected[:8]:
        text = (page.get("text") or "").strip()
        if not text:
            continue
        snippet = " ".join(text.split())[:320]
        citations.append({
            "source_id": src.get("id"),
            "source_title": src.get("title") or "منبع",
            "page": page.get("page"),
            "snippet": snippet,
        })
    info = {
        "total_pages": total_pages,
        "selected_pages": len(selected),
        "chars": sum(len(p.get("text") or "") for _, p in selected),
        "mode": "full" if include_all else "retrieval",
        "citations": citations,
    }
    return context, info
