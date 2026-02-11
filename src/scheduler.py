from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Optional

from .time_utils import (
    TimeBlock,
    clamp_to_day,
    combine,
    parse_date_maybe,
    parse_day_of_week_maybe,
    parse_duration_minutes_maybe,
    parse_time_maybe,
    parse_time_range_maybe,
    subtract_blocks,
)


@dataclass(frozen=True)
class ColumnMapping:
    assignees: list[str]  # if non-empty, person matching checks these columns
    day: Optional[str]  # date or day-of-week column
    time_range: Optional[str]  # e.g. "9:00am-9:30am"
    task: str
    start: Optional[str]
    end: Optional[str]
    duration: Optional[str]
    priority: Optional[str]
    notes: Optional[str]
    location: Optional[str]


def _norm(s: str) -> str:
    return (s or "").strip().lower()


def _guess_priority(value: str) -> int:
    v = _norm(value)
    if not v:
        return 0
    if v.isdigit():
        return int(v)
    if v in {"high", "h", "urgent"}:
        return 3
    if v in {"medium", "med", "m"}:
        return 2
    if v in {"low", "l"}:
        return 1
    return 0


def filter_rows_for_person_and_day(
    rows: list[dict[str, str]],
    mapping: ColumnMapping,
    person_value: str,
    target_day: date,
) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for r in rows:
        if mapping.assignees:
            wanted = _norm(person_value)
            if wanted:
                if not any(_norm(r.get(col, "")) == wanted for col in mapping.assignees):
                    continue

        if mapping.day:
            raw = r.get(mapping.day, "")
            d = parse_date_maybe(raw)
            if d is not None:
                if d != target_day:
                    continue
            else:
                dow = parse_day_of_week_maybe(raw)
                if dow is not None and dow != target_day.weekday():
                    continue
                # if day column exists but unparseable/blank, we treat as "applies any day"

        out.append(r)
    return out


def build_schedule(
    rows: list[dict[str, str]],
    mapping: ColumnMapping,
    target_day: date,
    day_start: time,
    day_end: time,
    default_flexible_minutes: int = 30,
) -> list[TimeBlock]:
    day_start_dt = combine(target_day, day_start)
    day_end_dt = combine(target_day, day_end)

    fixed: list[TimeBlock] = []
    flexible: list[tuple[str, int, int, dict]] = []  # (title, minutes, priority, meta)

    for r in rows:
        title = (r.get(mapping.task, "") or "").strip() or "Untitled"
        meta = {"row": r}

        start_t = parse_time_maybe(r.get(mapping.start, "")) if mapping.start else None
        end_t = parse_time_maybe(r.get(mapping.end, "")) if mapping.end else None
        if (not start_t or not end_t) and mapping.time_range:
            tr = parse_time_range_maybe(r.get(mapping.time_range, ""))
            if tr:
                start_t, end_t = tr
        dur_m = parse_duration_minutes_maybe(r.get(mapping.duration, "")) if mapping.duration else None
        pr = _guess_priority(r.get(mapping.priority, "")) if mapping.priority else 0

        if mapping.notes:
            meta["notes"] = r.get(mapping.notes, "")
        if mapping.location:
            meta["location"] = r.get(mapping.location, "")

        # Determine fixed start/end if possible.
        if start_t and end_t:
            block = TimeBlock(
                start=combine(target_day, start_t),
                end=combine(target_day, end_t),
                title=title,
                meta=meta,
            )
            clamped = clamp_to_day(block, day_start_dt, day_end_dt)
            if clamped:
                fixed.append(clamped)
            continue

        if start_t and dur_m:
            st = combine(target_day, start_t)
            block = TimeBlock(start=st, end=st + timedelta(minutes=dur_m), title=title, meta=meta)
            clamped = clamp_to_day(block, day_start_dt, day_end_dt)
            if clamped:
                fixed.append(clamped)
            continue

        if end_t and dur_m:
            en = combine(target_day, end_t)
            block = TimeBlock(
                start=en - timedelta(minutes=dur_m),
                end=en,
                title=title,
                meta=meta,
            )
            clamped = clamp_to_day(block, day_start_dt, day_end_dt)
            if clamped:
                fixed.append(clamped)
            continue

        # Otherwise it's flexible.
        minutes = dur_m if dur_m else default_flexible_minutes
        flexible.append((title, minutes, pr, meta))

    # Clean fixed overlaps by sorting; we won't resolve conflicts automatically,
    # just keep them and show as-is.
    fixed = sorted(fixed, key=lambda b: (b.start, b.end))

    free = [(day_start_dt, day_end_dt)]
    free = subtract_blocks(free, fixed)

    # Place flexible tasks greedily: higher priority first, then longer tasks first.
    flexible_sorted = sorted(flexible, key=lambda x: (-x[2], -x[1], x[0].lower()))
    placed: list[TimeBlock] = []

    for title, minutes, pr, meta in flexible_sorted:
        placed_block: Optional[TimeBlock] = None
        for i, (s, e) in enumerate(free):
            if (e - s) >= timedelta(minutes=minutes):
                start = s
                end = s + timedelta(minutes=minutes)
                placed_block = TimeBlock(start=start, end=end, title=title, meta={**meta, "priority": pr})
                # update free interval (consume from front)
                new_free: list[tuple[datetime, datetime]] = []
                new_free.extend(free[:i])
                if end < e:
                    new_free.append((end, e))
                new_free.extend(free[i + 1 :])
                free = new_free
                break
        if placed_block:
            placed.append(placed_block)
        else:
            # couldn't fit: omit for now (could be shown as unscheduled in UI)
            pass

    schedule = sorted([*fixed, *placed], key=lambda b: (b.start, b.end, b.title.lower()))
    return schedule

