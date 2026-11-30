"""System email (password resets, invitations). Candidate outreach is a separate,
approval-gated channel built in Phase 8 (ADR-011/014).

Requests never wait for SMTP: endpoints get a ``DeferredMailer`` that sends after the
response. That keeps responses fast and, for "forgot password", makes the response time the
same whether or not the address has an account.
"""

from __future__ import annotations

import logging
import smtplib
import ssl
from dataclasses import dataclass, field
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Protocol

from fastapi import BackgroundTasks, Depends

from app.core.config import Environment, get_settings
from app.core.ids import uuid7

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Mail:
    to: str
    subject: str
    text: str


class Mailer(Protocol):
    def send(self, mail: Mail) -> None: ...


def build_message(mail: Mail, sender: str) -> EmailMessage:
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = sender, mail.to, mail.subject
    msg["Date"] = formatdate(localtime=False)
    msg["Message-ID"] = make_msgid(domain=sender.rpartition("@")[2] or "localhost")
    msg["Auto-Submitted"] = "auto-generated"  # RFC 3834: suppress auto-replies
    msg.set_content(mail.text)
    return msg


class SmtpMailer:
    """GoDaddy SMTP: implicit TLS on 465 by default, STARTTLS otherwise. Never plain text."""

    def __init__(self, host: str, port: int, use_ssl: bool, username: str, password: str, sender: str) -> None:
        self._host, self._port, self._ssl = host, port, use_ssl
        self._user, self._password, self._sender = username, password, sender

    def send(self, mail: Mail) -> None:
        msg = build_message(mail, self._sender)
        context = ssl.create_default_context()
        if self._ssl:
            with smtplib.SMTP_SSL(self._host, self._port, context=context, timeout=20) as smtp:
                smtp.login(self._user, self._password)
                smtp.send_message(msg)
        else:
            with smtplib.SMTP(self._host, self._port, timeout=20) as smtp:
                smtp.starttls(context=context)
                smtp.login(self._user, self._password)
                smtp.send_message(msg)


class FileMailer:
    """Development only: writes each email as an .eml file (open it in any mail program).
    Links are not written to the log, because logs must never contain tokens."""

    def __init__(self, directory: str, sender: str) -> None:
        self._dir, self._sender = Path(directory), sender or "no-reply@localhost"

    def send(self, mail: Mail) -> None:
        self._dir.mkdir(parents=True, exist_ok=True)
        path = self._dir / f"{uuid7()}.eml"
        path.write_bytes(bytes(build_message(mail, self._sender)))
        log.warning("DEV MAIL not sent; written to %s", path)


@dataclass
class MemoryMailer:
    """Tests: keeps sent mail in a list."""

    outbox: list[Mail] = field(default_factory=list)

    def send(self, mail: Mail) -> None:
        self.outbox.append(mail)


def send_safely(mailer: Mailer, mail: Mail) -> None:
    """Failures are logged, never raised: the HTTP response has already been sent."""
    try:
        mailer.send(mail)
    except Exception:
        log.exception("system email could not be sent (subject=%r)", mail.subject)


class DeferredMailer:
    """Queues mail on FastAPI BackgroundTasks; it is sent after the response."""

    def __init__(self, tasks: BackgroundTasks, inner: Mailer) -> None:
        self._tasks, self._inner = tasks, inner

    def send(self, mail: Mail) -> None:
        self._tasks.add_task(send_safely, self._inner, mail)


@lru_cache
def get_mailer() -> Mailer:
    s = get_settings()
    if s.smtp_host and s.smtp_username and s.mail_from:
        return SmtpMailer(s.smtp_host, s.smtp_port, s.smtp_use_ssl, s.smtp_username, s.smtp_password, s.mail_from)
    if s.app_env is Environment.PRODUCTION:
        raise RuntimeError("SMTP is not configured; production cannot send password-reset email")
    if s.app_env is Environment.TEST:
        return MemoryMailer()
    return FileMailer(s.mail_outbox_dir, s.mail_from)


def get_deferred_mailer(tasks: BackgroundTasks, inner: Annotated[Mailer, Depends(get_mailer)]) -> Mailer:
    return DeferredMailer(tasks, inner)


MailerDep = Annotated[Mailer, Depends(get_deferred_mailer)]
