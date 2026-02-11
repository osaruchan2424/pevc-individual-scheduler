from __future__ import annotations

import os
from datetime import date
from typing import Optional, TypedDict

import pandas as pd
import streamlit as st

from src.google_sheets import (
    public_csv_values,
)
from src.ics_export import schedule_to_ics
from src.time_utils import TimeBlock, combine, parse_date_maybe, parse_day_of_week_maybe, parse_time_range_maybe


DEFAULT_SPREADSHEET_ID = "10c8eyolb69hlZQ7USGnXJQldEAvA0HxP4xb5r7tGU8s"
DEFAULT_WORKSHEET_GID = 159319074

def _norm(s: str) -> str:
    return (s or "").strip().casefold()


def _cell(row: list[str], idx: int) -> str:
    return (row[idx] if idx < len(row) else "") or ""


class ScheduleRow(TypedDict):
    day: str
    time: str
    location: str
    title: str
    details: str
    people: list[tuple[str, str]]  # (slot label, name)


def _is_day_value(v: str) -> bool:
    s = (v or "").strip()
    if not s:
        return False
    sl = s.casefold()
    if sl in {"day", "date"}:
        return False
    if any(
        w in sl
        for w in (
            "monday",
            "tuesday",
            "wednesday",
            "thursday",
            "friday",
            "saturday",
            "sunday",
        )
    ):
        return True
    return "/" in sl


def _parse_day_of(values: list[list[str]]) -> tuple[list[ScheduleRow], dict[str, int]]:
    """
    The `Day Of` sheet exports as a wide CSV with:
      col1=Day, col2=Time, col3=Location, col4=Title, col5=Details, col6..col9=People A..D
    plus repeated header rows and a "Tally:" section near the bottom.
    """
    tally_idx: Optional[int] = None
    for i, r in enumerate(values):
        if any(c.strip().casefold().startswith("tally") for c in r if c and c.strip()):
            tally_idx = i
            break

    schedule_part = values[:tally_idx] if tally_idx is not None else values
    tally_part = values[tally_idx + 1 :] if tally_idx is not None else []

    # Parse tally: in the export we observed name at col2, count at col3.
    tally: dict[str, int] = {}
    for r in tally_part:
        name = _cell(r, 2).strip()
        count = _cell(r, 3).strip()
        if name and count.isdigit():
            tally[name] = int(count)

    # Determine the primary day (the sheet is effectively a single-day schedule).
    primary_day = ""
    for r in schedule_part:
        d = _cell(r, 1).strip()
        if _is_day_value(d):
            primary_day = d
            break

    out: list[ScheduleRow] = []

    last_day = ""
    last_time = ""
    last_location = ""
    last_title = ""

    for r in schedule_part:
        day = _cell(r, 1).strip()
        time = _cell(r, 2).strip()
        location = _cell(r, 3).strip()
        title = _cell(r, 4).strip()
        details = _cell(r, 5).strip()
        slot_labels = ["Person A", "Person B", "Person C", "Person D"]
        people = [(slot_labels[i - 6], _cell(r, i).strip()) for i in range(6, 10)]

        # Skip repeated header rows (common in this sheet).
        if _norm(day) in {"day", "date"} and _norm(time) == "time":
            continue
        if _norm(time) == "time" and _norm(location) == "location":
            continue

        # Separator: completely empty row → reset carry so we don't bleed across sections.
        if not any([day, time, location, title, details] + [p for _, p in people]):
            last_time = ""
            last_location = ""
            last_title = ""
            continue

        if _is_day_value(day):
            last_day = day
        if time:
            last_time = time
        if location:
            last_location = location
        if title:
            last_title = title

        eff_day = last_day or primary_day
        eff_time = last_time
        eff_location = last_location

        # Only keep rows that belong to a real time block.
        if not eff_day or not eff_time:
            continue
        if not parse_time_range_maybe(eff_time):
            continue

        # Only rows with at least one assignee matter.
        if not any(p for _, p in people):
            continue

        # Prefer the row's own title/details; if title is blank but details present
        # (e.g. "Mic runners..."), use details as the title.
        display_title = title or (details if details else last_title)
        display_details = "" if (not title and details) else details

        out.append(
            {
                "day": eff_day,
                "time": eff_time,
                "location": eff_location,
                "title": display_title,
                "details": display_details,
                "people": people,
            }
        )

    return out, tally


def _infer_event_date(day_label: str) -> date:
    """
    Turn strings like 'Friday 2/21' into a concrete date.
    If the year is missing, prefer a year near today that matches the weekday.
    """
    today = date.today()
    parsed = parse_date_maybe(day_label)
    if parsed is None:
        return today

    # If the label includes a weekday, try to pick a year where (month/day) matches that weekday.
    dow = parse_day_of_week_maybe(day_label)
    if dow is None:
        return parsed

    month, day = parsed.month, parsed.day
    for y in (today.year, today.year - 1, today.year + 1, today.year - 2, today.year + 2):
        try:
            cand = date(y, month, day)
        except ValueError:
            continue
        if cand.weekday() == dow:
            return cand

    return parsed


