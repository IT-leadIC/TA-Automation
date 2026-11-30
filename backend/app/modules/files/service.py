"""Accept an upload: size check, type detection by content, virus scan, store, record."""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass

from sqlalchemy.orm import Session as DbSession

from app.core.errors import AppError
from app.modules.files.inspect import Detected, UnsupportedFile, detect, safe_display_name
from app.modules.files.models import StoredFile
from app.modules.files.scanner import Scanner, ScanResult
from app.modules.files.storage import Storage


class UploadRejected(AppError):
    status_code, code, title = 422, "upload_rejected", "The file was not accepted"


class FileUnavailable(AppError):
    status_code, code, title = 409, "file_unavailable", "This file cannot be downloaded"


@dataclass(frozen=True, slots=True)
class AcceptedUpload:
    file: StoredFile
    data: bytes


@dataclass(frozen=True, slots=True)
class CheckedUpload:
    detected: Detected
    scan: ScanResult


def check_upload(scanner: Scanner, *, data: bytes, max_bytes: int) -> CheckedUpload:
    """Size, type (by content) and virus checks. Raises UploadRejected; stores nothing."""
    if len(data) > max_bytes:
        raise UploadRejected(f"The file is larger than {max_bytes // (1024 * 1024)} MB.")
    try:
        detected = detect(data)
    except UnsupportedFile as exc:
        raise UploadRejected(str(exc)) from exc
    result = scanner.scan(data)
    if result.status == "infected":
        raise UploadRejected("The file was blocked by the virus scanner and was not saved.")
    if result.status == "error":
        raise UploadRejected("The file could not be virus-scanned right now. Try again in a few minutes.")
    return CheckedUpload(detected, result)


def accept_upload(db: DbSession, storage: Storage, scanner: Scanner, *, data: bytes, filename: str | None,
                  max_bytes: int, uploaded_by: uuid.UUID) -> AcceptedUpload:
    """Validate and store a document. Infected files and scanner errors are rejected and
    NOT stored. The caller commits the transaction."""
    checked = check_upload(scanner, data=data, max_bytes=max_bytes)
    detected, result = checked.detected, checked.scan

    key = storage.put(data, detected.extension)
    record = StoredFile(
        storage_key=key,
        original_name=safe_display_name(filename, detected.extension),
        media_type=detected.media_type,
        size_bytes=len(data),
        sha256=hashlib.sha256(data).digest(),
        scan_status=result.status,
        scan_detail=result.detail,
        uploaded_by=uploaded_by,
    )
    db.add(record)
    db.flush()
    return AcceptedUpload(record, data)


def read_for_download(storage: Storage, file: StoredFile) -> bytes:
    if file.scan_status not in ("clean", "not_scanned"):
        raise FileUnavailable()
    return storage.get(file.storage_key)
