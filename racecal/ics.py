"""iCalendar (RFC 5545) output."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Iterable

from racecal.models import Event, Series, Status

PRODID = "-//racecal//personal//EN"


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _fold(line: str) -> str:
    """Lines longer than 75 octets must be folded (continuation lines start with a space)."""
    raw = line.encode("utf-8")
    if len(raw) <= 75:
        return line
    parts, chunk = [], b""
    for ch in line:
        b = ch.encode("utf-8")
        if len(chunk) + len(b) > (75 if not parts else 74):
            parts.append(chunk.decode("utf-8"))
            chunk = b""
        chunk += b
    parts.append(chunk.decode("utf-8"))
    return "\r\n ".join(parts)


def _utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def build_calendar(
    name: str,
    events: Iterable[tuple[Series, Event]],
    now: datetime | None = None,
) -> str:
    now = now or datetime.now(timezone.utc)
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        f"PRODID:{PRODID}",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{_escape(name)}",
        "REFRESH-INTERVAL;VALUE=DURATION:PT6H",
        "X-PUBLISHED-TTL:PT6H",
    ]

    for series, event in events:
        location = ", ".join(p for p in (event.circuit.name, event.circuit.city, event.circuit.country) if p)
        for s in event.sessions:
            summary = f"{series.shortName} · {event.name} · {s.name}"
            if not s.timeConfirmed:
                summary += " (times TBC)" if s.id.endswith("-weekend") else " (time TBC)"
            lines += ["BEGIN:VEVENT", f"UID:{s.id}@racecal", f"DTSTAMP:{_utc(now)}",
                      f"LAST-MODIFIED:{_utc(event.updatedAt)}"]
            if s.timeConfirmed:
                lines += [f"DTSTART:{_utc(s.startUtc)}", f"DTEND:{_utc(s.endUtc)}"]
            else:
                # all-day DTEND is exclusive
                first, last = s.startUtc.date(), max(s.endUtc.date(), s.startUtc.date())
                lines += [f"DTSTART;VALUE=DATE:{first:%Y%m%d}",
                          f"DTEND;VALUE=DATE:{last + timedelta(days=1):%Y%m%d}"]
            lines += [f"SUMMARY:{_escape(summary)}", f"LOCATION:{_escape(location)}"]
            if s.status == Status.cancelled:
                lines.append("STATUS:CANCELLED")
            elif s.timeConfirmed:
                lines.append("STATUS:CONFIRMED")
            else:
                lines.append("STATUS:TENTATIVE")
            lines.append("END:VEVENT")

    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold(l) for l in lines) + "\r\n"
