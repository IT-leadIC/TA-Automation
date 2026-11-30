"""Virus scanning through clamd's INSTREAM command (ClamAV TCP protocol).

Production requires a scanner (Settings validation). In development without ClamAV, files are
recorded as ``not_scanned`` so it is always visible which files were never checked.
"""

from __future__ import annotations

import logging
import socket
import struct
from dataclasses import dataclass
from functools import lru_cache
from typing import Protocol

from app.core.config import get_settings

log = logging.getLogger(__name__)

_CHUNK = 64 * 1024


@dataclass(frozen=True, slots=True)
class ScanResult:
    status: str  # clean | infected | not_scanned | error
    detail: str | None = None


class Scanner(Protocol):
    def scan(self, data: bytes) -> ScanResult: ...


class ClamdScanner:
    def __init__(self, host: str, port: int, timeout: float = 30.0) -> None:
        self._addr, self._timeout = (host, port), timeout

    def scan(self, data: bytes) -> ScanResult:
        try:
            with socket.create_connection(self._addr, timeout=self._timeout) as sock:
                sock.sendall(b"zINSTREAM\0")
                for start in range(0, len(data), _CHUNK):
                    chunk = data[start : start + _CHUNK]
                    sock.sendall(struct.pack(">I", len(chunk)) + chunk)
                sock.sendall(struct.pack(">I", 0))
                reply = b""
                while not reply.endswith(b"\0"):
                    part = sock.recv(4096)
                    if not part:
                        break
                    reply += part
        except OSError:
            log.exception("virus scanner unreachable")
            return ScanResult("error", "Virus scanner unavailable")
        return parse_reply(reply.rstrip(b"\0").decode("utf-8", "replace"))


def parse_reply(text: str) -> ScanResult:
    """clamd replies 'stream: OK', 'stream: <Signature> FOUND' or '... ERROR'."""
    if text.endswith("OK"):
        return ScanResult("clean")
    if text.endswith("FOUND"):
        signature = text.removeprefix("stream:").removesuffix("FOUND").strip()
        return ScanResult("infected", signature[:200] or "malware")
    return ScanResult("error", text[:200] or "Unexpected scanner reply")


class NotScanned:
    def scan(self, data: bytes) -> ScanResult:
        return ScanResult("not_scanned", "No virus scanner configured (development)")


@lru_cache
def get_scanner() -> Scanner:
    s = get_settings()
    return ClamdScanner(s.clamav_host, s.clamav_port) if s.clamav_host else NotScanned()
