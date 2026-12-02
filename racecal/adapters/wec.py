"""WEC from fiawec.com.

Each race page has a schema.org SportsEvent (JSON-LD) with one subEvent per session.
Quirks:
- Clock times are track-local, but every offset is Paris time (+01:00/+02:00), even
  in Japan or Brazil. So the offset is dropped and the circuit's time zone applied.
- Unpublished times are placeholders: midnight, or several sessions at the exact same minute.
- Race length is only in the event name ("6 Hours of ...").
"""

from __future__ import annotations

import json
import re
import time as _time
from datetime import date, datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from racecal.adapters.base import Context, Result
from racecal.models import Event, Session, SessionType, session_id

SERIES_ID = "wec"
BASE_URL = "https://www.fiawec.com"
SKIP_SLUG_WORDS = ("prologue", "official-test", "collective-test")

_SLUG_RE = re.compile(r'/en/race/([a-z0-9-]+)')
_LD_RE = re.compile(r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>', re.S | re.I)
_HOURS_RE = re.compile(r"(\d+)\s*Hours?", re.I)
NAMED_DURATIONS = {"1812km": timedelta(hours=10), "Lone Star Le Mans": timedelta(hours=6)}

# label prefix -> (type, suffix, default duration)
LABELS: list[tuple[str, SessionType, str, timedelta]] = [
    ("Free Practice", SessionType.practice, "fp", timedelta(minutes=90)),
    ("Qualifying", SessionType.qualifying, "quali", timedelta(minutes=20)),
    ("Hyperpole", SessionType.qualifying, "hyperpole", timedelta(minutes=15)),
    ("Warm-up", SessionType.warmup, "warmup", timedelta(minutes=15)),
    ("Race", SessionType.race, "race", timedelta(hours=6)),
]


def load(series_id: str, season: int, ctx: Context) -> Result | None:
    r = ctx.client.get(f"{BASE_URL}/en/season/{season}")
    if r.status_code == 404:
        return None
    r.raise_for_status()
    slugs = season_slugs(r.text, season)
    if not slugs:
        return None
    pages = {}
    for slug in slugs:
        page = ctx.client.get(f"{BASE_URL}/en/race/{slug}")
        page.raise_for_status()
        pages[slug] = extract_event(page.text)
        _time.sleep(1)
    events = transform(pages, season, ctx)
    return Result(events, f"fiawec.com {BASE_URL}/en/season/{season}") if events else None


def season_slugs(html: str, season: int) -> list[str]:
    """The season page also links next year's races, so filter by the year suffix."""
    seen = dict.fromkeys(_SLUG_RE.findall(html))
    return [s for s in seen if s.endswith(f"-{season}") and not any(w in s for w in SKIP_SLUG_WORDS)]


def extract_event(html: str) -> dict[str, Any] | None:
    for block in _LD_RE.findall(html):
        try:
            data = json.loads(block)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict) and data.get("subEvent"):
            return data
    return None


def _local(iso: str, tz: ZoneInfo) -> datetime:
    naive = datetime.fromisoformat(iso).replace(tzinfo=None)
    return naive.replace(tzinfo=tz).astimezone(timezone.utc)


def _clock(iso: str) -> str:
    return iso[11:16]


def _label(name: str) -> tuple[str, str | None]:
    """'Hyperpole 1 - LMP2 & LMGT3 - 24 Hours of Le Mans' -> ('Hyperpole 1', 'LMP2 & LMGT3')"""
    parts = [p.strip() for p in name.split(" - ")]
    return parts[0], (parts[1] if len(parts) > 2 else None)


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def race_duration(event_name: str, ctx: Context) -> timedelta:
    m = _HOURS_RE.search(event_name)
    if m:
        return timedelta(hours=int(m[1]))
    for key, d in NAMED_DURATIONS.items():
        if key in event_name:
            return d
    ctx.warn(f"wec: no race length in '{event_name}', assuming 6h")
    return timedelta(hours=6)


def _display_name(raw: str) -> str:
    name = re.sub(r"^WEC\s+", "", raw)
    return re.sub(r"\s+\d{4}$", "", name)


def transform(pages: dict[str, dict | None], season: int, ctx: Context) -> list[Event]:
    parsed = []
    for slug, ev in pages.items():
        if not ev:
            ctx.warn(f"wec: no session data on race page '{slug}'")
            continue
        circuit = ctx.circuits.find(ev["location"]["name"]) or ctx.circuits.find_by_name(ev["location"]["name"])
        if circuit is None:
            raise KeyError(f"wec: location '{ev['location']['name']}' not in circuits.yaml")
        race = next((s for s in ev["subEvent"] if s["name"].startswith("Race")), None)
        if race is None:
            ctx.warn(f"wec: no race session on '{slug}'")
            continue
        parsed.append((race["startDate"], slug, ev, circuit))

    events = []
    for rnd, (_, slug, ev, circuit) in enumerate(sorted(parsed), start=1):
        tz = ZoneInfo(circuit.timezone)
        name = _display_name(ev["name"])
        stamps = [s["startDate"] for s in ev["subEvent"]]
        # Two sessions at the exact same minute means placeholder times; every session
        # at that clock time is then unconfirmed (that catches a lone race at 12:00 too).
        placeholder = {"00:00"} | {_clock(s) for s in stamps if stamps.count(s) > 1}
        confirmed, tbc_days = [], []
        for sub in ev["subEvent"]:
            label, cls = _label(sub["name"])
            if _clock(sub["startDate"]) in placeholder:
                tbc_days.append(date.fromisoformat(sub["startDate"][:10]))
                continue
            spec = next((l for l in LABELS if label.startswith(l[0])), None)
            if spec is None:
                ctx.warn(f"wec: unknown session '{label}' at {name}, skipped")
                continue
            prefix, stype, _, duration = spec
            if stype == SessionType.race:
                duration = race_duration(ev["name"], ctx)
            start = _local(sub["startDate"], tz)
            display = label + (f" ({cls})" if cls else "")
            confirmed.append(Session(
                id=session_id(SERIES_ID, season, rnd, _slug(display)), type=stype, name=display,
                startUtc=start, endUtc=start + duration,
            ))
        sessions = list(confirmed)
        if tbc_days:
            first, last = min(tbc_days), max(tbc_days)
            sessions.append(Session(
                id=session_id(SERIES_ID, season, rnd, "weekend"), type=SessionType.other,
                name="Race weekend" if not confirmed else "Practice & qualifying",
                startUtc=datetime.combine(first, datetime.min.time(), timezone.utc),
                endUtc=datetime.combine(last, datetime.min.time(), timezone.utc),
                timeConfirmed=False,
            ))
        ids = [s.id for s in sessions]
        if len(ids) != len(set(ids)):
            ctx.warn(f"wec: duplicate session names at {name}")
            sessions = list({s.id: s for s in sessions}.values())
        sessions.sort(key=lambda s: s.startUtc)
        events.append(Event(
            id=f"{SERIES_ID}-{season}-r{rnd:02d}", seriesId=SERIES_ID, season=season, round=rnd,
            name=name, circuit=circuit, sessions=sessions, updatedAt=ctx.now,
            tags=["special"] if "24 Hours of Le Mans" in name else [],
        ))
    return events
