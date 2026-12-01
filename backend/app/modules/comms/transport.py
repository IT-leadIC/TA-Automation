"""Mail transport: SMTP to send, IMAP to read replies (GoDaddy, ADR-014).

TLS is always used (implicit TLS or STARTTLS); credentials never appear in logs or errors shown
to users. Replies are read with ``BODY.PEEK`` so the recruiter's own mail program still shows
them as unread.
"""

from __future__ import annotations

import imaplib
import logging
import re
import smtplib
import ssl
from dataclasses import dataclass, field
from email.message import EmailMessage
from email.utils import formataddr, formatdate
from functools import lru_cache
from pathlib import Path
from typing import Protocol

from app.core.config import Environment, get_settings
from app.core.ids import uuid7

log = logging.getLogger(__name__)
TIMEOUT = 20
MAX_FETCH = 50


class TransportError(Exception):
    """Sending or reading failed. ``str(exc)`` is safe to show and store (no credentials)."""


@dataclass(frozen=True, slots=True)
class Account:
    email: str
    display_name: str
    smtp_host: str
    smtp_port: int
    smtp_security: str  # ssl | starttls
    username: str
    password: str = field(repr=False)
    imap_host: str | None = None
    imap_port: int | None = None


@dataclass(frozen=True, slots=True)
class Outgoing:
    from_email: str
    from_name: str
    to: str
    subject: str
    text: str
    message_id: str
    reply_to: str | None = None
    in_reply_to: str | None = None
    ics: str | None = None
    ics_method: str = "REQUEST"


def build_email(o: Outgoing) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = formataddr((o.from_name, o.from_email))
    msg["To"] = o.to
    msg["Subject"] = o.subject
    msg["Date"] = formatdate(localtime=False)
    msg["Message-ID"] = o.message_id
    if o.reply_to:
        msg["Reply-To"] = o.reply_to
    if o.in_reply_to:
        msg["In-Reply-To"] = o.in_reply_to
        msg["References"] = o.in_reply_to
    msg.set_content(o.text)
    if o.ics:
        # text/calendar with a METHOD parameter is what mail programs turn into an invitation.
        msg.add_attachment(o.ics.encode("utf-8"), maintype="text", subtype="calendar",
                           filename="invite.ics", params={"method": o.ics_method, "charset": "utf-8"})
    return msg


@dataclass(frozen=True, slots=True)
class Fetched:
    uidvalidity: int
    last_uid: int
    messages: list[bytes]


class Transport(Protocol):
    def send(self, account: Account, msg: EmailMessage) -> None: ...
    def verify(self, account: Account) -> None: ...
    def fetch(self, account: Account, uidvalidity: int | None, last_uid: int | None) -> Fetched: ...


def _safe(exc: Exception) -> str:
    text = str(exc) or exc.__class__.__name__
    return re.sub(r"[^\x20-\x7e]", " ", text)[:200]


