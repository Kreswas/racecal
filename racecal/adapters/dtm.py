"""DTM from the JSON API behind dtm.com.

  api.dtm.com/data?query=events&lang=en            all events, every year and series
  api.dtm.com/data?query=eventDetails&slug=<slug>   one event incl. timetable

Timetable rows have start and end in UTC; DTM's own rows have raceSeries "DTM",
support series are in the same list. Event start/end are local midnight in UTC.
"""

from __future__ import annotations

import re
import time as _time
from datetime import date, datetime, time, timezone
from typing import Any
from zoneinfo import ZoneInfo

from racecal.adapters.base import Context, Result
from racecal.models import Event, Session, SessionType, session_id

SERIES_ID = "dtm"
API = "https://api.dtm.com/data"

SESSION_TYPES = [
    ("practice", SessionType.practice),
    ("quali", SessionType.qualifying),       # also matches the source's "Qualiyfing" typo
    ("warm", SessionType.warmup),
    ("race", SessionType.race),
]


def load(series_id: str, season: int, ctx: Context) -> Result | None:
    r = ctx.client.get(API, params={"query": "events", "lang": "en"})
    r.raise_for_status()
    listing = season_events(r.json(), season)
    if not listing:
        return None
    details = {}
    for ev in listing:
        d = ctx.client.get(API, params={"query": "eventDetails", "slug": ev["slug"], "lang": "en"})
        d.raise_for_status()
        found = d.json().get("events") or []
        details[ev["slug"]] = found[0] if found else {}
        _time.sleep(1)
    events = transform(listing, details, season, ctx)
    return Result(events, f"api.dtm.com events (season {season})") if events else None


def season_events(payload: dict[str, Any], season: int) -> list[dict[str, Any]]:
    return [e for e in payload.get("events", [])
            if "DTM" in (e.get("raceSeries") or []) and e.get("eventCategory") == f"DTM {season}"
            and e.get("eventNumber") and not e.get("hideOnOverview")]


def _utc(iso: str) -> datetime:
    return datetime.fromisoformat(iso).astimezone(timezone.utc)


def _local_date(iso: str, tz: ZoneInfo) -> date:
    return _utc(iso).astimezone(tz).date()


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _is_dtm(row: dict[str, Any]) -> bool:
    series = row.get("raceSeries")
    names = series if isinstance(series, list) else [series]
    return "DTM" in names or (row.get("headline") or "").strip().upper() == "DTM"


def transform(listing: list[dict], details: dict[str, dict], season: int, ctx: Context) -> list[Event]:
    events = []
    for ev in sorted(listing, key=lambda e: e["eventNumber"]):
        rnd = int(ev["eventNumber"])
        track = (ev.get("racetrack") or {}).get("name", "")
        circuit = ctx.circuits.find(track) or ctx.circuits.find_by_name(track)
        if circuit is None:
            raise KeyError(f"dtm: racetrack '{track}' not in circuits.yaml")
        tz = ZoneInfo(circuit.timezone)
        sessions = []
        for row in details.get(ev["slug"], {}).get("timetable") or []:
            if not _is_dtm(row) or not row.get("start"):
                continue
            label = re.sub(r"^quali\w*", "Qualifying", (row.get("label") or "").strip(), flags=re.I)  # "Qualiyfing 2"
            stype = next((t for key, t in SESSION_TYPES if key in label.lower()), None)
            if stype is None:
                ctx.warn(f"dtm: unknown session '{label}' at {ev['name']}, skipped")
                continue
            start = _utc(row["start"])
            end = _utc(row["end"]) if row.get("end") else start
            sessions.append(Session(id=session_id(SERIES_ID, season, rnd, _slug(label)), type=stype,
                                    name=label, startUtc=start, endUtc=max(end, start)))
        if not any(s.type == SessionType.race for s in sessions):
            first, last = _local_date(ev["startTime"], tz), _local_date(ev["endTime"], tz)
            sessions = [Session(
                id=session_id(SERIES_ID, season, rnd, "weekend"), type=SessionType.other, name="Race weekend",
                timeConfirmed=False, startUtc=datetime.combine(first, time(0), timezone.utc),
                endUtc=datetime.combine(last, time(0), timezone.utc))]
        ids = [s.id for s in sessions]
        if len(ids) != len(set(ids)):
            ctx.warn(f"dtm: duplicate session names at {ev['name']}")
            sessions = list({s.id: s for s in sessions}.values())
        sessions.sort(key=lambda s: s.startUtc)
        events.append(Event(
            id=f"{SERIES_ID}-{season}-r{rnd:02d}", seriesId=SERIES_ID, season=season, round=rnd,
            name=ev["name"], circuit=circuit, sessions=sessions, updatedAt=ctx.now,
        ))
    return events
