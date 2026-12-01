"""CSV and Excel files for a report. Text that a spreadsheet would run as a formula is neutralised."""

from __future__ import annotations

import csv
import io
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from app.modules.reports.metrics import Period
from app.modules.reports.tables import Table

FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def safe(value: Any) -> Any:
    """A cell starting with = + - @ would run as a formula in Excel (CSV injection)."""
    if isinstance(value, str) and value.startswith(FORMULA_START):
        return "'" + value
    return value


def _header(t: Table, p: Period, scope_note: str) -> list[list[Any]]:
    return [[t.title], [f"Period: {p.start:%d %b %Y} to {p.end:%d %b %Y}"], [scope_note], *[[n] for n in t.notes], []]


def to_csv(t: Table, p: Period, scope_note: str) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    for line in _header(t, p, scope_note):
        w.writerow([safe(x) for x in line])
    w.writerow([c.label for c in t.columns])
    for r in t.rows:
        w.writerow([safe(r.get(c.key)) if r.get(c.key) is not None else "" for c in t.columns])
    return ("﻿" + buf.getvalue()).encode("utf-8")  # the BOM makes Excel read UTF-8 correctly


def to_xlsx(t: Table, p: Period, scope_note: str) -> bytes:
    wb = Workbook()
    ws = wb.active
    if ws is None:  # pragma: no cover - a new workbook always has a sheet
        ws = wb.create_sheet()
    ws.title = t.title[:31]
    for line in _header(t, p, scope_note):
        ws.append([safe(x) for x in line])
    ws["A1"].font = Font(bold=True, size=13)
    ws.append([c.label for c in t.columns])
    header_row = ws.max_row
    for cell in ws[header_row]:
        cell.font = Font(bold=True)
    for r in t.rows:
        ws.append([safe(r.get(c.key)) for c in t.columns])
    for c in t.columns:
        if c.kind == "pct":
            col = get_column_letter(t.columns.index(c) + 1)
            for cell in ws[col][header_row:]:
                if isinstance(cell.value, (int, float)):
                    cell.value, cell.number_format = cell.value / 100, "0.0%"
    for i, c in enumerate(t.columns, start=1):
        ws.column_dimensions[get_column_letter(i)].width = max(12, min(40, len(c.label) + 4))
    ws.freeze_panes = ws.cell(row=header_row + 1, column=1)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
