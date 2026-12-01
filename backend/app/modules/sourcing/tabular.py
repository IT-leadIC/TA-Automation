"""Reading candidate spreadsheets (CSV or Excel .xlsx) and turning cells into profile values.

Files are identified by content, not by name. Excel files are opened read-only with formulas
NOT evaluated (cached values only) and XML parsing hardened by ``defusedxml``; ZIP limits stop
"zip bombs" before openpyxl sees the file.
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from dataclasses import dataclass
from typing import Any

from app.modules.files.inspect import MAX_ZIP_ENTRIES, MAX_ZIP_UNCOMPRESSED

MAX_ROWS = 2_000
MAX_COLUMNS = 80
MAX_CELL = 2_000


class SheetError(ValueError):
    """The spreadsheet cannot be imported; the message is shown to the user."""


# Fields a column can be mapped to. "ignore" drops the column.
FIELDS: dict[str, str] = {
    "full_name": "Full name",
    "email": "Email",
    "phone": "Mobile",
    "linkedin_url": "LinkedIn URL",
    "current_title": "Current title",
    "current_employer": "Current employer",
    "current_location": "Current location",
    "preferred_locations": "Preferred locations",
    "total_exp_years": "Total experience",
    "relevant_exp_years": "VLSI experience",
    "current_ctc": "Current CTC",
    "expected_ctc": "Expected CTC",
    "notice_days": "Notice period",
    "skills": "Skills",
    "education": "Education",
    "summary": "Summary / notes",
    "external_id": "Platform profile ID",
    "external_url": "Platform profile link",
}

# Common header wordings (lower-case, punctuation removed). The user confirms every mapping.
_SYNONYMS: dict[str, tuple[str, ...]] = {
    "full_name": ("name", "full name", "candidate name", "candidate", "applicant name"),
    "email": ("email", "email id", "e mail", "email address", "mail id"),
    "phone": ("phone", "mobile", "mobile no", "mobile number", "phone number", "contact number", "contact no",
              "contact"),
    "linkedin_url": ("linkedin", "linkedin url", "linkedin profile"),
    "current_title": ("designation", "current designation", "title", "current title", "job title", "role"),
    "current_employer": ("current company", "company", "current employer", "employer", "organization",
                         "organisation", "current organization"),
    "current_location": ("current location", "location", "city"),
    "preferred_locations": ("preferred location", "preferred locations"),
    "total_exp_years": ("experience", "total experience", "work experience", "exp", "total exp", "years of experience"),
    "relevant_exp_years": ("relevant experience", "vlsi experience"),
    "current_ctc": ("ctc", "current ctc", "annual salary", "salary", "current salary"),
    "expected_ctc": ("expected ctc", "expected salary"),
    "notice_days": ("notice period", "notice", "notice period days"),
    "skills": ("skills", "key skills", "skill set", "skillset", "primary skills"),
    "education": ("education", "qualification", "highest qualification", "degree", "ug", "pg"),
    "summary": ("summary", "remarks", "comments", "notes", "profile summary"),
    "external_id": ("profile id", "candidate id", "resume id", "id"),
    "external_url": ("profile url", "profile link", "resume link", "url"),
}


def header_key(h: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", h.lower()).split())


def suggest_mapping(headers: list[str], saved: dict[str, str] | None = None) -> dict[str, str]:
    """header -> field. Saved mappings (per source) win over the built-in wordings; each field is used once."""
    saved = saved or {}
    lookup = {syn: f for f, syns in _SYNONYMS.items() for syn in syns}
    out: dict[str, str] = {}
    used: set[str] = set()
    for h in headers:
        k = header_key(h)
        f = saved.get(k) or lookup.get(k)
        if f and f in FIELDS and f not in used:
            out[h] = f
            used.add(f)
        else:
            out[h] = "ignore"
    return out


@dataclass(frozen=True, slots=True)
class Sheet:
    kind: str  # csv | xlsx
    headers: list[str]
    rows: list[dict[str, str]]


def _clean(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)  # Excel stores 9876543210 as a float
    s = " ".join(str(v).split())
    return s[:MAX_CELL]


def _rows_to_sheet(kind: str, raw: list[list[Any]]) -> Sheet:
    raw = [r for r in raw if any(_clean(c) for c in r)]
    if not raw:
        raise SheetError("The file has no rows.")
    # Excel often reports more columns than are used: drop trailing columns that are empty everywhere.
    width = max(max((i for i, c in enumerate(r) if _clean(c)), default=-1) + 1 for r in raw)
    raw = [r[:width] for r in raw]
    headers = [_clean(h) or f"Column {i + 1}" for i, h in enumerate(raw[0][:MAX_COLUMNS])]
    if len(set(headers)) != len(headers):
        seen: dict[str, int] = {}
        for i, h in enumerate(headers):
            seen[h] = seen.get(h, 0) + 1
            if seen[h] > 1:
                headers[i] = f"{h} ({seen[h]})"
    body = raw[1:]
    if len(body) > MAX_ROWS:
        raise SheetError(f"The file has {len(body)} rows; import at most {MAX_ROWS} at a time.")
    rows = [{h: _clean(r[i]) if i < len(r) else "" for i, h in enumerate(headers)} for r in body]
    return Sheet(kind, headers, rows)


def _read_csv(data: bytes) -> Sheet:
    for enc in ("utf-8-sig", "cp1252"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:  # pragma: no cover - cp1252 decodes almost anything
        raise SheetError("The CSV file's text encoding is not supported. Save it as UTF-8 CSV.")
    try:
        dialect: Any = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    reader = csv.reader(io.StringIO(text), dialect)
    raw: list[list[Any]] = []
    for row in reader:
        raw.append(row)
        if len(raw) > MAX_ROWS + 1:
            raise SheetError(f"The file has more than {MAX_ROWS} rows; split it and import each part.")
    return _rows_to_sheet("csv", raw)


def _read_xlsx(data: bytes) -> Sheet:
    import openpyxl  # imported lazily: only needed for Excel files

    try:
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:  # openpyxl raises many types for damaged files
        raise SheetError("The Excel file could not be read. Open it in Excel, save it again and retry.") from exc
    try:
        ws = wb.worksheets[0]
        raw: list[list[Any]] = []
        for row in ws.iter_rows(values_only=True, max_col=MAX_COLUMNS):
            raw.append(list(row))
            if len(raw) > MAX_ROWS + 1:
                raise SheetError(f"The sheet has more than {MAX_ROWS} rows; split it and import each part.")
    finally:
        wb.close()
    return _rows_to_sheet("xlsx", raw)


def _is_xlsx(data: bytes) -> bool:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            infos = zf.infolist()
            if len(infos) > MAX_ZIP_ENTRIES or sum(i.file_size for i in infos) > MAX_ZIP_UNCOMPRESSED:
                raise SheetError("The Excel file is too large when unpacked.")
            return "xl/workbook.xml" in {i.filename for i in infos}
    except zipfile.BadZipFile:
        return False


def read_sheet(data: bytes) -> Sheet:
    if not data:
        raise SheetError("The file is empty.")
    if data.startswith(b"PK\x03\x04"):
        if _is_xlsx(data):
            return _read_xlsx(data)
        raise SheetError("Only Excel .xlsx workbooks and CSV files can be imported here.")
    if data.startswith(b"\xd0\xcf\x11\xe0"):
        raise SheetError("Old Excel .xls files are not supported. Save the sheet as .xlsx or CSV and retry.")
    if b"\x00" in data[:8192]:
        raise SheetError("Upload a CSV or Excel .xlsx file.")
    return _read_csv(data)


# --- cell parsers ---------------------------------------------------------------------------
_NUM = r"(\d+(?:\.\d+)?)"
LAKH, CRORE = 100_000, 10_000_000


def years(text: str) -> float | None:
    """'5', '5.5', '5 Years 6 Months', '5y 6m', '6 months', 'Fresher'."""
    t = text.lower().strip()
    if not t:
        return None
    if "fresher" in t:
        return 0.0
    y = re.search(_NUM + r"\s*(?:\+\s*)?(?:years?|yrs?|y\b|year\(s\))", t)
    m = re.search(_NUM + r"\s*(?:months?|mos?|m\b|month\(s\))", t)
    if y or m:
        total = (float(y.group(1)) if y else 0.0) + (float(m.group(1)) / 12 if m else 0.0)
        return round(total, 1) if total <= 60 else None
    n = re.fullmatch(_NUM + r"\s*\+?", t)
    if n and float(n.group(1)) <= 60:
        return float(n.group(1))
    return None


def rupees(text: str) -> int | None:
    """'12.5 Lacs', '12.5 LPA', 'INR 12,50,000', '1.2 Cr', '12.5' (small numbers are read as lakhs)."""
    t = text.lower().replace(",", "").strip()
    if not t:
        return None
    n = re.search(_NUM, t)
    if not n:
        return None
    v = float(n.group(1))
    if re.search(r"\b(cr|crore|crores)\b", t):
        return round(v * CRORE)
    if re.search(r"(lac|lakh|lpa|\bl\b)", t) or v <= 200:
        return round(v * LAKH)
    if v >= 10_000:
        return round(v)
    return None


def notice_days(text: str) -> int | None:
    """'30', '30 days', '15 Days or less', '2 Months', 'Immediate', 'Serving notice'."""
    t = text.lower().strip()
    if not t:
        return None
    if "immediate" in t or t in {"0", "nil", "none"}:
        return 0
    m = re.search(_NUM + r"\s*(months?|weeks?|days?)?", t)
    if not m:
        return None
    v = float(m.group(1))
    unit = m.group(2) or "days"
    days = v * 30 if unit.startswith("month") else v * 7 if unit.startswith("week") else v
    return round(days) if days <= 365 else None


def split_list(text: str) -> list[str]:
    return [p.strip() for p in re.split(r"[,;|/\n]+", text) if p.strip()][:50]
