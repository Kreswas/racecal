"""Hand-written schedules: sources/<series>/<season>.yaml

Times are local to the track and get converted with the circuit's time zone.

    series: dtm
    season: 2027
    events:
      - round: 1
        name: Oschersleben
        circuit: oschersleben          # id or alias in circuits.yaml
        tags: [special]                # optional
        sessions:
          - {type: practice, name: Practice 1, start: "2027-04-23 13:00", duration: 45m}
          - {type: race, name: Race 1, start: "2027-04-24 13:30", duration: 1h}
          - {type: race, name: Race 2, date: 2027-04-25}            # date known, time TBC
          - {type: race, name: Race, start: "2027-06-12 16:00", end: "2027-06-13 16:00"}

      - round: 2                       # only the weekend's dates are known so far
        name: Zandvoort
        circuit: zandvoort
        dates: [2027-05-14, 2027-05-16]

Optional per session: id (suffix, default = slug of name), status (cancelled, postponed, ...).
"""

from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import yaml

from racecal.adapters.base import Context, Result
from racecal.models import Event, Session, SessionType, Status, session_id

_DURATION = re.compile(r"^\s*(?:(\d+)\s*h)?\s*(?:(\d+)\s*m)?\s*$")


class SourceError(ValueError):
    pass


def parse_duration(text: str | int) -> timedelta:
    if isinstance(text, int):
        return timedelta(minutes=text)
    m = _DURATION.match(str(text))
    if not m or not any(m.groups()):
        raise SourceError(f"bad duration '{text}' (use e.g. 45m, 2h, 1h30m, 24h)")
    return timedelta(hours=int(m[1] or 0), minutes=int(m[2] or 0))


def parse_local(value: str | datetime, tz: ZoneInfo) -> datetime:
    if isinstance(value, datetime):
        naive = value.replace(tzinfo=None)
    else:
        try:
            naive = datetime.fromisoformat(str(value).strip().replace(" ", "T"))
        except ValueError:
            raise SourceError(f"bad local time '{value}' (use 'YYYY-MM-DD HH:MM')") from None
    return naive.replace(tzinfo=tz).astimezone(timezone.utc)


def _as_date(value) -> date:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError:
        raise SourceError(f"bad date '{value}' (use YYYY-MM-DD)") from None


def _utc_midnight(d: date) -> datetime:
    return datetime.combine(d, time(0), tzinfo=timezone.utc)


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def load(series_id: str, season: int, ctx: Context) -> Result | None:
    path = ctx.sources_dir / series_id / f"{season}.yaml"
    if not path.exists():
        return None
    doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if doc.get("series", series_id) != series_id or int(doc.get("season", season)) != season:
        raise SourceError(f"{path}: header says {doc.get('series')}/{doc.get('season')}")
    events = [_event(series_id, season, raw, ctx, path.name) for raw in doc.get("events", [])]
    return Result(events, f"manual {path.relative_to(ctx.root).as_posix()}") if events else None


def _event(series_id: str, season: int, raw: dict, ctx: Context, fname: str) -> Event:
    rnd = int(raw["round"])
    where = f"{fname} round {rnd}"
    circuit = ctx.circuits.get(raw["circuit"])
    tz = ZoneInfo(circuit.timezone)
    sessions: list[Session] = []

    if "dates" in raw:
        first, last = (_as_date(d) for d in raw["dates"])
        if last < first:
            raise SourceError(f"{where}: dates end before they start")
        sessions.append(Session(
            id=session_id(series_id, season, rnd, "weekend"), type=SessionType.other,
            name="Race weekend", startUtc=_utc_midnight(first), endUtc=_utc_midnight(last),
            timeConfirmed=False, status=Status(raw.get("status", "scheduled")),
        ))

    for s in raw.get("sessions", []):
        name = s["name"]
        suffix = s.get("id") or _slug(name)
        try:
            stype = SessionType(s.get("type", "other"))
        except ValueError:
            raise SourceError(f"{where}: unknown session type '{s.get('type')}'") from None
        if "start" in s:
            start = parse_local(s["start"], tz)
            if "end" in s:
                end = parse_local(s["end"], tz)
            elif "duration" in s:
                end = start + parse_duration(s["duration"])
            else:
                raise SourceError(f"{where} '{name}': give 'duration' or 'end'")
            confirmed = True
        elif "date" in s:
            start = end = _utc_midnight(_as_date(s["date"]))
            confirmed = False
        else:
            raise SourceError(f"{where} '{name}': needs 'start' (local time) or 'date'")
        sessions.append(Session(
            id=session_id(series_id, season, rnd, suffix), type=stype, name=name,
            startUtc=start, endUtc=end, timeConfirmed=confirmed,
            status=Status(s.get("status", "scheduled")),
        ))

    ids = [s.id for s in sessions]
    if len(ids) != len(set(ids)):
        raise SourceError(f"{where}: two sessions share an id; give one of them an explicit 'id'")
    if not sessions:
        raise SourceError(f"{where}: needs 'sessions' or 'dates'")
    sessions.sort(key=lambda s: s.startUtc)

    return Event(
        id=f"{series_id}-{season}-r{rnd:02d}", seriesId=series_id, season=season, round=rnd,
        name=raw["name"], tags=list(raw.get("tags", [])), circuit=circuit,
        sessions=sessions, updatedAt=ctx.now,
    )
