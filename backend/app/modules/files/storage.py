"""Document storage behind a small interface (local volume now; S3-compatible later)."""

from __future__ import annotations

import os
import secrets
import time
from collections.abc import Iterator
from functools import lru_cache
from pathlib import Path
from typing import Protocol

from app.core.config import get_settings


class Storage(Protocol):
    def put(self, data: bytes, extension: str) -> str: ...
    def get(self, key: str) -> bytes: ...
    def delete(self, key: str) -> None: ...
    def keys_older_than(self, seconds: float) -> Iterator[str]: ...


class LocalStorage:
    """Files under ``root/ab/<random>.<ext>``. Keys are random (256-bit), never derived from
    user input, so path traversal and name guessing are impossible."""

    def __init__(self, root: str) -> None:
        self._root = Path(root).resolve()

    def _path(self, key: str) -> Path:
        if not key or "/" in key.replace("/", "", 1) or ".." in key or "\\" in key:
            raise ValueError("invalid storage key")
        path = (self._root / key).resolve()
        if self._root not in path.parents:
            raise ValueError("invalid storage key")
        return path

    def put(self, data: bytes, extension: str) -> str:
        token = secrets.token_hex(32)
        key = f"{token[:2]}/{token}{extension}"
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".part")
        tmp.write_bytes(data)
        os.replace(tmp, path)  # atomic: readers never see a half-written file
        return key

    def get(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)

    def keys_older_than(self, seconds: float) -> Iterator[str]:
        """Stored keys (including abandoned '.part' files) last modified more than ``seconds`` ago."""
        if not self._root.exists():
            return
        cutoff = time.time() - seconds
        for path in self._root.glob("*/*"):
            if path.is_file() and path.stat().st_mtime < cutoff:
                yield f"{path.parent.name}/{path.name}"


@lru_cache
def get_storage() -> Storage:
    return LocalStorage(get_settings().storage_dir)