def main() -> None:
    st.set_page_config(page_title="PEVC Individual Scheduler", layout="wide")
    st.title("PEVC Individual Scheduler")
    st.caption("Pick your name (from Tally) → see your schedule.")

    with st.sidebar:
        st.header("Inputs")
        st.caption("Pick from the dropdown (type to search).")

        st.header("Sheet")
        spreadsheet_id = st.text_input(
            "Spreadsheet ID",
            value=os.environ.get("SPREADSHEET_ID", DEFAULT_SPREADSHEET_ID),
            help="The long ID from the Google Sheets URL.",
        )
        worksheet_gid = st.number_input(
            "Worksheet gid",
            value=int(os.environ.get("WORKSHEET_GID", DEFAULT_WORKSHEET_GID)),
            step=1,
            help="The `gid=` number from the URL for the Day Of tab.",
        )

    st.caption("Reading sheet via public CSV export (no credentials).")
    try:
        values = public_csv_values(spreadsheet_id, int(worksheet_gid))
        schedule_rows, tally = _parse_day_of(values)
    except Exception as e:
        st.error(f"Failed to read the Google Sheet: {e}")
        st.stop()

    if not schedule_rows:
        st.warning("No schedule rows found.")
        st.stop()

    day_values = sorted({r["day"] for r in schedule_rows if r["day"]}, key=lambda s: s.lower())
    if not day_values:
        st.error("No day values found in the sheet.")
        st.stop()

    # This sheet is designed as a single-day schedule; pick the first day found.
    picked_day = day_values[0]
    if len(day_values) > 1:
        st.warning(f"Multiple days found in sheet; using the first: {picked_day}")
    st.caption(f"Day: {picked_day}")

    if not tally:
        st.error("Couldn't find a Tally section in `Day Of`.")
        st.stop()

    # Names from Tally only (user requirement).
    people = sorted(tally.keys(), key=lambda s: s.lower())
    if not people:
        st.error("No names found in Tally.")
        st.stop()

    name = st.selectbox("Name", options=people, index=0)
    if not name.strip():
        st.warning("Pick your name to see your schedule.")
        st.stop()

    wanted = _norm(name)
    # Build two interpretations:
    # - unique_rows: one schedule row counts once even if your name appears twice
    # - per_slot: count each slot assignment separately (so a row with your name twice counts twice)
    unique_rows: list[dict] = []
    per_slot_rows: list[dict] = []

    for row in schedule_rows:
        if row["day"] != picked_day:
            continue
        tr = parse_time_range_maybe(row["time"])
        if not tr:
            continue
        start_sort = tr[0].hour * 60 + tr[0].minute
        end_sort = tr[1].hour * 60 + tr[1].minute

        slots = [(slot, person) for (slot, person) in row["people"] if (person or "").strip()]
        matching_slots = [(slot, person) for (slot, person) in slots if _norm(person) == wanted]
        if not matching_slots:
            continue

        base = {
            "_start_sort": start_sort,
            "_end_sort": end_sort,
            "Time": row["time"],
            "Title": row["title"],
            "Details": row["details"],
            "Location": row["location"],
        }

        unique_rows.append(base)
        for slot, _person in matching_slots:
            per_slot_rows.append({**base, "Slot": slot})

    unique_rows.sort(key=lambda x: (x["_start_sort"], x["_end_sort"], x["Title"].lower()))
    per_slot_rows.sort(key=lambda x: (x["_start_sort"], x["_end_sort"], x["Title"].lower(), x["Slot"]))

    expected = tally.get(name)
    if expected is not None:
        if len(unique_rows) == expected:
            matches = unique_rows
            st.caption(f"Matches found: {len(matches)} (matches Tally)")
        elif len(per_slot_rows) == expected:
            matches = per_slot_rows
            st.caption(f"Matches found: {len(matches)} (matches Tally)")
        else:
            matches = unique_rows
            st.warning(
                "Tally mismatch (this usually means the Google Sheet itself is inconsistent).\n\n"
                f"- **Tally says**: {expected}\n"
                f"- **Schedule rows found**: {len(unique_rows)}\n"
                f"- **Slot-assignments found**: {len(per_slot_rows)}"
            )
            with st.expander("Show the items we counted"):
                preview = pd.DataFrame(
                    [
                        {k: v for k, v in m.items() if k in {"Time", "Title", "Location", "Slot"}}
                        for m in per_slot_rows
                    ]
                )
                st.dataframe(preview, use_container_width=True, hide_index=True)
    else:
        matches = unique_rows
        st.caption(f"Matches found: {len(matches)}")

    st.subheader(f"Schedule for {name.strip()} — {picked_day}")

    if not matches:
        st.info("No rows found for that name on that day.")
        st.stop()

    df = pd.DataFrame([{k: v for k, v in m.items() if not k.startswith('_')} for m in matches])
    st.dataframe(df, use_container_width=True, hide_index=True)

    # --- ICS export ---
    day_date: date = _infer_event_date(picked_day)
    st.caption(f"Calendar date used for .ics: {day_date.isoformat()}")
    blocks: list[TimeBlock] = []
    for m in matches:
        tr = parse_time_range_maybe(m.get("Time", ""))
        if not tr:
            continue
        start_t, end_t = tr
        title = str(m.get("Title", "") or "Event")
        # If we are in per-slot mode, include slot in the title for clarity.
        if "Slot" in m and m.get("Slot"):
            title = f"{title} ({m.get('Slot')})"
        meta = {
            "location": m.get("Location", "") or "",
            "notes": m.get("Details", "") or "",
        }
        blocks.append(
            TimeBlock(
                start=combine(day_date, start_t),
                end=combine(day_date, end_t),
                title=title,
                meta=meta,
            )
        )

    if blocks:
        ics = schedule_to_ics(blocks, calendar_name=f"Schedule - {name.strip()} - {day_date.isoformat()}")
        st.download_button(
            "Download calendar (.ics)",
            data=ics.encode("utf-8"),
            file_name=f"schedule-{name.strip().replace(' ', '_')}-{day_date.isoformat()}.ics",
            mime="text/calendar",
        )


if __name__ == "__main__":
    main()

