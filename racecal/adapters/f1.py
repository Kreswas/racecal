"""F1 from the Jolpica API (Ergast-compatible)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from timezonefinder import TimezoneFinder

from racecal.adapters.base import Context, Result
from racecal.circuits import CircuitRegistry
from racecal.models import Circuit, Event, Session, SessionType, session_id

SERIES_ID = "f1"
BASE_URL = "https://api.jolpi.ca/ergast/f1"

# Jolpica key -> (our id suffix, type, display name, estimated duration)
SESSION_MAP: list[tuple[str, str, SessionType, str, timedelta]] = [
    ("FirstPractice", "fp1", SessionType.practice, "Practice 1", timedelta(minutes=60)),
    ("SecondPractice", "fp2", SessionType.practice, "Practice 2", timedelta(minutes=60)),
    ("ThirdPractice", "fp3", SessionType.practice, "Practice 3", timedelta(minutes=60)),
    ("SprintQualifying", "sq", SessionType.sprint_qualifying, "Sprint Qualifying", timedelta(minutes=45)),
    ("SprintShootout", "sq", SessionType.sprint_qualifying, "Sprint Shootout", timedelta(minutes=45)),  # 2023 name
    ("Sprint", "sprint", SessionType.sprint, "Sprint", timedelta(minutes=60)),
    ("Qualifying", "quali", SessionType.qualifying, "Qualifying", timedelta(minutes=60)),
]
RACE_DURATION = timedelta(hours=2)

_tf = TimezoneFinder()


def load(series_id: str, season: int, ctx: Context) -> Result | None:
    r = ctx.client.get(f"{BASE_URL}/{season}.json", params={"limit": 100})
    r.raise_for_status()
    events = transform(r.json(), now=ctx.now, circuits=ctx.circuits, warn=ctx.warn)
    return Result(events, f"Jolpica {BASE_URL}/{season}") if events else None


def _parse_dt(block: dict[str, str]) -> tuple[datetime, bool]:
    date = block["date"]
    time = block.get("time")
    if not time:
        return datetime.fromisoformat(date).replace(tzinfo=timezone.utc), False
    return datetime.fromisoformat(f"{date}T{time.replace('Z', '+00:00')}").astimezone(timezone.utc), True


def _circuit(raw: dict[str, Any], circuits: CircuitRegistry | None, warn: Callable[[str], None]) -> Circuit:
    if circuits is not None:
        found = circuits.find(raw.get("circuitId", "")) or circuits.find_by_name(raw["circuitName"])
        if found:
            return found
        warn(f"Jolpica circuit '{raw.get('circuitId')}' not in circuits.yaml; time zone guessed from coordinates")
    loc = raw["Location"]
    tz = _tf.timezone_at(lat=float(loc["lat"]), lng=float(loc["long"])) or "UTC"
    return Circuit(name=raw["circuitName"], city=loc.get("locality"), country=loc["country"], timezone=tz)


def transform(payload: dict[str, Any], now: datetime | None = None,
              circuits: CircuitRegistry | None = None, warn: Callable[[str], None] = lambda _: None) -> list[Event]:
    now = now or datetime.now(timezone.utc)
    races = payload["MRData"]["RaceTable"]["Races"]
    events: list[Event] = []

    for race in races:
        season, rnd = int(race["season"]), int(race["round"])
        sessions: list[Session] = []

        for key, suffix, stype, name, duration in SESSION_MAP:
            if key not in race:
                continue
            start, confirmed = _parse_dt(race[key])
            sessions.append(Session(
                id=session_id(SERIES_ID, season, rnd, suffix),
                type=stype, name=name,
                startUtc=start, endUtc=start + duration, timeConfirmed=confirmed,
            ))

        start, confirmed = _parse_dt(race)
        sessions.append(Session(
            id=session_id(SERIES_ID, season, rnd, "race"),
            type=SessionType.race, name="Race",
            startUtc=start, endUtc=start + RACE_DURATION, timeConfirmed=confirmed,
        ))
        sessions.sort(key=lambda s: s.startUtc)

        events.append(Event(
            id=f"{SERIES_ID}-{season}-r{rnd:02d}",
            seriesId=SERIES_ID, season=season, round=rnd,
            name=race["raceName"],
            circuit=_circuit(race["Circuit"], circuits, warn),
            sessions=sessions,
            updatedAt=now,
        ))
    return events
