"""GT World Challenge Europe from gt-world-challenge-europe.com (SRO).

/calendar?filter_season_id=<yy> lists the rounds ("Round N"; test days have none).
Each /event/<id>/<slug> page has one table.timetable__table per day, captioned
"Thursday, 25 June", with columns Session | Local Time | GMT. GMT is used directly.
Timetables appear a few weeks before a round; until then the weekend dates are used.
"""

from __future__ import annotations

import re
import time as _time
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone

from bs4 import BeautifulSoup

from racecal.adapters.base import Context, Result
from racecal.models import Event, Session, SessionType, session_id

SERIES_ID = "gtwce"
BASE_URL = "https://www.gt-world-challenge-europe.com"

SKIP = ("test", "parade", "pit walk", "autograph", "grid walk", "pre-qualifying")
_IN_RACE_MARKER = re.compile(r"\bafter\b", re.I)   # "Main Race after 1h 30": a point during the race
SESSION_TYPES = [
    ("practice", SessionType.practice, timedelta(minutes=60)),
    ("qualifying", SessionType.qualifying, timedelta(minutes=20)),
    ("superpole", SessionType.qualifying, timedelta(minutes=20)),
    ("warm", SessionType.warmup, timedelta(minutes=20)),
    ("race", SessionType.race, None),
]
SPRINT_RACE = timedelta(hours=1)
ENDURANCE_RACE = timedelta(hours=3)
NAMED_RACE = {"24 hours": timedelta(hours=24), "paul ricard": timedelta(hours=6)}  # Paul Ricard: 1000 km
SPECIAL_WORDS = ("24 hours of spa",)

_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}
_ROUND_RE = re.compile(r"Round\s+(\d+)", re.I)
_EVENT_RE = re.compile(r"^/event/\d+/([^/?#]+)")


@dataclass
class Card:
    path: str
    slug: str
    name: str
    round: int
    cup: str
    first: date
    last: date
    rows: list[tuple[date, str, str]] = field(default_factory=list)   # (day, session, "HH:MM" GMT)


def load(series_id: str, season: int, ctx: Context) -> Result | None:
    r = ctx.client.get(f"{BASE_URL}/calendar", params={"filter_season_id": season - 2000})
    r.raise_for_status()
    cards = parse_calendar(r.text, season)
    if not cards:
        return None
    for card in cards:
        page = ctx.client.get(BASE_URL + card.path)
        page.raise_for_status()
        card.rows = parse_timetable(page.text, card.first)
        _time.sleep(1)
    events = transform(cards, season, ctx)
    return Result(events, f"gt-world-challenge-europe.com {BASE_URL}/calendar (season {season})") if events else None


def _card_date(box) -> date | None:
    if box is None:
        return None
    parts = [s.get_text(strip=True) for s in box.find_all("span")]
    try:
        day, month, year = parts[0], parts[1], parts[2]
        return date(int(year), _MONTHS[month[:3].lower()], int(day))
    except (IndexError, KeyError, ValueError):
        return None


def parse_calendar(html: str, season: int) -> list[Card]:
    """Cards are read starting from each heading, not from the <li>: some cards on the site
    are missing their closing tags, which makes a parser nest the next card inside them."""
    soup = BeautifulSoup(html, "html.parser")
    title = soup.title.get_text() if soup.title else ""
    if str(season) not in title:
        return []          # the site falls back to the current season for unknown ones
    cards = []
    for header in soup.select(".calendar__race-header"):
        details = header.find_parent(class_="calendar__details") or header.parent
        texts = [s.get_text(strip=True) for s in details.select(".calendar__race-text")]
        rnd = next((int(m[1]) for t in texts if (m := _ROUND_RE.search(t))), None)
        link = header.find_next("a", href=_EVENT_RE)
        first = _card_date(header.find_previous(class_="calendar__date-start"))
        last = _card_date(header.find_previous(class_="calendar__date-end"))
        if rnd is None or not link or not first:
            continue
        cup = "sprint" if any("sprint" in t.lower() for t in texts) else "endurance"
        cards.append(Card(link["href"], _EVENT_RE.match(link["href"])[1], header.get_text(strip=True),
                          rnd, cup, first, last or first))
    return cards


