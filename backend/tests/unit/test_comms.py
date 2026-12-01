"""Messaging building blocks: placeholders, calendar invites, reply parsing, quiet hours (no database)."""

from __future__ import annotations

from datetime import UTC, datetime
from email import message_from_bytes, policy

import pytest

from app.modules.comms import ics, render
from app.modules.comms.inbound import is_opt_out, parse, reply_only
from app.modules.comms.service import IST, MessagingSettings, next_allowed
from app.modules.comms.transport import Outgoing, build_email


# --- placeholders ---------------------------------------------------------------------------
def test_render_fills_known_values_and_reports_missing() -> None:
    r = render.render("{{requirement.title}} role", "Hi {{ candidate.first_name }}, {{client.name}}",
                      {"requirement.title": "STA Engineer", "candidate.first_name": "Asha", "client.name": None})
    assert r.subject == "STA Engineer role"
    assert r.body == "Hi Asha, {{client.name}}"
    assert r.missing == ["client.name"]
    assert render.leftover(r.body) == ["{{client.name}}"]


def test_unknown_and_malformed_placeholders_are_found() -> None:
    assert render.unknown_placeholders("{{candidate.first_name}} {{candidate.age}} {{ oops }} {{x.y z}}") == [
        "{{ oops }}", "{{x.y z}}", "candidate.age"]
    assert render.unknown_placeholders("Plain text, {single} braces are fine") == []


@pytest.mark.parametrize(("name", "first"), [("Asha Rao", "Asha"), ("K. Ravi Kumar", "Ravi"), ("B Meera", "Meera"),
                                             ("Madonna", "Madonna")])
def test_first_name(name: str, first: str) -> None:
    assert render.first_name(name) == first


# --- calendar invites -----------------------------------------------------------------------
def _invite(**kw: object) -> ics.Invite:
    base: dict[str, object] = dict(
        uid="abc@leadic-recruit", sequence=0, start=datetime(2026, 12, 8, 10, 0, tzinfo=IST),
        end=datetime(2026, 12, 8, 11, 0, tzinfo=IST), summary="Interview: STA Engineer, round 1",
        description="Line one\nLine two; with, punctuation", location=None, url="https://meet.example.com/x",
        organizer_email="ravi@leadic.example", organizer_name="Ravi Recruiter",
        attendee_email="asha@example.com", attendee_name="Rao, Asha")
    base.update(kw)
    return ics.Invite(**base)  # type: ignore[arg-type]


def test_invite_is_a_utc_request_with_escaped_text() -> None:
    text = ics.build(_invite(), now=datetime(2026, 12, 1, tzinfo=UTC))
    assert text.endswith("\r\n") and "\n" not in text.replace("\r\n", "")
    assert "METHOD:REQUEST" in text and "STATUS:CONFIRMED" in text
    assert "DTSTART:20261208T043000Z" in text and "DTEND:20261208T053000Z" in text  # IST -> UTC
    assert "SUMMARY:Interview: STA Engineer\\, round 1" in text
    assert "DESCRIPTION:Line one\\nLine two\\; with\\, punctuation" in text
    assert 'ATTENDEE;CN="Rao, Asha";ROLE=REQ-PARTICIPANT' in text.replace("\r\n ", "")
    assert all(len(line.encode()) <= 75 for line in text.split("\r\n"))


def test_cancelled_invite_and_validation() -> None:
    assert "METHOD:CANCEL" in ics.build(_invite(cancelled=True, sequence=1))
    with pytest.raises(ValueError, match="end after"):
        ics.build(_invite(end=datetime(2026, 12, 8, 9, 0, tzinfo=IST)))
    with pytest.raises(ValueError, match="timezone"):
        ics.build(_invite(start=datetime(2026, 12, 8, 10, 0), end=datetime(2026, 12, 8, 11, 0)))  # noqa: DTZ001


