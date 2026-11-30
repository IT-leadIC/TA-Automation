"""Plain-text extraction from documents that passed detection and scanning.

Bounded work: at most MAX_PAGES pages / MAX_CHARS characters, so a hostile or huge document
cannot tie up a worker. Extraction failures return an empty string (the document is still
kept; the user types the text instead).
"""

from __future__ import annotations

import io
import logging
import re

from app.modules.files.inspect import DOCX, PDF, TXT

log = logging.getLogger(__name__)

MAX_PAGES = 40
MAX_CHARS = 60_000


def _tidy(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()[:MAX_CHARS]


def _pdf_text(data: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        return ""
    return "\n".join((page.extract_text() or "") for page in reader.pages[:MAX_PAGES])


def _docx_text(data: bytes) -> str:
    from docx import Document

    doc = Document(io.BytesIO(data))
    parts = [p.text for p in doc.paragraphs]
    for table in doc.tables:  # JDs often put requirements in tables
        for row in table.rows:
            parts.append(" | ".join(cell.text.strip() for cell in row.cells))
    return "\n".join(parts)


def extract_text(data: bytes, media_type: str) -> str:
    try:
        if media_type == PDF:
            return _tidy(_pdf_text(data))
        if media_type == DOCX:
            return _tidy(_docx_text(data))
        if media_type == TXT:
            return _tidy(data.decode("utf-8"))
    except Exception:
        log.warning("text extraction failed for a %s document", media_type, exc_info=True)
    return ""
