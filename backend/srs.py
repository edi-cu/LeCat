"""Spaced-repetition scheduling (SM-2 style) for LeCat flashcards."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

RATINGS = {"again": 1, "hard": 2, "good": 3, "easy": 4}


def _to_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat()


def review_card(card: dict, rating: str | int, now: datetime | None = None) -> dict:
    """Return updated scheduling fields for a card after a review.

    rating: again | hard | good | easy (or 1..4).
    """
    if isinstance(rating, str):
        key = rating.lower().strip()
        if key not in RATINGS:
            raise ValueError("invalid rating")
        value = RATINGS[key]
    else:
        value = int(rating)
        if value not in (1, 2, 3, 4):
            raise ValueError("invalid rating")

    now = now or datetime.now(timezone.utc)
    interval = float(card.get("interval") or 0)
    ease = float(card.get("ease") or 2.5)
    reps = int(card.get("reps") or 0)
    lapses = int(card.get("lapses") or 0)

    if value == 1:  # again
        reps = 0
        lapses += 1
        ease = max(1.3, ease - 0.2)
        interval = 0
        due = now + timedelta(minutes=10)
    elif value == 2:  # hard
        ease = max(1.3, ease - 0.15)
        reps += 1
        interval = max(1.0, interval * 1.2) if interval > 0 else 1.0
        due = now + timedelta(days=interval)
    elif value == 3:  # good
        reps += 1
        if interval <= 0:
            interval = 1.0
        elif interval < 3:
            interval = 3.0
        else:
            interval = interval * ease
        due = now + timedelta(days=interval)
    else:  # easy
        reps += 1
        ease = min(3.2, ease + 0.15)
        interval = max(1.0, interval * ease * 1.3) if interval > 0 else 2.0
        due = now + timedelta(days=interval)

    return {
        "interval": round(interval, 2),
        "ease": round(ease, 2),
        "reps": reps,
        "lapses": lapses,
        "due_at": _to_iso(due),
    }


def due_label(due_iso: str, now: datetime | None = None) -> str:
    """Human-friendly Persian label for a due date."""
    try:
        due = datetime.fromisoformat(due_iso)
        if due.tzinfo is None:
            due = due.replace(tzinfo=timezone.utc)
    except Exception:
        return "—"
    now = now or datetime.now(timezone.utc)
    delta = due - now
    if delta.total_seconds() <= 0:
        return "اکنون"
    hours = delta.total_seconds() / 3600
    if hours < 1:
        return f"{max(1, int(delta.total_seconds() / 60))} دقیقه دیگر"
    if hours < 24:
        return f"{int(hours)} ساعت دیگر"
    days = int(round(hours / 24))
    if days == 1:
        return "فردا"
    if days < 30:
        return f"{days} روز دیگر"
    return f"{int(round(days / 30))} ماه دیگر"
