"""IMSA WeatherTech SportsCar Championship from imsa.com.

The season page (/<year>/schedule) has one card per event with name, venue, race length
("24 HRS", "1 HR 40 MIN") and dates. Each event page has a panel per series with
<time datetime="...Z"> per session, in UTC. Only the current season has a page.
Class names on the site are generated, so parsing relies on tags and data attributes.
"""

from __future__ import annotations

import re
import time as _time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from bs4 import BeautifulSoup

from racecal.adapters.base import Context, Result
from racecal.models import Event, Session, SessionType, session_id

SERIES_ID = "imsa"
BASE_URL = "https://www.imsa.com"
SITE_SERIES = "weathertech"
SKIP_WORDS = ("roar",)
SPECIAL_WORDS = ("rolex 24", "twelve hours of sebring")

_SLUG_RE = re.compile(r"/events/([a-z0-9-]+)")
_LENGTH_RE = re.compile(r"(?:(\d+)\s*HRS?)?\s*(?:(\d+)\s*MIN)?", re.I)
_DATE_FMT = "%B %d, %Y"

SESSION_TYPES = [
    ("practice", SessionType.practice, timedelta(minutes=75)),
    ("qualifying", SessionType.qualifying, timedelta(minutes=75)),
    ("warm", SessionType.warmup, timedelta(minutes=20)),
]
PLACEHOLDER_NAMES = ("coming soon", "tbd", "tba")


@dataclass
class Card:
    slug: str
    name: str
    venue: str
    length: timedelta | None
    first: date
    last: date


def load(series_id: str, season: int, ctx: Context) -> Result | None:
    r = ctx.client.get(f"{BASE_URL}/{season}/schedule")
    if r.status_code == 404:
        return None
    r.raise_for_status()
    cards = parse_schedule(r.text, season)
    if not cards:
        return None
    sessions = {}
    for card in cards:
        page = ctx.client.get(f"{BASE_URL}/events/{card.slug}", params={"tab": "schedule", "series": SITE_SERIES})
        page.raise_for_status()
        sessions[card.slug] = parse_sessions(page.text)
        _time.sleep(1)
    events = transform(cards, sessions, season, ctx)
    return Result(events, f"imsa.com {BASE_URL}/{season}/schedule") if events else None


def _length(text: str | None) -> timedelta | None:
    if not text:
        return None
    m = _LENGTH_RE.fullmatch(text.strip())
    if not m or not any(m.groups()):
        return None
    return timedelta(hours=int(m[1] or 0), minutes=int(m[2] or 0))


def _dates(label: str) -> tuple[date, date]:
    parts = [p.strip() for p in label.split("through")]
    first = datetime.strptime(parts[0], _DATE_FMT).date()
    last = datetime.strptime(parts[-1], _DATE_FMT).date()
    return first, last


def parse_schedule(html: str, season: int) -> list[Card]:
    soup = BeautifulSoup(html, "html.parser")
    cards: dict[str, Card] = {}
    for art in soup.find_all("article"):
        link = art.find("a", href=lambda h: h and f"series={SITE_SERIES}" in h and "tab=schedule" in h)
        if not link:
            continue
        m = _SLUG_RE.search(link["href"])
        if not m or not m[1].startswith(f"{season}-") or any(w in m[1] for w in SKIP_WORDS):
            continue
        title = art.find("h3")
        venue = art.select_one("hgroup p")
        when = art.find("p", attrs={"aria-label": True})
        if not (title and venue and when):
            continue
        length = next((_length(s.get_text()) for s in art.find_all("span") if _length(s.get_text())), None)
        first, last = _dates(when["aria-label"])
        cards.setdefault(m[1], Card(m[1], title.get_text(strip=True), venue.get_text(strip=True).split(",")[0].strip(),
                                    length, first, last))
    return list(cards.values())


def parse_sessions(html: str) -> list[tuple[str, str]]:
    soup = BeautifulSoup(html, "html.parser")
    panel = soup.find(attrs={"data-series-panel": True, "data-series-id": SITE_SERIES})
    if panel is None:
        return []
    out = []
    for t in panel.find_all("time", attrs={"datetime": True}):
        label = t.parent.find("p") if t.parent else None
        out.append((label.get_text(strip=True) if label else "", t["datetime"]))
    return out


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def transform(cards: list[Card], sessions: dict[str, list[tuple[str, str]]], season: int, ctx: Context) -> list[Event]:
    events = []
    for rnd, card in enumerate(sorted(cards, key=lambda c: c.first), start=1):
        circuit = ctx.circuits.find(card.venue) or ctx.circuits.find_by_name(card.venue)
        if circuit is None:
            raise KeyError(f"imsa: venue '{card.venue}' not in circuits.yaml")
        out: list[Session] = []
        for name, iso in sessions.get(card.slug, []):
            lower = name.lower()
            if not name or any(p in lower for p in PLACEHOLDER_NAMES):
                continue
            start = datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(timezone.utc)
            kind = next((k for k in SESSION_TYPES if k[0] in lower), None)
            if kind:
                _, stype, duration = kind
                sid, display = _slug(name), name
            else:
                stype, sid, display = SessionType.race, "race", "Race"
                duration = card.length or timedelta(hours=2, minutes=40)
                if card.length is None:
                    ctx.warn(f"imsa: no race length for {card.name}, assuming 2h40")
            out.append(Session(id=session_id(SERIES_ID, season, rnd, sid), type=stype, name=display,
                               startUtc=start, endUtc=start + duration))
        if not any(s.type == SessionType.race for s in out):
            out = [Session(
                id=session_id(SERIES_ID, season, rnd, "weekend"), type=SessionType.other, name="Race weekend",
                startUtc=datetime.combine(card.first, datetime.min.time(), timezone.utc),
                endUtc=datetime.combine(card.last, datetime.min.time(), timezone.utc), timeConfirmed=False)]
        ids = [s.id for s in out]
        if len(ids) != len(set(ids)):
            ctx.warn(f"imsa: duplicate session names at {card.name}")
            out = list({s.id: s for s in out}.values())
        out.sort(key=lambda s: s.startUtc)
        special = any(w in card.name.lower() for w in SPECIAL_WORDS)
        events.append(Event(
            id=f"{SERIES_ID}-{season}-r{rnd:02d}", seriesId=SERIES_ID, season=season, round=rnd,
            name=card.name, circuit=circuit, sessions=out, updatedAt=ctx.now,
            tags=["special"] if special else [],
        ))
    return events
