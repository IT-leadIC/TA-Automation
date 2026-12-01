"""Reading candidate replies: header matching, reply text and opt-out detection (no database)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from email import message_from_bytes, policy
from email.message import EmailMessage
from email.utils import parseaddr

MAX_TEXT = 5_000

_QUOTE_START = re.compile(
    r"^(On .{5,200} wrote:|-----\s*Original Message\s*-----|From: .+|Sent from my .+)$", re.IGNORECASE | re.MULTILINE)
_OPT_OUT = re.compile(
    r"\b(unsubscribe|remove me|do not contact|don't contact|dont contact|stop (?:contacting|messaging|emailing)|"
    r"not interested in (?:any )?further)\b|^\s*stop\s*[.!]?\s*$", re.IGNORECASE | re.MULTILINE)
_TAGS = re.compile(r"<[^>]+>")


@dataclass(frozen=True, slots=True)
class Reply:
    message_id: str | None
    in_reply_to: list[str]  # In-Reply-To and References, newest first
    from_email: str
    subject: str
    text: str
    automatic: bool


def _ids(value: str | None) -> list[str]:
    return re.findall(r"<[^<>\s]+>", value or "")


def _body(msg: EmailMessage) -> str:
    part = msg.get_body(preferencelist=("plain", "html"))
    if part is None:
        return ""
    try:
        content = part.get_content()
    except (LookupError, ValueError):
        return ""
    if part.get_content_type() == "text/html":
        content = _TAGS.sub(" ", re.sub(r"(?i)<br\s*/?>|</p>", "\n", content))
    return str(content)


def reply_only(text: str) -> str:
    """The new text, without the quoted earlier message."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    m = _QUOTE_START.search(text)
    head = text[: m.start()] if m else text
    lines = [ln for ln in head.splitlines() if not ln.lstrip().startswith(">")]
    return "\n".join(lines).strip()[:MAX_TEXT]


def parse(raw: bytes) -> Reply:
    msg = message_from_bytes(raw, policy=policy.default)
    if not isinstance(msg, EmailMessage):  # pragma: no cover - policy.default always builds EmailMessage
        raise ValueError("unexpected message type")
    auto = (msg.get("Auto-Submitted", "no").lower() != "no"
            or msg.get("X-Autoreply") is not None
            or msg.get("Precedence", "").lower() in ("bulk", "auto_reply", "junk")
            or msg.get_content_type() == "multipart/report")
    refs = _ids(msg.get("In-Reply-To")) + list(reversed(_ids(msg.get("References"))))
    return Reply(
        message_id=next(iter(_ids(msg.get("Message-ID"))), None),
        in_reply_to=list(dict.fromkeys(refs)),
        from_email=parseaddr(msg.get("From", ""))[1].lower(),
        subject=str(msg.get("Subject", ""))[:300],
        text=reply_only(_body(msg)),
        automatic=auto,
    )


def is_opt_out(text: str) -> bool:
    """Conservative: only clear requests to stop, in the first lines of the reply."""
    return bool(_OPT_OUT.search(text[:400]))
