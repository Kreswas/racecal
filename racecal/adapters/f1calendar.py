"""F2/F3 from the f1calendar.com dataset (github.com/sportstimes/f1).

Times are UTC already. Circuits are looked up in circuits.yaml because some
entries have 0,0 coordinates (Miami, Montreal in 2026).
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from timezonefinder import TimezoneFinder

from racecal.adapters.base import Context, Result
from racecal.circuits import UnknownCircuit
from racecal.models import Circuit, Event, Session, SessionType, Status, session_id

URL = "https://raw.githubusercontent.com/sportstimes/f1/main/_db/{series}/{season}.json"

# dataset session key -> (our suffix, type, display name, estimated duration)
SessionSpec = tuple[str, SessionType, str, timedelta]
SESSION_MAPS: dict[str, dict[str, SessionSpec]] = {
    "f2": {
        "practice":   ("fp", SessionType.practice, "Practice", timedelta(minutes=45)),
        "qualifying": ("quali", SessionType.qualifying, "Qualifying", timedelta(minutes=30)),
        "sprint":     ("sprint", SessionType.sprint, "Sprint Race", timedelta(minutes=45)),
        "feature":    ("feature", SessionType.race, "Feature Race", timedelta(minutes=60)),
    },
    "f3": {
        "practice":   ("fp", SessionType.practice, "Practice", timedelta(minutes=45)),
        "qualifying": ("quali", SessionType.qualifying, "Qualifying", timedelta(minutes=30)),
        "sprint":     ("sprint", SessionType.sprint, "Sprint Race", timedelta(minutes=40)),
        "feature":    ("feature", SessionType.race, "Feature Race", timedelta(minutes=45)),
    },
}

_tf = TimezoneFinder()


def load(series_id: str, season: int, ctx: Context) -> Result | None:
    url = URL.format(series=series_id, season=season)
    r = ctx.client.get(url)
    if r.status_code == 404:
        return None
    r.raise_for_status()
    events = transform(series_id, r.json(), season, ctx)
    return Result(events, f"f1calendar {url}") if events else None


def _circuit(race: dict[str, Any], ctx: Context) -> Circuit:
    found = ctx.circuits.find(race.get("slug", "")) or ctx.circuits.find(race.get("localeKey", ""))
    if found:
        return found
    lat, lng = float(race.get("latitude") or 0), float(race.get("longitude") or 0)
    if lat == 0 and lng == 0:
        raise UnknownCircuit(
            f"f1calendar slug '{race.get('slug')}' ({race.get('location')}) is unknown and has no coordinates; "
            f"add it to sources/circuits.yaml as an alias")
    ctx.warn(f"f1calendar slug '{race.get('slug')}' not in circuits.yaml; guessed time zone from coordinates")
    return Circuit(name=race.get("location") or race["name"], city=race.get("location"),
                   country=race.get("name", ""), timezone=_tf.timezone_at(lat=lat, lng=lng) or "UTC")


def transform(series_id: str, payload: dict[str, Any], season: int, ctx: Context) -> list[Event]:
    smap = SESSION_MAPS[series_id]
    events: list[Event] = []
    for race in payload.get("races", []):
        rnd = int(race["round"])
        tbc = bool(race.get("tbc"))
        cancelled = bool(race.get("canceled") or race.get("cancelled"))
        sessions = []
        for key, iso in race.get("sessions", {}).items():
            if key not in smap:
                ctx.warn(f"{series_id} r{rnd}: unknown session key '{key}' skipped")
                continue
            suffix, stype, name, duration = smap[key]
            start = datetime.fromisoformat(iso.replace("Z", "+00:00"))
            sessions.append(Session(
                id=session_id(series_id, season, rnd, suffix), type=stype, name=name,
                startUtc=start, endUtc=start + duration, timeConfirmed=not tbc,
                status=Status.cancelled if cancelled else Status.scheduled,
            ))
        sessions.sort(key=lambda s: s.startUtc)
        events.append(Event(
            id=f"{series_id}-{season}-r{rnd:02d}", seriesId=series_id, season=season, round=rnd,
            name=race.get("location") or race["name"], circuit=_circuit(race, ctx),
            sessions=sessions, updatedAt=ctx.now,
        ))
    return events
