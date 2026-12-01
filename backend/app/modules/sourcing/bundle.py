"""Resume bundles: several resumes uploaded at once, or one ZIP of resumes.

Each resume is still checked on its own (type by content, size, virus scan) by the files module.
Names are guessed locally from the text or the file name; the recruiter checks them before import.
"""

from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass
from pathlib import PurePosixPath

from app.modules.files.inspect import MAX_ZIP_UNCOMPRESSED

MAX_FILES = 100
RESUME_SUFFIXES = (".pdf", ".docx", ".txt")


class BundleError(ValueError):
    """The bundle cannot be imported; the message is shown to the user."""


@dataclass(frozen=True, slots=True)
class BundleFile:
    name: str
    data: bytes


def is_zip_bundle(data: bytes) -> bool:
    """A ZIP that is not itself a Word document."""
    if not data.startswith(b"PK\x03\x04"):
        return False
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            return "word/document.xml" not in zf.namelist()
    except zipfile.BadZipFile:
        return False


def unzip(data: bytes, max_file_bytes: int) -> list[BundleFile]:
    """Resume files inside a ZIP. Folders, hidden files and other types are skipped; nothing is
    written to disk and paths inside the archive are never used as file system paths."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise BundleError("The ZIP file is damaged.") from exc
    with zf:
        infos = [i for i in zf.infolist() if not i.is_dir()]
        wanted = [i for i in infos
                  if PurePosixPath(i.filename).suffix.lower() in RESUME_SUFFIXES
                  and not any(p.startswith((".", "__MACOSX")) for p in PurePosixPath(i.filename).parts)]
        if not wanted:
            raise BundleError("The ZIP file has no PDF, Word (.docx) or text resumes in it.")
        if len(wanted) > MAX_FILES:
            raise BundleError(f"The ZIP file has {len(wanted)} resumes; import at most {MAX_FILES} at a time.")
        if sum(i.file_size for i in wanted) > MAX_ZIP_UNCOMPRESSED:
            raise BundleError("The ZIP file is too large when unpacked.")
        out: list[BundleFile] = []
        for i in wanted:
            if i.file_size > max_file_bytes:
                out.append(BundleFile(PurePosixPath(i.filename).name, b""))  # rejected later with a reason
                continue
            with zf.open(i) as fh:
                out.append(BundleFile(PurePosixPath(i.filename).name, fh.read(max_file_bytes + 1)))
        return out


_NOT_A_NAME = re.compile(
    r"\b(resume|curriculum|vitae|cv|profile|email|e-mail|phone|mobile|contact|address|objective|summary|"
    r"engineer|developer|experience|skills|linkedin|www|http)\b", re.IGNORECASE)
_NAME_LINE = re.compile(r"^[A-Za-z][A-Za-z.'\-]*(?:\s+[A-Za-z][A-Za-z.'\-]*){1,3}$")


def guess_name(text: str, file_name: str) -> str | None:
    """The first short line that looks like a person's name, else a name from the file name."""
    for line in text.splitlines()[:8]:
        candidate = " ".join(line.replace("Name:", " ").replace("NAME:", " ").split())
        if _NAME_LINE.match(candidate) and not _NOT_A_NAME.search(candidate) and len(candidate) <= 60:
            return candidate.title() if candidate.isupper() else candidate
    stem = re.sub(r"[_\-.()\[\]]+", " ", PurePosixPath(file_name).stem)
    stem = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", stem)  # MeeraNair -> Meera Nair
    cleaned = re.sub(r"(?i)\b(resume|cv|profile|updated|final|latest|naukri|linkedin)\b", " ", stem)
    cleaned = re.sub(r"\d+", " ", cleaned)
    words = [w for w in cleaned.split() if len(w) > 1][:4]
    if len(words) >= 2:  # one word is too weak to treat as a name
        return " ".join(w.capitalize() if w.islower() or w.isupper() else w for w in words)
    return None
