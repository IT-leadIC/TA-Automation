"""Application settings.

Values come from environment variables (or a `.env` file in development). Any setting can
instead be read from a file by setting ``<NAME>_FILE`` (Docker secrets); the file wins.
Nothing secret has a default: production refuses to start with missing or weak secrets.
"""

from __future__ import annotations

import base64
import binascii
import os
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_SECRET_FIELDS = (
    "SECRET_KEY",
    "ENCRYPTION_KEYS",
    "DATABASE_URL",
    "REDIS_URL",
    "SMTP_PASSWORD",
    "ANTHROPIC_API_KEY",
)


class Environment(StrEnum):
    DEVELOPMENT = "development"
    TEST = "test"
    PRODUCTION = "production"


def _load_file_secrets() -> dict[str, str]:
    """Read ``<NAME>_FILE`` variables for the secret fields."""
    found: dict[str, str] = {}
    for name in _SECRET_FIELDS:
        path = os.environ.get(f"{name}_FILE")
        if path:
            found[name.lower()] = Path(path).read_text(encoding="utf-8").strip()
    return found


def parse_encryption_keys(raw: str) -> dict[str, bytes]:
    """Parse ``"k1:base64,k0:base64"`` into an ordered ``{key_id: 32-byte key}`` mapping."""
    keys: dict[str, bytes] = {}
    for part in (p.strip() for p in raw.split(",") if p.strip()):
        key_id, sep, b64 = part.partition(":")
        if not sep or not key_id.isalnum():
            raise ValueError("each ENCRYPTION_KEYS entry must look like 'k1:<base64 key>'")
        try:
            key = base64.urlsafe_b64decode(b64 + "=" * (-len(b64) % 4))
        except (binascii.Error, ValueError) as exc:
            raise ValueError(f"encryption key '{key_id}' is not valid base64") from exc
        if len(key) != 32:
            raise ValueError(f"encryption key '{key_id}' must be 32 bytes (AES-256)")
        if key_id in keys:
            raise ValueError(f"duplicate encryption key id '{key_id}'")
        keys[key_id] = key
    return keys


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", case_sensitive=False
    )

    app_env: Environment = Environment.DEVELOPMENT
    base_url: str = "http://localhost:5173"
    log_level: str = "INFO"

    database_url: str = ""
    redis_url: str = ""

    secret_key: str = ""
    encryption_keys: str = ""

    session_idle_minutes: int = Field(30, ge=5, le=480)
    session_absolute_hours: int = Field(12, ge=1, le=72)
    session_cookie_name: str = "lr_session"
    csrf_cookie_name: str = "lr_csrf"

    login_max_failures: int = Field(5, ge=3, le=20)
    login_lockout_minutes: int = Field(15, ge=1, le=1440)
    password_min_length: int = Field(12, ge=12, le=128)
    password_reset_minutes: int = Field(30, ge=10, le=1440)
    mfa_required_roles: str = "admin,manager"
    trusted_proxy_count: int = Field(1, ge=0, le=3)

    smtp_host: str = ""
    smtp_port: int = 465
    smtp_use_ssl: bool = True
    smtp_username: str = ""
    smtp_password: str = ""
    mail_from: str = ""
    # Development only: when SMTP is not configured, emails are written here as .eml files.
    mail_outbox_dir: str = "var/outbox"
    # Candidate email (Phase 8). Recruiters without their own mailbox send through the SMTP account
    # above, with their own address as Reply-To; replies to it are read from this IMAP server.
    imap_host: str = ""
    imap_port: int = 993
    # auto = SMTP in production, .eml files in development, in-memory in tests.
    comms_transport: Literal["auto", "smtp", "file", "memory"] = "auto"

    # Documents (JDs now; resumes from Phase 4). Stored outside the web root under random names.
    storage_dir: str = "var/storage"
    max_upload_mb: int = Field(10, ge=1, le=50)
    # ClamAV daemon (clamd). Required in production; in development, files are marked "not scanned".
    clamav_host: str = ""
    clamav_port: int = 3310

    anthropic_api_key: str = ""
    ai_provider: str = "mock"
    # Google Gemini (ADR-027). The free tier may use submitted content to improve Google's products, so
    # by default only requirement data goes to Gemini; candidate tasks keep the built-in rules.
    gemini_api_key: str = ""
    gemini_model: str = "gemini-flash-latest"
    gemini_fallback_model: str = "gemini-flash-lite-latest"  # used when the main model is busy (free tier)
    gemini_candidate_data: bool = False

    @classmethod
    def settings_customise_sources(cls, settings_cls, init_settings, env_settings, dotenv_settings, file_secret_settings):  # type: ignore[no-untyped-def]  # noqa: E501
        def file_secrets() -> dict[str, Any]:
            return _load_file_secrets()

        # Order = priority: explicit init > *_FILE secrets > environment > .env
        return (init_settings, file_secrets, env_settings, dotenv_settings)

    @field_validator("ai_provider")
    @classmethod
    def _check_provider(cls, value: str) -> str:
        if value not in {"mock", "anthropic", "gemini"}:
            raise ValueError("AI_PROVIDER must be 'mock', 'anthropic' or 'gemini'")
        return value

    @model_validator(mode="after")
    def _check_production(self) -> Settings:
        keys = parse_encryption_keys(self.encryption_keys) if self.encryption_keys else {}
        if self.app_env is Environment.PRODUCTION:
            problems = []
            if len(self.secret_key) < 32:
                problems.append("SECRET_KEY must be at least 32 characters")
            if not keys:
                problems.append("ENCRYPTION_KEYS is required")
            if not self.database_url:
                problems.append("DATABASE_URL is required")
            if not self.redis_url:
                problems.append("REDIS_URL is required (rate limiting and background jobs)")
            if not (self.smtp_host and self.mail_from):
                problems.append("SMTP_HOST and MAIL_FROM are required (password reset, invites)")
            if not self.clamav_host:
                problems.append("CLAMAV_HOST is required (uploaded documents must be virus-scanned)")
            if not self.base_url.startswith("https://"):
                problems.append("BASE_URL must use https:// in production")
            if problems:
                raise ValueError("; ".join(problems))
        return self

    # --- derived values -----------------------------------------------------------
    @property
    def is_production(self) -> bool:
        return self.app_env is Environment.PRODUCTION

    @property
    def cookie_secure(self) -> bool:
        return self.base_url.startswith("https://")

    @property
    def public_origin(self) -> str:
        """scheme://host[:port] of BASE_URL, compared with the browser's Origin header."""
        scheme, _, rest = self.base_url.partition("://")
        return f"{scheme}://{rest.split('/', 1)[0]}".lower()

    @property
    def encryption_keyring(self) -> dict[str, bytes]:
        return parse_encryption_keys(self.encryption_keys)

    @property
    def mfa_required_role_codes(self) -> frozenset[str]:
        return frozenset(r.strip() for r in self.mfa_required_roles.split(",") if r.strip())


@lru_cache
def get_settings() -> Settings:
    return Settings()
