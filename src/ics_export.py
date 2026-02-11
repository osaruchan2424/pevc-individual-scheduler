from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterable

from .time_utils import TimeBlock


def _ics_escape(text: str) -> str:
    return (
        (text or "")
        .replace("\\", "\\\\")
        .replace("\n", "\\n")
        .replace(",", "\\,")
        .replace(";", "\\;")
    )


def _fmt_dt(dt: datetime) -> str:
    # Floating local time (no Z) so it imports nicely into most calendars.
    return dt.strftime("%Y%m%dT%H%M%S")


def schedule_to_ics(blocks: Iterable[TimeBlock], calendar_name: str = "Daily Schedule") -> str:
    now = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines: list[str] = []
    lines.extend(
        [
            "BEGIN:VCALENDAR",
            "VERSION:2.0",
            "PRODID:-//PEVC Individual Scheduler//EN",
            f"X-WR-CALNAME:{_ics_escape(calendar_name)}",
        ]
    )

    for i, b in enumerate(blocks, start=1):
        uid = f"pevc-{b.start.strftime('%Y%m%dT%H%M%S')}-{i}@local"
        desc_parts: list[str] = []
        loc = (b.meta or {}).get("location", "")
        notes = (b.meta or {}).get("notes", "")
        if notes:
            desc_parts.append(str(notes))
        if (b.meta or {}).get("priority") is not None:
            desc_parts.append(f"Priority: {b.meta.get('priority')}")
        description = "\n".join(desc_parts)

        lines.extend(
            [
                "BEGIN:VEVENT",
                f"UID:{uid}",
                f"DTSTAMP:{now}",
                f"DTSTART:{_fmt_dt(b.start)}",
                f"DTEND:{_fmt_dt(b.end)}",
                f"SUMMARY:{_ics_escape(b.title)}",
            ]
        )
        if description:
            lines.append(f"DESCRIPTION:{_ics_escape(description)}")
        if loc:
            lines.append(f"LOCATION:{_ics_escape(str(loc))}")
        lines.append("END:VEVENT")

    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"

