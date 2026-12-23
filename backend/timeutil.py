"""Iran time helpers (Asia/Tehran, UTC+03:30) used for day boundaries."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

# Iran has observed UTC+03:30 without DST since 2022.
IRAN_TZ = timezone(timedelta(hours=3, minutes=30), "Iran")


def now_iran() -> datetime:
    return datetime.now(IRAN_TZ)


def today_iran() -> date:
    return now_iran().date()


def to_iran(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(IRAN_TZ)


def iran_day_iso(value) -> str | None:
    """Convert a stored ISO timestamp/date into its YYYY-MM-DD day in Iran time."""
    try:
        raw = str(value or "").strip()
        if not raw:
            return None
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return to_iran(dt).date().isoformat()
    except Exception:
        return None
