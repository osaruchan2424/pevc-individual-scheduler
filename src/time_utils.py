from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Optional

from dateutil import parser as dateparser


def parse_date_maybe(value: str, default: Optional[date] = None) -> Optional[date]:
    v = (value or "").strip()
    if not v:
        return default
    try:
        dt = dateparser.parse(v, fuzzy=True)
        return dt.date()
    except Exception:
        return default


_DOW = {
    "mon": 0,
    "monday": 0,
    "tue": 1,
    "tues": 1,
    "tuesday": 1,
    "wed": 2,
    "wednesday": 2,
    "thu": 3,
    "thur": 3,
    "thurs": 3,
    "thursday": 3,
    "fri": 4,
    "friday": 4,
    "sat": 5,
    "saturday": 5,
    "sun": 6,
    "sunday": 6,
}


def parse_day_of_week_maybe(value: str) -> Optional[int]:
    v = (value or "").strip().lower()
    if not v:
        return None
    v = re.sub(r"[^a-z]", "", v)
    return _DOW.get(v)


def parse_time_maybe(value: str) -> Optional[time]:
    v = (value or "").strip()
    if not v:
        return None
    try:
        dt = dateparser.parse(v, fuzzy=True, default=datetime(2000, 1, 1, 0, 0))
        return dt.time().replace(second=0, microsecond=0)
    except Exception:
        return None


def parse_time_range_maybe(value: str) -> Optional[tuple[time, time]]:
    v = (value or "").strip()
    if not v:
        return None

    # common formats: "9:00am-9:30am", "10:00am - 10:50am", "10:00 - 10:50"
    parts = re.split(r"\s*[-–]\s*", v)
    if len(parts) != 2:
        return None
    start = parse_time_maybe(parts[0])
    end = parse_time_maybe(parts[1])
    if not start or not end:
        return None
    return (start, end)


def parse_duration_minutes_maybe(value: str) -> Optional[int]:
    v = (value or "").strip().lower()
    if not v:
        return None

    # plain number = minutes
    if re.fullmatch(r"\d+", v):
        return int(v)

    # 1h 30m, 1.5h, 90m
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*h(?:ours?)?", v)
    if m:
        return int(round(float(m.group(1)) * 60))

    m = re.fullmatch(r"(\d+)\s*m(?:in(?:utes?)?)?", v)
    if m:
        return int(m.group(1))

    m = re.fullmatch(r"(\d+)\s*h\s*(\d+)\s*m", v)
    if m:
        return int(m.group(1)) * 60 + int(m.group(2))

    # try parsing as time delta-ish "01:30"
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", v)
    if m:
        return int(m.group(1)) * 60 + int(m.group(2))

    return None


def combine(d: date, t: time) -> datetime:
    return datetime(d.year, d.month, d.day, t.hour, t.minute, 0)


@dataclass(frozen=True, order=True)
class TimeBlock:
    start: datetime
    end: datetime
    title: str
    meta: dict

    @property
    def minutes(self) -> int:
        return int((self.end - self.start).total_seconds() // 60)


def clamp_to_day(block: TimeBlock, day_start: datetime, day_end: datetime) -> Optional[TimeBlock]:
    start = max(block.start, day_start)
    end = min(block.end, day_end)
    if end <= start:
        return None
    return TimeBlock(start=start, end=end, title=block.title, meta=block.meta)


def subtract_blocks(free: list[tuple[datetime, datetime]], busy: list[TimeBlock]) -> list[tuple[datetime, datetime]]:
    """
    free: list of (start,end) intervals
    busy: timeblocks to remove
    """
    busy_sorted = sorted(busy, key=lambda b: b.start)
    out = free[:]
    for b in busy_sorted:
        new_out: list[tuple[datetime, datetime]] = []
        for s, e in out:
            if b.end <= s or b.start >= e:
                new_out.append((s, e))
                continue
            if b.start > s:
                new_out.append((s, b.start))
            if b.end < e:
                new_out.append((b.end, e))
        out = new_out
    return [(s, e) for (s, e) in out if e > s]

