"""Application-level encryption for secrets stored in the database.

Used for TOTP secrets and integration credentials (docs/02 section 5). AES-256-GCM with a
random 96-bit nonce. The ciphertext records which key encrypted it, so keys can be rotated:
add a new key at the front of ENCRYPTION_KEYS, re-encrypt, then remove the old key.

Format: b"v1:" + key_id + b":" + nonce(12) + ciphertext+tag
"""

from __future__ import annotations

import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_PREFIX = b"v1:"


class DecryptionError(Exception):
    """Ciphertext is corrupt, was tampered with, or its key is not configured."""


class SecretBox:
    def __init__(self, keyring: dict[str, bytes]) -> None:
        if not keyring:
            raise ValueError("at least one encryption key is required")
        self._keys = dict(keyring)
        self._current_id = next(iter(keyring))

    @property
    def current_key_id(self) -> str:
        return self._current_id

    def encrypt(self, plaintext: str, *, context: str) -> bytes:
        """Encrypt ``plaintext``. ``context`` (e.g. "user.mfa:<id>") is bound as associated
        data, so a ciphertext copied to another row or purpose fails to decrypt."""
        nonce = os.urandom(12)
        ct = AESGCM(self._keys[self._current_id]).encrypt(
            nonce, plaintext.encode("utf-8"), context.encode("utf-8")
        )
        return _PREFIX + self._current_id.encode("ascii") + b":" + nonce + ct

    def decrypt(self, blob: bytes, *, context: str) -> str:
        if not blob.startswith(_PREFIX):
            raise DecryptionError("unknown ciphertext format")
        key_id_bytes, sep, rest = blob[len(_PREFIX) :].partition(b":")
        if not sep or len(rest) < 12 + 16:
            raise DecryptionError("truncated ciphertext")
        key = self._keys.get(key_id_bytes.decode("ascii", "replace"))
        if key is None:
            raise DecryptionError("ciphertext key is not configured")
        try:
            plain = AESGCM(key).decrypt(rest[:12], rest[12:], context.encode("utf-8"))
        except InvalidTag as exc:
            raise DecryptionError("ciphertext failed authentication") from exc
        return plain.decode("utf-8")

    def needs_reencrypt(self, blob: bytes) -> bool:
        """True when the value was encrypted with an older key."""
        return not blob.startswith(_PREFIX + self._current_id.encode("ascii") + b":")
