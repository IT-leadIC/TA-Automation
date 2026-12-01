"""Sourcing: search strings, spreadsheet reading, cell parsing and resume bundles (no database)."""

from __future__ import annotations

import io
import zipfile

import pytest

from app.modules.sourcing import boolean, bundle, tabular
from app.modules.sourcing.boolean import Criteria, SkillTerm
from app.modules.sourcing.connectors import CONNECTORS, mock_search

STA = Criteria(
    title="Senior STA Engineer",
    mandatory=(SkillTerm("PrimeTime", ("pt", "primetime si")), SkillTerm("Tcl")),
    preferred=(SkillTerm("Tempus"),),
    domain="Physical Design", subdomain="STA",
    exp_min=4, exp_max=8, locations=("Bengaluru", "Hyderabad"), notice_max_days=60,
)


# --- Boolean strings ------------------------------------------------------------------------
def test_strict_string_requires_title_and_every_mandatory_skill() -> None:
    s = boolean.build(STA)
    assert s.boolean == ('("Senior STA Engineer" OR "STA Engineer") AND (PrimeTime OR pt OR "primetime si") '
                         "AND Tcl")
    # Broad: title or domain, and only the first two mandatory skills.
    assert s.broad.startswith('("Senior STA Engineer" OR "STA Engineer" OR STA OR "Physical Design")')
    assert s.filters == {"Experience": "4 to 8 years", "Locations": "Bengaluru, Hyderabad",
                         "Notice period": "60 days or less", "Good to have (rank, do not require)": "Tempus"}
    assert s.keywords == ["Senior STA Engineer", "PrimeTime", "Tcl", "Tempus", "STA"]


def test_terms_are_quoted_and_cleaned() -> None:
    assert boolean.term('Design "Compiler"') == '"Design Compiler"'
    assert boolean.term("C++") == "C++"
    assert boolean.term("ICC2") == "ICC2"
    assert boolean.any_of(["UVM", "uvm", "UVM"]) == "(UVM OR uvm)"  # exact duplicates removed
    assert boolean.any_of([]) == ""


def test_title_variants_without_domain_or_seniority() -> None:
    assert boolean.title_variants(Criteria(title="DFT Engineer")) == ["DFT Engineer"]
    assert boolean.build(Criteria(title="Lead Analog Layout Engineer", exclude=("intern",))).boolean == (
        '("Lead Analog Layout Engineer" OR "Analog Layout Engineer") NOT intern')


# --- spreadsheets ---------------------------------------------------------------------------
def test_csv_with_bom_semicolons_and_header_mapping() -> None:
    data = ("﻿Candidate Name;Email ID;Mobile No.;Total Experience;Annual Salary;Notice Period;Key Skills;"
            "Unknown col\nAsha Rao;asha@example.com;98765 43210;5 Year(s) 6 Month(s);12.5 Lacs;30 Days;"
            "PrimeTime, Tcl;x\n;;;;;;;\n").encode()
    sheet = tabular.read_sheet(data)
    assert sheet.kind == "csv"
    assert len(sheet.rows) == 1  # blank rows dropped
    m = tabular.suggest_mapping(sheet.headers)
    assert m == {"Candidate Name": "full_name", "Email ID": "email", "Mobile No.": "phone",
                 "Total Experience": "total_exp_years", "Annual Salary": "current_ctc",
                 "Notice Period": "notice_days", "Key Skills": "skills", "Unknown col": "ignore"}


def test_saved_mapping_wins_and_each_field_is_used_once() -> None:
    m = tabular.suggest_mapping(["Name", "Full Name", "Org"], saved={"org": "current_employer"})
    assert m == {"Name": "full_name", "Full Name": "ignore", "Org": "current_employer"}


def test_xlsx_is_read_from_the_first_sheet_without_formulas() -> None:
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Name", "Phone", "Experience"])
    ws.append(["Kiran Rao", 9876543210, 6])
    ws.append(["Formula Person", "=1+1", None])
    buf = io.BytesIO()
    wb.save(buf)
    sheet = tabular.read_sheet(buf.getvalue())
    assert sheet.kind == "xlsx"
    assert sheet.rows[0] == {"Name": "Kiran Rao", "Phone": "9876543210", "Experience": "6"}
    assert sheet.rows[1]["Phone"] in ("", "=1+1")  # never evaluated


@pytest.mark.parametrize(("data", "message"), [
    (b"", "empty"),
    (b"\xd0\xcf\x11\xe0rest", ".xls files are not supported"),
    (b"PK\x03\x04garbage", "Only Excel .xlsx"),
])
def test_unsupported_files_are_refused_with_a_reason(data: bytes, message: str) -> None:
    with pytest.raises(tabular.SheetError, match=message):
        tabular.read_sheet(data)