class SmtpImapTransport:
    def _smtp(self, a: Account) -> smtplib.SMTP:
        ctx = ssl.create_default_context()
        if a.smtp_security == "ssl":
            smtp: smtplib.SMTP = smtplib.SMTP_SSL(a.smtp_host, a.smtp_port, context=ctx, timeout=TIMEOUT)
        else:
            smtp = smtplib.SMTP(a.smtp_host, a.smtp_port, timeout=TIMEOUT)
            smtp.starttls(context=ctx)
        smtp.login(a.username, a.password)
        return smtp

    def send(self, account: Account, msg: EmailMessage) -> None:
        try:
            with self._smtp(account) as smtp:
                smtp.send_message(msg)
        except smtplib.SMTPAuthenticationError as exc:
            raise TransportError("The mail server refused the sign-in. Check the app password.") from exc
        except smtplib.SMTPRecipientsRefused as exc:
            raise TransportError("The mail server refused the recipient address.") from exc
        except (smtplib.SMTPException, OSError) as exc:
            raise TransportError(f"Could not send: {_safe(exc)}") from exc

    def _imap(self, a: Account) -> imaplib.IMAP4_SSL:
        if not a.imap_host:
            raise TransportError("No IMAP server is set for this mailbox.")
        imap = imaplib.IMAP4_SSL(a.imap_host, a.imap_port or 993, ssl_context=ssl.create_default_context(),
                                 timeout=TIMEOUT)
        imap.login(a.username, a.password)
        return imap

    def verify(self, account: Account) -> None:
        try:
            with self._smtp(account):
                pass
        except smtplib.SMTPAuthenticationError as exc:
            raise TransportError("Sending: the mail server refused the sign-in. Check the app password.") from exc
        except (smtplib.SMTPException, OSError) as exc:
            raise TransportError(f"Sending: {_safe(exc)}") from exc
        if account.imap_host:
            try:
                imap = self._imap(account)
                imap.logout()
            except (imaplib.IMAP4.error, OSError) as exc:
                raise TransportError(f"Reading replies: {_safe(exc)}") from exc

    def fetch(self, account: Account, uidvalidity: int | None, last_uid: int | None) -> Fetched:
        try:
            imap = self._imap(account)
            try:
                typ, _ = imap.select("INBOX", readonly=True)
                if typ != "OK":
                    raise TransportError("The inbox could not be opened.")
                raw_validity = (imap.untagged_responses.get("UIDVALIDITY") or [b"0"])[0]
                validity = int(raw_validity if isinstance(raw_validity, bytes) else raw_validity[0])
                _, data = imap.uid("SEARCH", "ALL")
                uids = [int(x) for x in (data[0] or b"").split()]
                if not uids:
                    return Fetched(validity, last_uid or 0, [])
                if validity != uidvalidity or last_uid is None:
                    # First poll (or the mailbox was rebuilt): start from now, do not import old mail.
                    return Fetched(validity, max(uids), [])
                new = [u for u in uids if u > last_uid][:MAX_FETCH]
                messages = []
                for u in new:
                    _, parts = imap.uid("FETCH", str(u), "(BODY.PEEK[])")
                    raw = next((p[1] for p in parts if isinstance(p, tuple)), None)
                    if raw:
                        messages.append(bytes(raw))
                return Fetched(validity, max(new) if new else last_uid, messages)
            finally:
                imap.logout()
        except (imaplib.IMAP4.error, OSError) as exc:
            raise TransportError(f"Reading replies: {_safe(exc)}") from exc


@dataclass
class MemoryTransport:
    """Tests: records sent mail; ``inbox`` holds raw messages to be fetched per mailbox address."""

    sent: list[tuple[Account, EmailMessage]] = field(default_factory=list)
    inbox: dict[str, list[bytes]] = field(default_factory=dict)
    fail_with: str | None = None

    def send(self, account: Account, msg: EmailMessage) -> None:
        if self.fail_with:
            raise TransportError(self.fail_with)
        self.sent.append((account, msg))

    def verify(self, account: Account) -> None:
        if self.fail_with:
            raise TransportError(self.fail_with)

    def fetch(self, account: Account, uidvalidity: int | None, last_uid: int | None) -> Fetched:
        pending = self.inbox.pop(account.email, [])
        return Fetched(1, (last_uid or 0) + len(pending), pending)


class FileTransport:
    """Development: writes each email to an .eml file instead of sending it."""

    def __init__(self, directory: str) -> None:
        self._dir = Path(directory)

    def send(self, account: Account, msg: EmailMessage) -> None:
        self._dir.mkdir(parents=True, exist_ok=True)
        path = self._dir / f"{uuid7()}.eml"
        path.write_bytes(bytes(msg))
        log.warning("DEV candidate email not sent; written to %s", path)

    def verify(self, account: Account) -> None:
        return None

    def fetch(self, account: Account, uidvalidity: int | None, last_uid: int | None) -> Fetched:
        return Fetched(uidvalidity or 1, last_uid or 0, [])


@lru_cache
def get_transport() -> Transport:
    s = get_settings()
    choice: str = s.comms_transport
    if choice == "auto":
        choice = {Environment.PRODUCTION: "smtp", Environment.TEST: "memory"}.get(s.app_env, "file")
    if choice == "smtp":
        return SmtpImapTransport()
    if choice == "memory":
        return MemoryTransport()
    return FileTransport(s.mail_outbox_dir)
