"""Identify uploaded documents by their CONTENT (magic bytes and structure), never by the
file name or the browser-supplied content type, and reject anything else."""

from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass

PDF = "application/pdf"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
TXT = "text/plain"

EXTENSIONS = {PDF: ".pdf", DOCX: ".docx", TXT: ".txt"}

# Limits that stop "zip bombs" and pathological documents before any parser runs.
MAX_ZIP_ENTRIES = 2_000
MAX_ZIP_UNCOMPRESSED = 60 * 1024 * 1024


class UnsupportedFile(ValueError):
    """The upload is not a supported, well-formed document."""


@dataclass(frozen=True, slots=True)
class Detected:
    media_type: str
    extension: str


def _is_docx(data: bytes) -> bool:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            infos = zf.infolist()
            if len(infos) > MAX_ZIP_ENTRIES:
                raise UnsupportedFile("The Word document has too many parts.")
            if sum(i.file_size for i in infos) > MAX_ZIP_UNCOMPRESSED:
                raise UnsupportedFile("The Word document is too large when unpacked.")
            names = {i.filename for i in infos}
            return "word/document.xml" in names and "[Content_Types].xml" in names
    except zipfile.BadZipFile:
        return False


def _is_text(data: bytes) -> bool:
    if b"\x00" in data[:8192]:
        return False
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def detect(data: bytes) -> Detected:
    """Return the document type, or raise UnsupportedFile with a message for the user."""
    if not data:
        raise UnsupportedFile("The file is empty.")
    if data.startswith(b"%PDF-"):
        return Detected(PDF, ".pdf")
    if data.startswith(b"PK\x03\x04"):
        if _is_docx(data):
            return Detected(DOCX, ".docx")
        raise UnsupportedFile("Only Word .docx documents are supported (not other Office or ZIP files).")
    if data.startswith(b"\xd0\xcf\x11\xe0"):
        raise UnsupportedFile("Old Word .doc files are not supported. Save it as .docx or PDF and upload again.")
    if _is_text(data):
        return Detected(TXT, ".txt")
    raise UnsupportedFile("Upload a PDF, Word (.docx) or plain-text file.")


def safe_display_name(name: str | None, extension: str) -> str:
    """A file name safe to store and to send back in Content-Disposition."""
    base = (name or "document").replace("\\", "/").rsplit("/", 1)[-1]
    cleaned = "".join(ch for ch in base if ch.isprintable() and ch not in '"<>:|?*;').strip(" .")
    stem = cleaned.rsplit(".", 1)[0] if "." in cleaned else cleaned
    return f"{(stem or 'document')[:120]}{extension}"