def test_too_many_rows_are_refused() -> None:
    data = ("Name\n" + "x\n" * (tabular.MAX_ROWS + 1)).encode()
    with pytest.raises(tabular.SheetError, match="rows"):
        tabular.read_sheet(data)


@pytest.mark.parametrize(("text", "expected"), [
    ("5", 5.0), ("5.5 yrs", 5.5), ("5 Year(s) 6 Month(s)", 5.5), ("6 months", 0.5), ("Fresher", 0.0),
    ("3+ years", 3.0), ("", None), ("lots", None), ("99", None),
])
def test_years(text: str, expected: float | None) -> None:
    assert tabular.years(text) == expected


@pytest.mark.parametrize(("text", "expected"), [
    ("12.5 Lacs", 1_250_000), ("12.5 LPA", 1_250_000), ("INR 12,50,000", 1_250_000), ("1.2 Cr", 12_000_000),
    ("18", 1_800_000), ("", None), ("negotiable", None), ("5000", None),
])
def test_rupees(text: str, expected: int | None) -> None:
    assert tabular.rupees(text) == expected


@pytest.mark.parametrize(("text", "expected"), [
    ("30", 30), ("15 Days or less", 15), ("2 Months", 60), ("Immediate", 0), ("1 week", 7), ("", None),
    ("Serving notice", None),
])
def test_notice_days(text: str, expected: int | None) -> None:
    assert tabular.notice_days(text) == expected


# --- resume bundles -------------------------------------------------------------------------
def _zip(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_zip_keeps_only_resumes_and_never_uses_archive_paths() -> None:
    data = _zip({"cvs/asha_rao_resume.pdf": b"%PDF-1.4", "../../etc/evil.txt": b"x", "__MACOSX/._a.pdf": b"y",
                 ".hidden.docx": b"z", "notes.xlsx": b"w"})
    assert bundle.is_zip_bundle(data)
    files = bundle.unzip(data, max_file_bytes=1024)
    # Base names only; "..", hidden and macOS metadata entries are skipped.
    assert [f.name for f in files] == ["asha_rao_resume.pdf"]


def test_zip_limits() -> None:
    with pytest.raises(bundle.BundleError, match="no PDF"):
        bundle.unzip(_zip({"a.xlsx": b"x"}), 1024)
    many = _zip({f"{i}.txt": b"x" for i in range(bundle.MAX_FILES + 1)})
    with pytest.raises(bundle.BundleError, match="at most"):
        bundle.unzip(many, 1024)
    big = bundle.unzip(_zip({"big.pdf": b"x" * 2048}), max_file_bytes=1024)
    assert big[0].data == b""  # rejected later, with a reason, rather than read


def test_a_word_document_is_not_a_bundle() -> None:
    assert not bundle.is_zip_bundle(_zip({"word/document.xml": b"<w/>", "[Content_Types].xml": b"<t/>"}))


@pytest.mark.parametrize(("text", "file_name", "expected"), [
    ("ASHA RAO\nasha@example.com\nSTA Engineer", "x.pdf", "Asha Rao"),
    ("Name: Kiran Kumar Reddy\nPhone 98765", "x.pdf", "Kiran Kumar Reddy"),
    ("Curriculum Vitae\nProfile summary\n", "Naukri_MeeraNair[5y_0m].pdf", "Meera Nair"),
    ("Curriculum Vitae\n", "CV.pdf", None),
    ("Curriculum Vitae\n", "Meera_Nair_Resume_2026.pdf", "Meera Nair"),
    ("RESUME\nPhysical Design Engineer", "resume.pdf", None),
])
def test_guess_name(text: str, file_name: str, expected: str | None) -> None:
    assert bundle.guess_name(text, file_name) == expected


# --- connectors -----------------------------------------------------------------------------
def test_no_live_connector_exists_without_an_approved_api() -> None:
    assert set(CONNECTORS) == {"naukri", "linkedin", "weekday"}
    assert not any(c.live_implemented for c in CONNECTORS.values())
    assert "scraped" in CONNECTORS["linkedin"].live_status


def test_mock_search_is_deterministic_and_obviously_sample_data() -> None:
    a, b = mock_search("naukri", STA), mock_search("naukri", STA)
    assert a == b
    assert len(a) == 5
    assert all(p.full_name.startswith("Sample ") and p.external_id.startswith("MOCK-") for p in a)
    assert len({p.full_name for p in a}) == 5  # distinct, so they do not look like duplicates of each other
    assert a[0].total_exp_years == 4
    assert a[0].skills == ["PrimeTime"]