def parse_timetable(html: str, first: date) -> list[tuple[date, str, str]]:
    soup = BeautifulSoup(html, "html.parser")
    rows = []
    for table in soup.select("table.timetable__table"):
        cap = table.find("caption")
        day = _caption_date(cap.get_text(" ", strip=True) if cap else "", first)
        if day is None:
            continue
        for tr in table.select("tbody tr"):
            cells = [td.get_text(strip=True) for td in tr.find_all(["td", "th"])]
            if len(cells) >= 3 and re.fullmatch(r"\d{1,2}:\d{2}", cells[2]):
                rows.append((day, cells[0], cells[2]))
    return rows


def _caption_date(text: str, first: date) -> date | None:
    """'Thursday, 25 June' -> date, year taken from the weekend's first day."""
    m = re.search(r"(\d{1,2})\s+([A-Za-z]+)", text)
    if not m or m[2][:3].lower() not in _MONTHS:
        return None
    d = date(first.year, _MONTHS[m[2][:3].lower()], int(m[1]))
    return d.replace(year=first.year + 1) if d < first - timedelta(days=60) else d


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _race_length(card: Card) -> timedelta:
    name = card.name.lower()
    for key, d in NAMED_RACE.items():
        if key in name:
            return d
    return SPRINT_RACE if card.cup == "sprint" else ENDURANCE_RACE


def transform(cards: list[Card], season: int, ctx: Context) -> list[Event]:
    events = []
    for card in sorted(cards, key=lambda c: c.round):
        circuit = ctx.circuits.find(card.slug) or ctx.circuits.find(card.name) or ctx.circuits.find_by_name(card.name)
        if circuit is None:
            raise KeyError(f"gtwce: circuit '{card.slug}' / '{card.name}' not in circuits.yaml")
        sessions = []
        for day, label, gmt in card.rows:
            lower = label.lower()
            if any(w in lower for w in SKIP) or _IN_RACE_MARKER.search(label):
                continue
            kind = next((k for k in SESSION_TYPES if k[0] in lower), None)
            if kind is None:
                ctx.warn(f"gtwce: unknown session '{label}' at {card.name}, skipped")
                continue
            _, stype, duration = kind
            start = datetime.combine(day, time.fromisoformat(gmt), timezone.utc)
            sessions.append(Session(
                id=session_id(SERIES_ID, season, card.round, _slug(label)), type=stype, name=label,
                startUtc=start, endUtc=start + (duration or _race_length(card)),
            ))
        if not any(s.type == SessionType.race for s in sessions):
            sessions = [Session(
                id=session_id(SERIES_ID, season, card.round, "weekend"), type=SessionType.other,
                name="Race weekend", timeConfirmed=False,
                startUtc=datetime.combine(card.first, time(0), timezone.utc),
                endUtc=datetime.combine(card.last, time(0), timezone.utc))]
        ids = [s.id for s in sessions]
        if len(ids) != len(set(ids)):
            ctx.warn(f"gtwce: duplicate session names at {card.name}")
            sessions = list({s.id: s for s in sessions}.values())
        sessions.sort(key=lambda s: s.startUtc)
        special = any(w in card.name.lower() for w in SPECIAL_WORDS)
        events.append(Event(
            id=f"{SERIES_ID}-{season}-r{card.round:02d}", seriesId=SERIES_ID, season=season, round=card.round,
            name=card.name, circuit=circuit, sessions=sessions, updatedAt=ctx.now,
            tags=(["special"] if special else []) + [f"{card.cup}-cup"],
        ))
    return events
