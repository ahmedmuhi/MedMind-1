from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Tuple


UTC = timezone.utc


def parse_iso_utc(value: str | datetime) -> datetime:
    """
    Parse an ISO8601 string or datetime to a timezone-aware UTC datetime.
    If a naive datetime is provided, it is assumed to be UTC.
    """
    if isinstance(value, datetime):
        dt = value
    else:
        # Python can parse ISO with fromisoformat, but not 'Z' suffix directly pre-3.11.
        s = value.replace("Z", "+00:00") if isinstance(value, str) else value
        dt = datetime.fromisoformat(s)  # may be naive or aware
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def compute_duration_minutes(start_utc: datetime, end_utc: datetime) -> int:
    if start_utc.tzinfo is None or end_utc.tzinfo is None:
        raise ValueError("start_time and end_time must be timezone-aware UTC datetimes")
    if end_utc <= start_utc:
        raise ValueError("end_time must be after start_time")
    dur = end_utc - start_utc
    minutes = int(dur.total_seconds() // 60)
    if minutes <= 0:
        raise ValueError("duration must be positive")
    if minutes > 16 * 60:
        raise ValueError(f"duration is {minutes} minutes (> 960); must not exceed 16 hours")
    return minutes


def round_minutes_to_nearest_five(minutes: int) -> int:
    return int(round(minutes / 5.0) * 5)


def dates_in_range_desc(start: datetime, end: datetime) -> list[datetime]:
    """Yield dates (at midnight UTC) between start and end inclusive, descending order."""
    start = datetime(start.year, start.month, start.day, tzinfo=UTC)
    end = datetime(end.year, end.month, end.day, tzinfo=UTC)
    days = []
    cur = end
    while cur >= start:
        days.append(cur)
        cur -= timedelta(days=1)
    return days
