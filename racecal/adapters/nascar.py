"""NASCAR Cup Series from the public feed behind nascar.com's schedule page.

  cf.nascar.com/cacher/<year>/1/race_list_basic.json   (series 1 = Cup)

One request per season. Each race has a "schedule" list with run_type
1 practice, 2 qualifying, 3 race, 0 anything else (garage hours, meetings).
Only start times are given; finished races carry total_race_time.
Exhibitions (Clash, Duels, All-Star) have race_type_id 2 and are left out.
"""

from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from racecal.adapters.base import Context, Result
from racecal.models import Event, Session, SessionType, session_id

SERIES_ID = "nascar-cup"
URL = "https://cf.nascar.com/cacher/{season}/1/race_list_basic.json"
POINTS_RACE = 1
RUN_TYPES = {1: (SessionType.practice, timedelta(minutes=50)),
             2: (SessionType.qualifying, timedelta(minutes=60)),
             3: (SessionType.race, None)}
SPECIAL_WORDS = ("daytona 500",)
AVERAGE_MPH = 130


def load(series_id: str, season: int, ctx: Context) -> Result | None:
    url = URL.format(season=season)
    r = ctx.client.get(url)
    if r.status_code in (403, 404):
        return None
    r.raise_for_status()
    events = transform(r.json(), season, ctx)
    return Result(events, f"nascar.com feed {url}") if events else None


def race_length(race: dict[str, Any]) -> timedelta:
    m = re.fullmatch(r"(\d+):(\d{2}):(\d{2})", (race.get("total_race_time") or "").strip())
    if m:
        return timedelta(hours=int(m[1]), minutes=int(m[2]), seconds=int(m[3]))
    miles = float(race.get("scheduled_distance") or 0)
    minutes = max(150, round(miles / AVERAGE_MPH * 60 / 15) * 15)   # estimate, at least 2h30
    return timedelta(minutes=minutes)


def _name(raw: str) -> str:
    return re.sub(r"\bNSCAR\b", "NASCAR", " ".join(raw.split()))


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def transform(races: list[dict[str, Any]], season: int, ctx: Context) -> list[Event]:
    points = sorted((r for r in races if r.get("race_type_id") == POINTS_RACE), key=lambda r: r["race_date"])
    events = []
    for rnd, race in enumerate(points, start=1):
        track = race.get("track_name", "")
        circuit = ctx.circuits.find(track) or ctx.circuits.find_by_name(track)
        if circuit is None:
            raise KeyError(f"nascar: track '{track}' not in circuits.yaml")
        sessions = []
        for item in race.get("schedule") or []:
            kind = RUN_TYPES.get(item.get("run_type"))
            if kind is None or not item.get("start_time_utc"):
                continue
            stype, duration = kind
            label = " ".join((item.get("event_name") or "").split())
            start = datetime.fromisoformat(item["start_time_utc"]).replace(tzinfo=timezone.utc)
            sid = "race" if stype == SessionType.race else _slug(label)
            sessions.append(Session(id=session_id(SERIES_ID, season, rnd, sid), type=stype,
                                    name="Race" if stype == SessionType.race else label,
                                    startUtc=start, endUtc=start + (duration or race_length(race))))
        if not any(s.type == SessionType.race for s in sessions):
            day = date.fromisoformat(race["race_date"][:10])
            midnight = datetime.combine(day, time(0), timezone.utc)
            sessions = [Session(id=session_id(SERIES_ID, season, rnd, "race"), type=SessionType.race,
                                name="Race", startUtc=midnight, endUtc=midnight, timeConfirmed=False)]
        ids = [s.id for s in sessions]
        if len(ids) != len(set(ids)):
            ctx.warn(f"nascar: duplicate session names at {race['race_name']}")
            sessions = list({s.id: s for s in sessions}.values())
        sessions.sort(key=lambda s: s.startUtc)
        name = _name(race["race_name"])
        events.append(Event(
            id=f"{SERIES_ID}-{season}-r{rnd:02d}", seriesId=SERIES_ID, season=season, round=rnd,
            name=name, circuit=circuit, sessions=sessions, updatedAt=ctx.now,
            tags=["special"] if any(w in name.lower() for w in SPECIAL_WORDS) else [],
        ))
    return events
