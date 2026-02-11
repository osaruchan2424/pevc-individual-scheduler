from __future__ import annotations

import json
import os
import csv
import io
from dataclasses import dataclass
from typing import Any, Optional

import requests


SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets.readonly",
]


class GoogleSheetsAuthError(RuntimeError):
    pass


class GoogleSheetsReadError(RuntimeError):
    pass


def _require_google_auth() -> tuple[object, object]:
    """
    Import google-auth lazily so public-sheet mode doesn't require it.
    Returns (CredentialsClass, RequestClass).
    """
    try:
        from google.auth.transport.requests import Request  # type: ignore
        from google.oauth2.service_account import Credentials  # type: ignore

        return Credentials, Request
    except Exception as e:  # pragma: no cover
        raise GoogleSheetsAuthError(
            "Service-account features require `google-auth`. "
            "Install it or use the public CSV mode."
        ) from e


def _load_service_account_info(service_account_json: str) -> dict[str, Any]:
    """
    Accept either:
    - a filesystem path to a service account JSON file, OR
    - the raw JSON content.
    """
    candidate = service_account_json.strip()
    if candidate.startswith("{"):
        return json.loads(candidate)

    if os.path.exists(candidate):
        with open(candidate, "r", encoding="utf-8") as f:
            return json.load(f)

    raise GoogleSheetsAuthError(
        "GOOGLE_SERVICE_ACCOUNT_JSON must be a path to a JSON file or the JSON content itself."
    )


def get_credentials_from_env():
    Credentials, _Request = _require_google_auth()
    raw = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    if not raw:
        raise GoogleSheetsAuthError(
            "Missing GOOGLE_SERVICE_ACCOUNT_JSON env var (path or JSON content)."
        )

    info = _load_service_account_info(raw)
    return Credentials.from_service_account_info(info, scopes=SCOPES)


@dataclass(frozen=True)
class SheetTable:
    headers: list[str]
    rows: list[dict[str, str]]


def _normalize_header(h: str) -> str:
    return " ".join((h or "").strip().split())


def _col_letter(idx0: int) -> str:
    n = idx0 + 1
    s = ""
    while n > 0:
        n, rem = divmod(n - 1, 26)
        s = chr(ord("A") + rem) + s
    return s


def public_csv_values(spreadsheet_id: str, gid: int) -> list[list[str]]:
    """
    Read a public (link-shared) worksheet via CSV export.
    """
    url = f"https://docs.google.com/spreadsheets/d/{spreadsheet_id}/export"
    r = requests.get(url, params={"format": "csv", "gid": str(int(gid))}, timeout=30)
    if r.status_code >= 400:
        raise GoogleSheetsReadError(f"HTTP {r.status_code}: {r.text[:300]}")

    # Some sheets include BOM; handle it.
    text = r.text.lstrip("\ufeff")
    reader = csv.reader(io.StringIO(text))
    return [[c for c in row] for row in reader]


def public_csv_values_by_sheet_name(spreadsheet_id: str, sheet_name: str) -> list[list[str]]:
    """
    Read a public (link-shared) worksheet by sheet/tab name using gviz export.
    """
    name = (sheet_name or "").strip()
    if not name:
        raise GoogleSheetsReadError("Sheet name is empty.")
    url = f"https://docs.google.com/spreadsheets/d/{spreadsheet_id}/gviz/tq"
    r = requests.get(url, params={"tqx": "out:csv", "sheet": name}, timeout=30)
    if r.status_code >= 400:
        raise GoogleSheetsReadError(f"HTTP {r.status_code}: {r.text[:300]}")
    text = r.text.lstrip("\ufeff")
    reader = csv.reader(io.StringIO(text))
    return [[c for c in row] for row in reader]


def _authorized_session(creds) -> requests.Session:
    _Credentials, Request = _require_google_auth()
    if not creds.valid:
        creds.refresh(Request())
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {creds.token}"})
    return s


