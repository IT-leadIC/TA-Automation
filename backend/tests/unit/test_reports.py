"""Report periods and exports (no database)."""

from __future__ import annotations

import io
from datetime import date

import pytest
from openpyxl import load_workbook

from app.core.errors import Unprocessable
from app.modules.reports.export import safe, to_csv, to_xlsx
from app.modules.reports.metrics import period
from app.modules.reports.tables import Column, Table

TABLE = Table("t", "Client-wise hiring report", [Column("client", "Client"), Column("joined", "Joined", "int"),
                                                 Column("rate", "Joined ÷ added", "pct")],
              [{"client": "=HYPERLINK(\"http://x\")", "joined": 2, "rate": 50.0}, {"client": "Acme", "joined": 0,
                                                                                    "rate": None}],
              ["A note"])


def test_formulas_are_neutralised() -> None:
    assert safe("=1+1") == "'=1+1" and safe("+91 98") == "'+91 98" and safe("@x") == "'@x"
    assert safe("Acme") == "Acme" and safe(5) == 5 and safe(None) is None


def test_period_rules() -> None:
    p = period(date(2026, 11, 1), date(2026, 11, 30))
    assert p.since.isoformat() == "2026-11-01T00:00:00+05:30" and p.until.isoformat() == "2026-12-01T00:00:00+05:30"
    assert (period(None, date(2026, 12, 1)).start) == date(2026, 11, 2)  # 30 days including the end
    with pytest.raises(Unprocessable):
        period(date(2026, 12, 2), date(2026, 12, 1))
    with pytest.raises(Unprocessable):
        period(date(2020, 1, 1), date(2026, 1, 1))


def test_csv_and_excel() -> None:
    p = period(date(2026, 11, 1), date(2026, 11, 30))
    text = to_csv(TABLE, p, "All recruiters").decode("utf-8-sig")
    assert "Client-wise hiring report" in text and "Period: 01 Nov 2026 to 30 Nov 2026" in text
    assert "Client,Joined,Joined ÷ added" in text and "'=HYPERLINK" in text and "Acme,0," in text
    ws = load_workbook(io.BytesIO(to_xlsx(TABLE, p, "All recruiters"))).active
    assert ws is not None
    values = [[c.value for c in row] for row in ws.iter_rows()]
    header = values.index(["Client", "Joined", "Joined ÷ added"])
    assert values[header + 1] == ["'=HYPERLINK(\"http://x\")", 2, 0.5]
    assert ws.cell(row=header + 2, column=3).number_format == "0.0%"
