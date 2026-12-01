"""Calendar invitations (RFC 5545, iTIP ``METHOD:REQUEST``) sent as an email attachment (ADR-014).

The candidate's mail program shows Accept/Decline. Changing an invite re-sends it with the same
UID and a higher SEQUENCE; cancelling sends ``METHOD:CANCEL``.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime


@dataclass(frozen=True, slots=True)
class Invite:
    uid: str
    sequence: int
    start: datetime  # timezone-aware
    end: datetime
    summary: str
    description: str
    location: str | None
    url: str | None
    organizer_email: str
    organizer_name: str
    attendee_email: str
    attendee_name: str
    cancelled: bool = False


def _escape(text: str) -> str:
    return (text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
            .replace("\r\n", "\\n").replace("\n", "\\n"))


def _param(text: str) -> str:
    """Parameter values (CN=...) cannot contain quotes; quote them when they contain separators."""
    cleaned = text.replace('"', "'")
    return f'"{cleaned}"' if any(c in cleaned for c in ",;:") else cleaned


def _utc(dt: datetime) -> str:
    if dt.tzinfo is None:
        raise ValueError("invite times must be timezone-aware")
    return dt.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


def _fold(line: str) -> str:
    """Lines longer than 75 octets continue on the next line after CRLF + space."""
    out, current = [], b""
    for ch in line:
        b = ch.encode("utf-8")
        if len(current) + len(b) > 75:
            out.append(current.decode("utf-8"))
            current = b" " + b
        else:
            current += b
    out.append(current.decode("utf-8"))
    return "\r\n".join(out)


def build(inv: Invite, now: datetime | None = None) -> str:
    if inv.end <= inv.start:
        raise ValueError("the invite must end after it starts")
    method = "CANCEL" if inv.cancelled else "REQUEST"
    lines = [
        "BEGIN:VCALENDAR",
        "PRODID:-//LeadIC Design//LeadIC Recruit//EN",
        "VERSION:2.0",
        "CALSCALE:GREGORIAN",
        f"METHOD:{method}",
        "BEGIN:VEVENT",
        f"UID:{inv.uid}",
        f"SEQUENCE:{inv.sequence}",
        f"DTSTAMP:{_utc(now or datetime.now(UTC))}",
        f"DTSTART:{_utc(inv.start)}",
        f"DTEND:{_utc(inv.end)}",
        f"SUMMARY:{_escape(inv.summary)}",
        f"DESCRIPTION:{_escape(inv.description)}",
    ]
    if inv.location:
        lines.append(f"LOCATION:{_escape(inv.location)}")
    if inv.url:
        lines.append(f"URL:{inv.url}")
    lines += [
        f"ORGANIZER;CN={_param(inv.organizer_name)}:mailto:{inv.organizer_email}",
        f"ATTENDEE;CN={_param(inv.attendee_name)};ROLE=REQ-PARTICIPANT;PARTSTAT=NEEDS-ACTION;RSVP=TRUE:"
        f"mailto:{inv.attendee_email}",
        f"STATUS:{'CANCELLED' if inv.cancelled else 'CONFIRMED'}",
        "TRANSP:OPAQUE",
        "END:VEVENT",
        "END:VCALENDAR",
    ]
    return "\r\n".join(_fold(line) for line in lines) + "\r\n"