def _get_json(session: requests.Session, url: str, params: Optional[dict[str, str]] = None) -> dict[str, Any]:
    r = session.get(url, params=params, timeout=30)
    if r.status_code >= 400:
        raise GoogleSheetsReadError(f"HTTP {r.status_code}: {r.text[:300]}")
    return r.json()


def worksheet_title_by_gid(creds, spreadsheet_id: str, gid: int) -> str:
    """
    Google uses `sheetId` internally (the `gid=` value in the URL).
    We first map gid -> sheet title, then read values via A1 notation.
    """
    session = _authorized_session(creds)
    meta = _get_json(
        session,
        f"https://sheets.googleapis.com/v4/spreadsheets/{spreadsheet_id}",
        params={"fields": "sheets(properties(sheetId,title))"},
    )
    for sheet in meta.get("sheets", []):
        props = sheet.get("properties", {}) or {}
        if int(props.get("sheetId", -1)) == int(gid):
            title = str(props.get("title", "") or "").strip()
            if not title:
                break
            return title
    raise KeyError(f"No worksheet found with gid={gid}.")


def worksheet_values(creds, spreadsheet_id: str, sheet_title: str) -> list[list[str]]:
    session = _authorized_session(creds)
    # Using just the sheet title as the range fetches the used range.
    data = _get_json(
        session,
        f"https://sheets.googleapis.com/v4/spreadsheets/{spreadsheet_id}/values/{requests.utils.quote(sheet_title, safe='')}",
        params={"majorDimension": "ROWS"},
    )
    values = data.get("values", []) or []
    # ensure strings
    return [[str(c) for c in row] for row in values]


def _detect_header_row(values: list[list[str]]) -> int:
    best_idx = 0
    best_score = -1
    for idx, row in enumerate(values[:50]):
        norm = [_normalize_header(c) for c in row]
        nonempty = sum(1 for c in norm if c)
        if nonempty < 2:
            continue
        score = nonempty
        has_time = any(c.lower() == "time" for c in norm)
        has_task = any(c.lower() == "task" for c in norm)
        if has_time:
            score += 5
        if has_task:
            score += 5
        if score > best_score:
            best_score = score
            best_idx = idx
    return best_idx


def _dedupe_headers(headers: list[str]) -> list[str]:
    seen: dict[str, int] = {}
    out: list[str] = []
    for h in headers:
        base = h
        if base not in seen:
            seen[base] = 1
            out.append(base)
            continue
        seen[base] += 1
        out.append(f"{base} ({seen[base]})")
    return out


def values_as_table(values: list[list[str]]) -> SheetTable:
    if not values:
        return SheetTable(headers=[], rows=[])

    header_idx = _detect_header_row(values)
    max_cols = max(len(r) for r in values[header_idx:]) if values[header_idx:] else len(values[0])
    header_row = list(values[header_idx]) + [""] * max(0, max_cols - len(values[header_idx]))

    raw_headers = [_normalize_header(h) for h in header_row]
    headers: list[str] = []
    for i, h in enumerate(raw_headers):
        if h:
            headers.append(h)
        else:
            headers.append(f"Column {_col_letter(i)}")
    headers = _dedupe_headers(headers)

    rows: list[dict[str, str]] = []

    header_norm = [h.lower() for h in raw_headers]

    for raw_row in values[header_idx + 1 :]:
        row = list(raw_row) + [""] * max(0, len(headers) - len(raw_row))
        row = row[: len(headers)]

        # Skip repeated header rows inside the sheet (common in schedules).
        row_norm = [_normalize_header(c).lower() for c in row]
        matches = 0
        comparable = 0
        for i in range(min(len(row_norm), len(header_norm))):
            if header_norm[i]:
                comparable += 1
                if row_norm[i] == header_norm[i]:
                    matches += 1
        if comparable >= 2 and matches >= 2:
            continue

        row_dict = {headers[i]: (row[i] if i < len(row) else "") for i in range(len(headers))}
        if all((v or "").strip() == "" for v in row_dict.values()):
            continue
        rows.append(row_dict)

    return SheetTable(headers=headers, rows=rows)

