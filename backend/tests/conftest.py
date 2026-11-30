"""Shared test setup. Runs before any app module is imported."""

from __future__ import annotations

import base64
import os

# Settings are cached on first use, so the test environment must be in place first.
os.environ["APP_ENV"] = "test"
os.environ.setdefault("SECRET_KEY", "test-secret-key-0123456789-abcdefghijklmnop")
os.environ.setdefault("ENCRYPTION_KEYS", "k1:" + base64.urlsafe_b64encode(b"\x01" * 32).decode())
os.environ.setdefault("BASE_URL", "http://testserver")
os.environ["REDIS_URL"] = ""  # in-memory rate limiter
os.environ["SMTP_HOST"] = ""  # MemoryMailer
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL", "")