def test_email_with_invite_attachment_and_reply_headers() -> None:
    msg = build_email(Outgoing(from_email="recruit@leadic.example", from_name="Ravi (LeadIC Design)",
                               to="asha@example.com", subject="Interview", text="See invite",
                               message_id="<m1@leadic.example>", reply_to="ravi@leadic.example",
                               in_reply_to="<r0@example.com>", ics=ics.build(_invite())))
    assert msg["Reply-To"] == "ravi@leadic.example" and msg["References"] == "<r0@example.com>"
    cal = next(p for p in msg.iter_attachments() if p.get_content_type() == "text/calendar")
    assert cal.get_param("method") == "REQUEST"


# --- replies --------------------------------------------------------------------------------
REPLY = (b"From: Asha Rao <Asha@Example.com>\r\nTo: ravi@leadic.example\r\nSubject: Re: STA role\r\n"
         b"Message-ID: <reply1@example.com>\r\nIn-Reply-To: <m1@leadic.example>\r\n"
         b"References: <m0@leadic.example> <m1@leadic.example>\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n"
         b"Yes, I am interested. Call me after 6.\r\n\r\nOn Mon, 7 Dec 2026, Ravi wrote:\r\n> Hi Asha\r\n")


def test_reply_parsing_keeps_only_the_new_text() -> None:
    r = parse(REPLY)
    assert r.message_id == "<reply1@example.com>"
    assert r.in_reply_to == ["<m1@leadic.example>", "<m0@leadic.example>"]
    assert r.from_email == "asha@example.com"
    assert r.text == "Yes, I am interested. Call me after 6."
    assert not r.automatic


def test_auto_replies_are_recognised() -> None:
    raw = REPLY.replace(b"Subject: Re: STA role", b"Auto-Submitted: auto-replied\r\nSubject: Out of office")
    assert parse(raw).automatic


def test_html_reply() -> None:
    raw = (b"From: a@example.com\r\nIn-Reply-To: <m1@x>\r\nContent-Type: text/html\r\n\r\n"
           b"<p>Not now<br>thanks</p><div>On Tue, X wrote:</div>")
    assert parse(raw).text.startswith("Not now\nthanks")


@pytest.mark.parametrize(("text", "expected"), [
    ("STOP", True), ("Please unsubscribe me", True), ("Kindly remove me from your list", True),
    ("Do not contact me again", True), ("stop.", True),
    ("I can start immediately, no need to stop my search", False), ("Interested! When can we talk?", False),
    ("Please don't stop sending updates", False),
])
def test_opt_out_detection_is_conservative(text: str, expected: bool) -> None:
    assert is_opt_out(text) is expected


def test_reply_only_drops_quoted_lines() -> None:
    assert reply_only("Sounds good\n> old text\n-----Original Message-----\nFrom: x") == "Sounds good"


# --- quiet hours ----------------------------------------------------------------------------
@pytest.mark.parametrize(("local", "expected"), [
    ("2026-12-07T10:00", "2026-12-07T10:00"),   # working hours: now
    ("2026-12-07T22:30", "2026-12-08T08:00"),   # evening: next morning
    ("2026-12-08T06:15", "2026-12-08T08:00"),   # early morning: same morning
])
def test_next_allowed(local: str, expected: str) -> None:
    now = datetime.fromisoformat(local).replace(tzinfo=IST)
    assert next_allowed(now, MessagingSettings()).astimezone(IST).replace(tzinfo=None) == \
        datetime.fromisoformat(expected)


def test_settings_reject_unknown_purposes() -> None:
    with pytest.raises(ValueError, match="unknown purposes"):
        MessagingSettings(approval_purposes=["rejection"])


def test_eml_roundtrip_is_parseable() -> None:
    msg = build_email(Outgoing(from_email="a@x.example", from_name="A", to="b@y.example", subject="Hi",
                               text="Body", message_id="<id@x.example>"))
    again = message_from_bytes(bytes(msg), policy=policy.default)
    assert again["Message-ID"] == "<id@x.example>"
